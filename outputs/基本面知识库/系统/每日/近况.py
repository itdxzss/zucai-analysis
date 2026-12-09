"""生成每日队列、启动新检索会话、在核对后发布近况。"""
import json
import re
import sqlite3
from pathlib import Path
from subprocess import run
from time import monotonic

from 每日.通用 import ARCHIVE, ROOT, Blocker, Client, Unavailable, batch_name, lines, local_day, now, read, replace, save, visible
from 近况外链自查 import links, urlkey, visit_index
from 近况走势 import domestic
from 存量赛程 import csv_rows

SECTIONS = ('本季走势','教练','阵容变化','长期伤停','场外')
HEADER = re.compile(r'^## (.+?)\s*$',re.M)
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
    games = {}
    for g in sorted(midday['场次'],key=lambda r:(r['开球'],r['比赛'])):
        for col in ('主队ID','客队ID'):
            games.setdefault(g[col],g)
    teams = []
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        for tid,g in list(games.items())[:limit]:
            if tid not in scope:
                raise Blocker(f'{tid} 不在本季范围')
            pages = list((ROOT/'数据/球队近况').glob(tid+'-*.md'))
            if len(pages)!=1:
                raise Blocker(f'{tid} 近况页不唯一')
            d = domestic(db,tid,str(day))
            trend = render_trend(d)
            teams.append(dict(ID=tid,比赛=g,身份=scope[tid],文件=str(pages[0].relative_to(ROOT)),库内走势=d,
                              摘要走势=trend[0],走势正文=trend[-1]))
    return teams,len(games)-len(teams)


def validate_search(record):
    minimum = {'教练':1,'阵容变化':1,'长期伤停':3,'场外':5}
    found = {}
    for entry in record['检索']:
        lang, cat, query, titles = (entry[k] for k in ('语言','类别','词','前五标题'))
        if lang not in ('英文','当地语言') or cat not in minimum or not query or len(titles)>5:
            raise Blocker('检索记录格式错误')
        if not isinstance(titles,list) or not all(isinstance(t,str) for t in titles):
            raise Blocker('搜索前五标题格式错误')
        found.setdefault((lang,cat),set()).add(query)
    if any(len(found.get((lang,cat),())) < n for cat,n in minimum.items() for lang in ('英文','当地语言')):
        raise Blocker('检索记录未达到第 8 节的英文和当地语言最少检索数')
    reads = record['必读']
    if not all(reads.get(k) for k in ('赛前伤停','俱乐部伤情','俱乐部新闻','俱乐部签约','联赛转会')):
        raise Blocker('没有记录某项必读来源或其缺口')


def g4_trend_unchanged(path, before, team):
    for rel in re.findall(r"\]\(([^()]+走势\.json)\)",before):
        evidence=(path.parent/rel).resolve()
        if not evidence.is_relative_to(ROOT/"实施/证据/阶段4批量") or not evidence.is_file():
            continue
        prior=read(evidence).get(team["ID"])
        if prior is not None:
            return render_trend(prior)[-1]==team["走势正文"]
    return False


def compose(old, trend, blocks, summary, stamp, same_trend=False):
    before = parse_page(old)
    if not blocks.keys()<=set(SECTIONS[1:]):
        raise Blocker('改写涉及非授权章节')
    changes = {k:v.strip() for k,v in blocks.items() if before[k]!=v.strip()}
    if any(not v or HEADER.search(v) for v in changes.values()):
        raise Blocker('近况正文出现空块或越界标题')
    day_baseline = re.sub(r'\s*\[库内逐队核算[^\n]+','',before['本季走势']).strip()
    if not same_trend and day_baseline!=trend.strip():
        changes['本季走势'] = trend.strip()
    if changes and (not summary or '\n' in summary or not re.search(r'（(?:确认|待核|冲突)）',summary)):
        raise Blocker('有事实变化时要提交单行有状态的摘要')
    changed = UPDATED.sub('更新于 '+stamp+'（北京时间）',old,count=1)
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


def read_helper(work, urls):
    """搜索只用于发现；正文只通过此入口读。按请求逐条记账，支持重复使用快照。"""
    allowed_dir = (ROOT/'本机/每日').resolve()
    if not work.resolve().is_relative_to(allowed_dir) or not (work/'队列.json').is_file():
        raise Blocker('不是日更队列目录')
    path = work/'已读.json'
    records = read(path) if path.exists() else {}
    client = Client(ARCHIVE/work.parent.name/work.name)
    for url in urls:
        url = urlkey(url)
        try:
            if url not in records:
                m,b = client.fetch(url,redirect=True)
                if m['status']!=200 or len(visible(b))<150:
                    raise Unavailable(f"HTTP {m['status']} 或正文空")
                records[urlkey(m['url'])] = m
                save(path,records)
                url=urlkey(m['url'])
            print(json.dumps({'URL':url,'正文':visible((ROOT/records[url]['快照']).read_bytes())[:55000],
                              '核读':records[url]['checked']},ensure_ascii=False))
        except Unavailable as exc:
            print(json.dumps({'URL':url,'缺':str(exc)},ensure_ascii=False))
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
            validate_search(record)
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
    for event in lines(work/'会话.jsonl'):
        if event['type']=='thread.started':
            thread = event['thread_id']
        elif event['type']=='turn.completed':
            usage = event['usage']
        item = event.get('item',{})
        action = item.get('action',{})
        if event['type']=='item.completed' and item.get('type')=='web_search' and action.get('type')=='search':
            searches[item['id']] = action.get('queries') or [action.get('query') or item['query']]
    metrics = dict(会话=thread,令牌=usage,模型调用=None,周额度开始=None,周额度结束=None,
                   网页检索词数=sum(len(q) for q in searches.values()))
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


def refresh_command():
    return ['codex','--search','exec','--sandbox','workspace-write','-C',str(ROOT),
            '-c','model=gpt-6.2-sol','-c','model_reasoning_effort=xhigh',
            '-c','sandbox_workspace_write.network_access=true','-c','model_auto_compact_token_limit=160000',
            '-c','approval_policy=never','--json','-']


def refresh(day, midday, limit=40, timeout=None):
    start=monotonic()
    folder=local_day(day)
    teams,deferred=plan(day,midday,limit)
    result=dict(排入=len(teams),超额=deferred,请求数=0,检索数=0,核查页=[],改动=[],缺阵=0)
    if teams:
        work=folder/('近况-'+batch_name())
        save(work/'队列.json',teams)
        prompt=(Path(__file__).parent/'近况提示词.md').read_text()
        source=work/'结果.json'
        with (work/'会话.jsonl').open('w') as f:
            child=run(refresh_command(),input=prompt+f'\n\n本次计划：{work/"队列.json"}\n本次输出：{source}\n',
                      text=True,stdout=f,timeout=timeout)
        model=child_metrics(work)
        save(work/'模型用量.json',model)
        if child.returncode or not source.is_file():
            raise Blocker('近况检索会话未完整输出，未发布页')
        records=read(source)
        reads=read(work/'已读.json') if (work/'已读.json').exists() else {}
        staged,changes,claims,attest=prepare_revisions(teams,records,reads,now().strftime('%Y-%m-%d %H:%M'))
        stamp=now().isoformat(timespec='seconds')
        # 先完成所有球队核对再逐页原子替换；以后只以本地有时间戳的原始声明回看。
        for path,doc in staged.items():
            replace(path,doc.encode())
        save(work/'核查.json',dict(时间=stamp,各队=records,改动=changes))
        save(work/'缺阵声明.json',claims)
        save(work/'引用自查.json',attest)
        metrics=[json.loads(line) for line in (work/'请求.jsonl').read_text().splitlines()] if (work/'请求.jsonl').exists() else []
        result.update(模型=model,核查页=changes,改动=[r for r in changes if r['改动']],缺阵=len(claims),
                      检索数=sum(len(v['检索']) for v in records.values()),
                      请求数=sum(sum(row['请求'].values()) for row in metrics),
                      缺口=sorted({tuple(x) for row in metrics for x in row['缺']}))
    result['用时秒']=round(monotonic()-start,2)
    save(folder/'近况刷新.json',result)
    return result
