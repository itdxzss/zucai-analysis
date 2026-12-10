"""生成每日队列、启动新检索会话、在核对后发布近况。"""
import fcntl
import json
import re
import os
import shlex
import signal
import sys
import sqlite3
from datetime import date, datetime
from pathlib import Path
from subprocess import PIPE, Popen, TimeoutExpired
from time import monotonic
from urllib.parse import urljoin

from 每日.通用 import ARCHIVE, ROOT, Blocker, Client, Unavailable, batch_name, family_of, lines, local_day, now, read, replace, save, visible
from 每日.轻量护栏 import LIMITS, read_command, reserve
from 近况外链自查 import links, urlkey, visit_index
from 近况走势 import domestic
from 每日.接口 import injury_table
from 存量赛程 import csv_rows

SECTIONS = ('本季走势','教练','阵容变化','长期伤停','场外')
HEADER = re.compile(r'^## ([^\n]+?)[ \t]*$',re.M)
HEADING_GAP = re.compile(r'(^## [^\n]+\n)\n*',re.M)
SUMMARY = re.compile(r'^\*\*摘要：\*\* .+$',re.M)
UPDATED = re.compile(r'更新于 \d{4}-\d\d-\d\d \d\d:\d\d（北京时间）')


def parse_page(page):
    headers = list(HEADER.finditer(page))
    if tuple(h[1] for h in headers)!=SECTIONS or not SUMMARY.search(page) or not UPDATED.search(page):
        raise Blocker('球队页格式不符合第 8 节')
    return {h[1]:page[h.end():headers[k+1].start() if k+1<len(headers) else len(page)].strip()
            for k,h in enumerate(headers)}


def render_trend(d):
    lg, full, recent, rank = d['赛事'],d['全季'],d['近十'],d['排名']
    def tally(g):
        return f"{g['胜']} 胜 {g['平']} 平 {g['负']} 负，进 {g['进']} 球、失 {g['失']} 球"
    def confidence(g):
        return '（确认）' if g['场'] and g['场']==g['双源同比分'] else '（待核）'
    if not full['场']:
        return (f"{lg or '国内联赛'}本季库内未见足够赛果，排名与近况暂缺（待核）。",)
    ranktext = ''
    if rank:
        low,high=rank['下界'],rank['上界']
        ranking=f'第 {low}' if low==high else f'第 {low}～{high}'
        ranktext=f"库内排名{ranking}，积 {rank['积分']} 分"+('（冲突）。' if rank['说明'] and
                 '差异' in rank['说明'] else '（待核）。' if not rank['渠道榜'] else '（确认）。')
    recent_text = f"最近 {recent['场']} 场{lg}联赛，{tally(recent)}{confidence(recent)}。"
    headline = ranktext+recent_text
    end = '库内未见 xG（待核）。'
    if d['xG场']:
        end = (f"有 xG 的 {d['xG场']} 场实际进 {d['同场实际进']} 球、失 {d['同场实际失']} 球，"
               f"同场预期进球 {d['xG']:.2f}、预期失球 {d['xGA']:.2f}（待核）。")
    return headline,(f"{lg}本季库内 {full['场']} 场，{tally(full)}{confidence(full)}。{headline}"
        f"\n\n联赛主场 {d['主场']['场']} 场，{tally(d['主场'])}{confidence(d['主场'])}。"
        f"联赛客场 {d['客场']['场']} 场，{tally(d['客场'])}{confidence(d['客场'])}。{end}")


def plan(day, midday, limit):
    scope = {r['体彩teamId']:r for r in csv_rows('球队对照表.csv') if r['本季范围']=='是'}
    selected, deferred = select_games(midday['场次'],limit)
    matches = []
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        for g in selected:
            teams = []
            for tid in (g['主队ID'],g['客队ID']):
                if tid not in scope:
                    raise Blocker(f'{tid} 不在本季范围')
                pages = list((ROOT/'数据/球队近况').glob(tid+'-*.md'))
                if len(pages)!=1:
                    raise Blocker(f'{tid} 近况页不唯一')
                trend = render_trend(domestic(db,tid,str(day)))
                identity = scope[tid]
                teams.append(dict(ID=tid,比赛=g,文件=str(pages[0].relative_to(ROOT)),
                                  中文名=identity['中文全名'],英文名=identity['Sportsmole名字'],
                                  国内联赛=identity['本赛季所属联赛'],摘要走势=trend[0],走势正文=trend[-1]))
            matches.append((g,teams))
    return matches,deferred


def select_games(games, limit):
    selected, accepted, all_teams = [],set(),set()
    for game in sorted(games,key=lambda g:(g['开球'],g['比赛'])):
        ids = {game['主队ID'],game['客队ID']}
        all_teams.update(ids)
        if len(accepted|ids)>limit:
            continue
        selected.append(game)
        accepted.update(ids)
    return selected,len(all_teams-accepted)


def g4_trend_unchanged(path, before, team):
    for rel in re.findall(r"\]\(([^()]+走势\.json)\)",before):
        evidence=(path.parent/rel).resolve()
        if not evidence.is_relative_to(ROOT/"实施/证据/阶段4批量") or not evidence.is_file():
            continue
        prior=read(evidence).get(team["ID"])
        if prior is not None:
            return render_trend(prior)[-1]==team["走势正文"]
    return False


def trend_changed(before, trend, same_trend):
    usable = re.sub(r'\s*\[库内逐队核算[^\n]+','',before).strip()
    return not same_trend and usable!=trend.strip()


def compose(old, trend, blocks, summary, stamp, same_trend=False):
    before = parse_page(old)
    if not blocks.keys()<=set(SECTIONS[1:]):
        raise Blocker('改写涉及非授权章节')
    changes = {k:v.strip() for k,v in blocks.items() if before[k]!=v.strip()}
    if any(not v or HEADER.search(v) for v in changes.values()):
        raise Blocker('近况正文出现空块或越界标题')
    if trend_changed(before['本季走势'],trend,same_trend):
        changes['本季走势'] = trend.strip()
    if changes and (not summary or '\n' in summary or not re.search(r'（(?:确认|待核|冲突)）',summary)):
        raise Blocker('有事实变化时要提交单行有状态的摘要')
    changed = HEADING_GAP.sub(r'\g<1>\n',old)
    changed = UPDATED.sub('更新于 '+stamp+'（北京时间）',changed,count=1)
    if not changes:
        return changed,[]
    headers = list(HEADER.finditer(changed))
    for i in range(len(headers)-1,-1,-1):
        item=headers[i]
        if item[1] in changes:
            stop=headers[i+1].start() if i+1<len(headers) else len(changed)
            changed = changed[:item.end()]+'\n\n'+changes[item[1]]+'\n\n'+changed[stop:]
    changed = SUMMARY.sub(lambda _: '**摘要：** '+summary,changed,count=1)
    parse_page(changed)
    return changed.rstrip()+'\n',sorted(changes)


def page_excerpt(raw):
    full = visible(raw)
    main = re.search(br'<(?:main|article)\b[^>]*>(.*?)</(?:main|article)>',raw,re.I | re.S)
    text = visible(main[1]) if main and len(visible(main[1]))>350 else full
    # 保留 Sportsmole 赛前名单，即使正文前面有较长的导航或赛况回顾。
    news = re.search(r'\bTeam News\b .{80,}',text,re.I)
    if news and news.start()>1800:
        return text[:1650]+' … '+text[news.start():news.start()+4500]
    return text[:6200]


def published_at(raw):
    for pattern in (br'<meta\b[^>]+(?:property|name)=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
                    br'"datePublished"\s*:\s*"([^"\n]+)"'):
        match = re.search(pattern,raw,re.I)
        if match:
            try:
                value = datetime.fromisoformat(match[1].decode('ascii').replace('Z','+00:00'))
            except ValueError:
                continue
            if value.utcoffset() is not None:
                return value.isoformat()
    return None


def read_helper(work, urls):
    """正文只从原站读取。试读和同站跳转均占一个网页槽。"""
    allowed_dir = (ROOT/'本机/每日').resolve()
    if not work.resolve().is_relative_to(allowed_dir) or not (work/'队列.json').is_file():
        raise Blocker('不是日更队列目录')
    with (work/'核读.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        read_pages(work,urls)


def read_pages(work, urls):
    path = work/'已读.json'
    records = read(path) if path.exists() else {}
    client = Client(ARCHIVE/work.parent.name/work.name)
    for candidate in urls:
        url = urlkey(candidate)
        try:
            while True:
                if not reserve(work,'读页',[url]):
                    raise Unavailable('读页上限 12，余项留缺')
                if url in records:
                    break
                m,b = client.fetch(url)
                target = urljoin(url,m.get('location',''))
                if (m['status'] in (301,302,303,307,308) and target!=url
                        and family_of(target)==family_of(url)):
                    url = urlkey(target)
                    continue
                if m['status']!=200 or len(visible(b))<150:
                    raise Unavailable(f"HTTP {m['status']} 或正文空")
                records[urlkey(m['url'])] = m
                save(path,records)
                url = urlkey(m['url'])
                break
            raw = (ROOT/records[url]['快照']).read_bytes()
            print(json.dumps({'URL':url,'起始URL':candidate,
                '正文':page_excerpt(raw),'原文发布':published_at(raw),
                '核读':records[url]['checked']},ensure_ascii=False))
        except Unavailable as exc:
            print(json.dumps({'URL':url,'起始URL':candidate,'缺':str(exc)},ensure_ascii=False))
    if client.counts or client.gaps:
        with (work/'请求.jsonl').open('a') as f:
            f.write(json.dumps(dict(请求=dict(client.counts),缺=sorted(client.gaps)),ensure_ascii=False)+'\n')


def prepare_revisions(teams, records, reads, stamp):
    if not isinstance(records,dict) or records.keys()!={t['ID'] for t in teams}:
        raise Blocker('模型输出球队 ID 与今日队列不一致')
    staged, changes, claims = {},[],[]
    result_urls = set()
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        scratch=Path(tmp)/'page.md'
        for t in teams:
            tid=t['ID']; record=records[tid]
            path=ROOT/t['文件']
            scratch.write_text(path.read_text())
            existing=links(scratch)
            old=path.read_text()
            same=g4_trend_unchanged(path,parse_page(old)['本季走势'],t)
            doc, edited=compose(old,t['走势正文'],record['更新'],record['摘要'],stamp,same_trend=same)
            scratch.write_text(doc)
            requested=links(scratch)-existing
            attest=record['引用核句']
            for url in requested:
                if url not in reads or url not in attest or len(attest[url].strip())<12:
                    raise Blocker('新增外链无当日正文核句：'+url)
                if ' '.join(attest[url].split()) not in visible((ROOT/reads[url]['快照']).read_bytes()):
                    raise Blocker('新增外链核句不在原文：'+url)
                result_urls.add(url)
            staged[path]=doc
            changes.append(dict(页=path.name,改动=edited))
            for c in record.get('缺阵',[]):
                label = c['渠道']; url = urlkey(c['网址']); quote = c['核句']
                if label not in ('近况页','赛前稿') or url not in reads or len(quote.strip())<12:
                    raise Blocker('缺阵声明缺少已核读的原始凭据')
                if ' '.join(quote.split()) not in visible((ROOT/reads[url]['快照']).read_bytes()):
                    raise Blocker('缺阵声明的核句不在原文')
                claims.append(dict(c,网址=url,球队ID=tid,比赛=t['比赛']['比赛'],获取=reads[url]['checked'],快照=reads[url]['快照'],
                                   渠道=label,登记=now().isoformat(timespec='seconds')))
                result_urls.add(url)
    verified = visit_index(result_urls)
    if result_urls!=verified.keys():
        raise Blocker('近况新增引用未通过外链自查')
    return staged,changes,claims,verified


def child_metrics(work):
    thread, usage = None, None
    searches = {}
    standalone = {}
    titles = {}
    for event in lines(work/'会话.jsonl'):
        if event['type']=='thread.started':
            thread = event['thread_id']
        elif event['type']=='turn.completed':
            usage = event['usage']
        item = event.get('item',{})
        action = item.get('action',{})
        if event['type']=='item.completed' and item.get('type')=='web_search' and action.get('type')=='search':
            phrases = action.get('queries') or [action.get('query') or item['query']]
            (standalone if item['id'].startswith('exec-') else searches)[item['id']] = phrases
            if len(phrases)==1 and 'results' in item:
                titles[phrases[0]] = [r['title'] for r in item['results'] if r.get('title')][:5]
    metrics = dict(会话=thread,令牌=usage,模型调用=None,周额度开始=None,周额度结束=None,
                   网页检索词数=sum(len(q) for q in searches.values()),
                   函数检索=[q for group in standalone.values() for q in group],前五标题=titles)
    if not thread or not re.fullmatch(r'[a-f0-9-]{36}',thread):
        return metrics
    # 用启动时返回的会话 ID 定位新会话，避免读到调度器的周额度和用量。
    sessions = Path.home()/'.codex/sessions'
    paths = list(sessions.rglob(f'rollout-*-{thread}.jsonl'))
    if len(paths)!=1:
        return metrics
    calls, total = 0, 0
    logged_usage = None
    for event in lines(paths[0]):
        p = event.get('payload',{})
        if p.get('type')!='token_count':
            continue
        current = (p.get('info') or {}).get('total_token_usage') or {}
        count = current.get('total_tokens',0)
        if count>total:
            calls += 1
            total = count
            logged_usage = current
        limits = p.get('rate_limits') or {}
        weekly = next((v for v in (limits.get('primary'),limits.get('secondary'))
                       if v and v.get('window_minutes')==10080),None)
        if weekly:
            sample = dict(采样=event['timestamp'],周额度已用=weekly['used_percent'],
                          重置=weekly.get('resets_at'),累计令牌=count)
            if metrics['周额度开始'] is None:
                metrics['周额度开始'] = sample
            metrics['周额度结束'] = sample
    metrics.update(模型调用=calls,累计令牌=total)
    if logged_usage is not None and (usage is None or total>usage['input_tokens']+usage['output_tokens']):
        metrics['令牌'] = {k:logged_usage.get(k,0) for k in ('input_tokens','cached_input_tokens','output_tokens')}
    return metrics


def refresh_command(work=None):
    command = ['codex','--search','exec','--sandbox','workspace-write','-C',str(ROOT),
               '-c','model=gpt-6.2-sol','-c','model_reasoning_effort=xhigh',
               '-c','sandbox_workspace_write.network_access=true','-c','model_auto_compact_token_limit=160000',
               '-c','approval_policy=never']
    if work is not None:
        hook = shlex.join([sys.executable,str(Path(__file__).with_name('轻量护栏.py')),str(work)])
        config = '{hooks=[{type="command",command='+json.dumps(hook,ensure_ascii=False)+'}]}'
        # 仅加载本次显式传入的配置。Standalone search 是本机函数，才受 PreToolUse 约束。
        command.extend(['--ignore-user-config','--dangerously-bypass-hook-trust',
                        '--enable','standalone_web_search','--disable','plugins','--disable','apps',
                        '--disable','skill_search','--disable','memories',
                        '--disable','multi_agent_v2','-c','project_doc_max_bytes=0',
                        '-c','model_instructions_file='+json.dumps(str(Path(__file__).with_name('近况提示词.md')),ensure_ascii=False),
                        '-c','hooks.PreToolUse=['+config+']','-c','hooks.PreModelRequest=['+config+']',
                        '--output-last-message',str(work/'定稿.json')])
    return command+['--json','-']


def build_prompt(game, teams, work, pointers):
    payload = {'核查时点':now().isoformat(timespec='seconds'),'比赛':game, '赛前稿候选':pointers.get('赛前稿',{}).get(game['比赛']),
               '核读命令前缀':shlex.join(read_command(work)),'球队':[]}
    for team in teams:
        page = ROOT/team['文件']
        body = page.read_text()
        before = parse_page(body)['本季走势']
        changed = trend_changed(before,team['走势正文'],g4_trend_unchanged(page,before,team))
        payload['球队'].append({
            'ID':team['ID'],'中文名':team['中文名'],'英文名':team['英文名'],'国内联赛':team['国内联赛'],
            '新闻列表候选':pointers.get('新闻列表',{}).get(team['ID']),
            '库内摘要走势':team['摘要走势'],'库内走势已变':changed,
            # D-031：API-Football 伤停短表，当一个来源核对，不另花检索。
            'API伤停':injury_table(team['ID'],date.fromisoformat(game['开球'][:10]) if game.get('开球') else now().date()),
            '现页':body})
    return json.dumps(payload,ensure_ascii=False)


def run_match(work, prompt, timeout):
    with (work/'会话.jsonl').open('w') as stdout, (work/'会话.stderr').open('w') as stderr:
        with Popen(refresh_command(work),stdin=PIPE,text=True,stdout=stdout,stderr=stderr,
                   start_new_session=True) as child:
            (work/'进程.pid').write_text(str(child.pid))
            try:
                child.communicate(input=prompt,timeout=timeout)
            except TimeoutExpired:
                os.killpg(child.pid,signal.SIGTERM)
                child.communicate()
                return '本轮时限，剩余核查留缺'
            return child.returncode


def match_records(teams, data, counts, titles, reads):
    if not isinstance(data,dict) or set(data)!={t['ID'] for t in teams}:
        raise Blocker('逐场定稿的球队编号与两队不符')
    previews = set()
    for team in teams:
        item = data[team['ID']]
        if not isinstance(item,dict) or not {'更新','摘要','引用核句','缺阵','检索','必读','缺口'}<=item.keys():
            raise Blocker('逐场定稿缺核查字段')
        covered = set()
        for q in item['检索']:
            if (q['词'] not in counts['检索'] or q['语言'] not in ('英文','当地语言','定位','冬窗')
                    or not isinstance(q['前五标题'],list) or len(q['前五标题'])>5
                    or not all(isinstance(t,str) for t in q['前五标题'])):
                raise Blocker('逐场定稿的检索词或标题记录与预算账不符')
            q['前五标题'] = titles.get(q['词'],[])
            if len(q['前五标题'])<5:
                item['缺口'].append(f"{q['词']} 返回 {len(q['前五标题'])} 个可记录标题")
            covered.add(q['语言'])
        for lang in ('英文','当地语言'):
            if lang not in covered:
                item['缺口'].append(lang+'近况检索未记录')
        for source in ('赛前稿','官网新闻列表'):
            url = item['必读'].get(source)
            if not isinstance(url,str) or urlkey(url) not in reads:
                item['缺口'].append(source+'缺已读正文记录')
            elif source=='赛前稿':
                previews.add(urlkey(url))
    if len(previews)>1:
        for item in data.values():
            item['缺口'].append('两队未共享同一篇赛前稿')
    return data


def refresh(day, midday, limit=40, timeout=None):
    start = monotonic()
    folder = local_day(day)
    matches,deferred = plan(day,midday,limit)
    result = dict(排入=len({t['ID'] for _,ts in matches for t in ts}),超额=deferred,计划场数=len(matches),
                  请求数=0,检索数=0,核查页=[],改动=[],缺阵=0,读页=0,逐场=[])
    pointer_file = folder/'近况来源指针.json'
    pointers = read(pointer_file) if pointer_file.is_file() else {}
    for game,teams in matches:
        left = None if timeout is None else timeout-(monotonic()-start)
        if left is not None and left<=0:
            result['停止'] = '本轮时限'
            break
        tick = monotonic()
        work = folder/('近况-'+batch_name())
        save(work/'队列.json',dict(比赛=game,球队=teams))
        code = run_match(work,build_prompt(game,teams,work,pointers),left)
        model = child_metrics(work)
        counts = read(work/'计数.json') if (work/'计数.json').is_file() else dict(检索=[],读页=[],模型=[],缺口=[])
        if (not counts['模型'] or model['网页检索词数']>0
                or set(model['函数检索']) - set(counts['检索'])):
            raise Blocker('未取得强制模型计数，或出现未受核查钩子管理的原生网页检索')
        if model['模型调用'] is None or not model.get('令牌'):
            raise Blocker('新会话未取得实际令牌和周额度的会话记录')
        model['模型调用'] = len(counts['模型'])
        model['网页检索词数'] = len(counts['检索'])
        save(work/'模型用量.json',model)
        requests = list(lines(work/'请求.jsonl'))
        reads = read(work/'已读.json') if (work/'已读.json').exists() else {}
        gaps = [f'{site} {reason}' for site,reason in sorted({tuple(v) for r in requests for v in r['缺']})]
        gaps.extend(counts['缺口'])
        row = dict(比赛=game['比赛'],主队=teams[0]['中文名'],客队=teams[1]['中文名'],模型=model,
                   检索=len(counts['检索']),读页=len(counts['读页']),读取正文=len(reads),
                   请求=sum(sum(r['请求'].values()) for r in requests),缺口=gaps,发布=0)
        result['逐场'].append(row)
        try:
            source = work/'定稿.json'
            if code==0 and source.is_file():
                records = match_records(teams,read(source),counts,model['前五标题'],reads)
                save(work/'结果.json',records)
                staged,changes,claims,attest = prepare_revisions(
                    teams,records,reads,now().strftime('%Y-%m-%d %H:%M'))
                stamp = now().isoformat(timespec='seconds')
                for path,doc in staged.items():
                    replace(path,doc.encode())
                save(work/'核查.json',dict(时间=stamp,各队=records,改动=changes))
                save(work/'缺阵声明.json',claims)
                save(work/'引用自查.json',attest)
                for tid,rec in records.items():
                    gaps.extend(f'{tid} {reason}' for reason in rec['缺口'])
                result['核查页'].extend(changes)
                result['改动'].extend(r for r in changes if r['改动'])
                result['缺阵'] += len(claims)
                row['发布'] = len(changes)
            elif counts['缺口'] or isinstance(code,str):
                gaps.append('本场核查未定稿，缺少可发布结论')
            else:
                raise Blocker('近况会话未定稿，见本机会话记录 '+work.name)
        finally:
            row['用时秒'] = round(monotonic()-tick,2)
            for key,value in (('请求数',row['请求']),('检索数',row['检索']),('读页',row['读页'])):
                result[key] += value
            result['用时秒'] = round(monotonic()-start,2)
            if model['累计令牌']>2_000_000:
                result['停止'] = f"{game['比赛']} 超过 200 万 tokens，停止后续场次"
            elif isinstance(code,str):
                result['停止'] = code
            save(folder/'近况刷新.json',result)
            print(f"9.3 {game['比赛']} {game['主队']}－{game['客队']}："
                  f"{model['累计令牌']:,} tokens，{row['发布']} 页，{len(gaps)} 条缺口",flush=True)
        if '停止' in result:
            break
    result['用时秒'] = round(monotonic()-start,2)
    save(folder/'近况刷新.json',result)
    return result
