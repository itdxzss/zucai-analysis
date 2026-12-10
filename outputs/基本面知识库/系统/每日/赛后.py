"""9.4 只用程序取实际出场并比对。缺阵表述、队名或赛场无法证实时记未核。"""
import csv
import io
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from time import monotonic
from unicodedata import normalize
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from 每日.通用 import ARCHIVE, ROOT, MOLE, Blocker, Client, Unavailable, batch_name, family_of, local_day, now, read, replace, save, visible
from 近况外链自查 import urlkey, visit_index
from 每日.欧足联赛报 import parse as uefa_pdf, played_time
from 每日.采集 import result_rows
from 存量赛程 import csv_rows
from 同场核名 import score_pair
from 每日.接口 import API_BASE, api_actual, score_api

ROSTER = {r['体彩teamId']:r for r in csv_rows('球队对照表.csv')}
LEAGUES = {r['中文名']:r['Sportsmole代码'] for r in csv_rows('赛事.csv')}
FIELDS = ('比赛日期','赛事','比赛编号','渠道','球队ID','球员','结果','说明','声明来源','声明核读于','实际来源','实际核读于')
INDEX = 'https://www.uefa.com/uefachampionsleague/news/02a8-2174c9e9019d-f909a77bd77a-1000--champions-league-all-the-league-phase-f/'
BERLIN = ZoneInfo('Europe/Berlin')
LONDON = ZoneInfo('Europe/London')


def fold(name):
    return ' '.join(''.join(c for c in normalize('NFKD',name).casefold()
                            if not re.match(r'[\u0300-\u036f]',c)).replace('ø','o').replace('ł','l').split())


def key(name):
    return re.sub(r'[\W_]','',fold(name))


def names_equivalent(left,right):
    return key(left)==key(right)


def unique_name(variants, pool):
    complete=[p for p in pool if any(names_equivalent(p,n) for n in variants)]
    if complete:
        return complete[0] if len(complete)==1 else None
    # 姓名短写只用于一次匹配，长名两端任一姓氏均不能单独代替另一名球员。
    reduced=[p for p in pool if any(key(n) in {key(w) for w in p.split()} or key(p) in
                                    {key(w) for w in n.split()} for n in variants)]
    return reduced[0] if len(reduced)==1 else None


class Collector:
    def __init__(self, day):
        self.day=day
        self.client=Client(ARCHIVE/str(day)/('赛后-'+batch_name()))
        self.cache={}
        self.known={}
        for p in (ARCHIVE/str(day)).glob('赛后*/**/*.meta.json'):
            m=read(p)
            if '快照' in m:
                self.known[m['url']]=m

    def get(self,url):
        if url not in self.cache:
            try:
                m=self.known.get(url)
                suffix='pdf' if url.endswith('.pdf') else 'html'
                raw=(ROOT/m['快照']).read_bytes() if m else None
                if m is None:
                    m,raw=self.client.fetch(url,suffix,redirect=True)
                self.cache[url]=(m,raw) if m['status']==200 else (None,None)
            except Unavailable:
                self.cache[url]=(None,None)
        return self.cache[url]


def date_in_article(raw):
    items=re.findall(br'"date(?:Published|Modified)"\s*:\s*"([^"]+)"',raw)
    dates=[]
    for value in items:
        try:
            dt=datetime.fromisoformat(value.decode())
            if dt.tzinfo is not None:
                dates.append(dt)
        except ValueError:
            pass
    return max(dates) if dates else None


def mole_alias(ident):
    r=ROSTER.get(ident,{})
    return {key(r.get(k,'')) for k in ('Sportsmole编号（网址标识）','Sportsmole名字','football-data名字')} - {''}


def game_url(raw, game):
    home, away = (mole_alias(game[side+'队ID']) for side in ('主','客'))
    choices=set()
    for href in re.findall(br'href=["\']([^"\']*_game_\d+\.html)',raw):
        path=href.decode()
        sides=Path(path).name.split('_game_')[0].split('-vs-')
        if len(sides)==2 and key(sides[0]) in home and key(sides[1]) in away:
            choices.add(urljoin(MOLE,path))
    return choices.pop() if len(choices)==1 else None


def official_identity(titles, game, manual=None):
    for side in ('主','客'):
        aliases=mole_alias(game[side+'队ID'])
        if manual:
            aliases.add(key(manual.get(side,'')))
        if key(titles[side]) not in aliases:
            return False
    return True


def mole_actual(raw, game):
    """只承认明确为实际首发的栏目。预测绝不用于实际出场。"""
    if '开球' not in game:
        return None
    text=visible(raw)
    # 单纯赛况常把所有进球及卡片作为事件列出，不等于首发/替补。
    header=text[:1100]
    if not re.search(r'(?i)(?:^| )FT(?: |$)|full[ -]time',header):
        return None
    pair=re.search(r'(\d+)\s*[-–:]\s*(\d+)\s+FT',header)
    if not pair or ':'.join(pair.groups())!=game['体彩']:
        return None
    kick=datetime.fromisoformat(game['开球']).astimezone(LONDON)
    if not re.search(rf'\b{kick:%b} 0?{kick.day}, {kick.year}\b',header):
        return None
    club = [ROSTER.get(game[s+'队ID'],{}).get('Sportsmole名字','') for s in ('主','客')]
    out={}
    for side,name in zip(('主','客'),club):
        if not name:
            return None
        part=re.search(rf'\b{re.escape(name)}\s+(?:starting XI|confirmed lineup)\s*:\s*'
                      r'(.+?)(?=\s+(?:Subs|Substitutes|Unused subs)\s*:)',text,re.I)
        if not part:
            return None
        names=[p.strip() for p in re.split(r'[,;]',part[1]) if p.strip()]
        if len(names)!=11 or len(set(map(key,names)))!=11:
            return None
        out[side]=dict(首发=names,替补=[],替补登场=[],完整=False)
    return out


def wolves_actual(raw, game):
    if not game['开球']:
        return None
    text=visible(raw)
    kickoff=datetime.fromisoformat(game['开球']).astimezone(LONDON)
    match=re.search(r'Full-time \| QPR (\d+)-(\d+) Wolves QPR \| (.+?)\. Unused subs \| (.+?)\. '
                    r'Wolves \| (.+?)\. Unused subs \| (.+?)\.',text)
    if not match or ':'.join(match.group(1,2))!=game['体彩'] or (game['主队ID'],game['客队ID'])!=('55','64'):
        return None
    if not re.search(rf'\b{kickoff.day}(?:st|nd|rd|th) {kickoff:%B %Y}\b',text):
        return None
    out={}
    for side,played,unused in zip(('主','客'),match.group(3,5),match.group(4,6)):
        starters=[]; on=[]
        for token in played.split(','):
            m=re.fullmatch(r"\s*([^()]+?)(?:\s*\(([^()]+?)\s+\d+(?:\+\d+)?\))?\s*",token)
            if not m:
                return None
            starters.append(m[1])
            if m[2]:
                on.append(m[2])
        if len(starters)!=11:
            return None
        out[side]=dict(首发=starters,替补=on+[n.strip() for n in unused.split(',')],替补登场=on,完整=True)
    return out


def uefa_actual(raw, game, aliases=None):
    try:
        data=uefa_pdf(raw)
    except ValueError:
        return None
    kick=datetime.fromisoformat(game['开球']).astimezone(BERLIN) if '开球' in game else None
    if not kick or data['比分']!=game['体彩'] or not official_identity(data['标题'],game,aliases):
        return None
    if not re.search(rf'(?<!\d)0?{kick.day} {kick:%B %Y}$',data['场日']):
        return None
    for side in ('主','客'):
        # 若实际只入替补名单、换人解析没给出确定出场，留为未核。
        data[side]['完整']=False
    return {side:data[side] for side in ('主','客')}


def find_actual(source, game, loc, preview_urls, sports_cache):
    league=game['赛事']
    candidates=[]
    if loc.get('Sportsmole'):
        candidates.append(loc['Sportsmole'])
    for url in preview_urls:
        if urlsplit(url).hostname=='www.sportsmole.co.uk':
            _,raw=source.get(url)
            if raw and (match:=game_url(raw,game)):
                candidates.append(match)
    if league in ('英超','欧冠') and not candidates:
        if league not in sports_cache:
            _,sports_cache[league]=source.get(f'{MOLE}/football/{LEAGUES[league]}/results.html')
        if sports_cache[league] and (match:=game_url(sports_cache[league],game)):
            candidates.append(match)
    for url in dict.fromkeys(candidates):
        m,b=source.get(url)
        p=mole_actual(b,game) if b else None
        if p:
            return m,p
    official=list(loc.get('实际',[]))
    if league=='欧冠' and not official and '开球' in game:
        season = datetime.fromisoformat(game['开球']).date()
        if (season.year,season.month)>=(2026,7) and (season.year,season.month)<(2027,7):
            _,idx=source.get(INDEX)
            if idx:
                home,away=(mole_alias(game[s+'队ID']) for s in ('主','客'))
                ids = {n.decode() for n, a, b in re.findall(br'/match/(\d+)--([^"/]+?)-vs-([^"/]+)/',idx)
                       if key(a.decode()) in home and key(b.decode()) in away}
                if len(ids)==1:
                    official.append('https://www.uefa.com/newsfiles/UCL/2027/'+ids.pop()+'_FR.pdf')
    for url in official:
        m,b=source.get(url)
        if not b:
            continue
        if url.endswith('.pdf') and urlsplit(url).hostname=='www.uefa.com':
            p=uefa_actual(b,game,loc.get('欧足联队名'))
        elif urlsplit(url).hostname=='www.wolves.co.uk':
            p=wolves_actual(b,game)
        else:
            p=None
        if p:
            return m,p
    return None,None


def official_minutes(source, game, actual_meta, actual, loc):
    if not actual_meta['url'].endswith('_FR.pdf') or urlsplit(actual_meta['url']).hostname!='www.uefa.com':
        return None
    meta,raw=source.get(actual_meta['url'].removesuffix('_FR.pdf')+'_SPS.pdf')
    if not raw:
        return None
    try:
        stats=played_time(raw)
    except ValueError:
        return None
    kick=datetime.fromisoformat(game['开球']).astimezone(BERLIN)
    if (stats['比分']!=game['体彩'] or not official_identity(stats['标题'],game,loc.get('欧足联队名'))
            or not re.search(rf'(?<!\d)0?{kick.day} {kick:%B %Y}$',stats['场日'])):
        return None
    confirmations={}
    for side in ('主','客'):
        team=actual[side]
        pool=team['首发']+team['替补']
        matched=[unique_name([name],pool) for name in stats[side]]
        if (None in matched or len(set(matched))!=len(matched)
                or not set(team['首发']+team['替补登场'])<=set(matched)):
            return None
        confirmations[side]=dict(team,完整=True,替补登场=[name for name in matched if name in team['替补']])
    return meta,confirmations


def recover_local_claims(previous):
    for path in previous.glob('近况-*/缺阵声明.json'):
        yield from read(path)


def claim_time(record, meta, raw, kick, allow_date_only=False):
    if record.get('登记') and datetime.fromisoformat(record['登记'])>=kick:
        return False
    fetched=datetime.fromisoformat(meta['checked'])
    if fetched<kick:
        return True
    published=date_in_article(raw)
    if published:
        return published<kick
    # 某些官方文章只显示日期。限定位明确的官方赛前稿，须有同场前瞻措辞。
    if allow_date_only and urlsplit(meta['url']).hostname=='www.wolves.co.uk':
        local=kick.astimezone(LONDON)
        s=visible(raw)
        return bool(re.search(rf'The Preview \| QPR vs Wolves {local.day}(?:st|nd|rd|th) {local:%B %Y}\b',s)
                    and 'to face Queens Park Rangers on Tuesday evening' in s)
    return False


def outfile(old_path, rows):
    def ident(r):
        return tuple(r[k] for k in ('比赛日期','赛事','比赛编号','渠道','球队ID'))+(key(r['球员']),)
    old={}
    if old_path.is_file():
        with old_path.open(newline='') as f:
            old={ident(line):line for line in csv.DictReader(f)}
    for r in rows:
        marker=ident(r)
        if r['结果']!='未核':
            old.pop(marker[:3]+('—','', ''),None)
        elif not r['球员'] and any(k[:3]==marker[:3] and k[-1] for k in old):
            continue
        if marker in old and old[marker]['结果']!='未核' and r['结果']=='未核':
            continue
        old[marker]=r
    out=io.StringIO(newline='')
    writer=csv.DictWriter(out,fieldnames=FIELDS,lineterminator='\n')
    writer.writeheader()
    writer.writerows(old[k] for k in sorted(old))
    replace(old_path,out.getvalue().encode())


def completed_for_normal(day,current_list,original,source):
    by_id = {r['比赛']:r for r in original}
    # 午间窗口跨午夜。只查已经到开球时间、并且没被 9.1 覆盖的今天场次。
    candidates = [f for f in current_list['场次'] if f['比赛'] not in by_id
                  and datetime.fromisoformat(f['开球']).date()==day
                  and datetime.fromisoformat(f['开球'])<now()]
    if candidates:
        raw = {str(r['matchId']):r for r in result_rows(source.client,day)}
        for f in candidates:
            r=raw.get(f['比赛'],{})
            if score_pair(r.get('sectionsNo999','')):
                by_id[f['比赛']]=dict(f,体彩=r['sectionsNo999'])
    return [{**g,**by_id[g['比赛']]} for g in current_list['场次'] if g['比赛'] in by_id]


def score_one(variants, actual):
    if not actual:
        return '未核','未见同场已核实际名单'
    pool=actual['首发']+actual['替补']
    player=unique_name(variants,pool)
    if player in actual['首发']:
        return '错','实际首发'
    if player in actual['替补登场']:
        return '错','实际替补登场'
    if player in actual['替补'] and not actual['完整']:
        return '未核','列于替补，未能仅凭所读资料确认有无上场'
    # 二者都不是同场完整比赛名单时，不能判没上场。
    if not actual['替补'] and not actual['完整']:
        return '未核','有首发、缺完整替补及上场资料'
    if player is None and any(key(n) in key(p) or key(p) in key(n) for n in variants for p in pool):
        return '未核','姓名短写或重名，未能唯一确认'
    return '对','未上场' if player else '同场名单无此人'


def postmatch(day, previous_day, batch, trial=False, locate=None):
    start=monotonic(); folder=local_day(day); previous=local_day(previous_day)
    source=Collector(day)
    references=read(locate) if locate else {}
    if trial:
        games=batch['体彩完场']
    elif (previous/'今日名单.json').exists():
        games=completed_for_normal(day,read(previous/'今日名单.json'),batch['体彩完场'],source)
    else:
        games=[]
    prior = list(recover_local_claims(previous))
    for c in prior:
        raw_ref=c.get('快照')
        if raw_ref and (ROOT/raw_ref).is_file():
            url=urlkey(c['网址'])
            m=read((ROOT/raw_ref).with_suffix('.meta.json'))
            if m['url']==url and m['checked']==c['获取']:
                source.known[url]=m
    rows=[]; notices=[]; sports_cache={}
    for game in sorted(games,key=lambda r:(r.get('开球',''),r['比赛'])):
        gid=game['比赛']; loc=references.get(gid,{})
        kickoff = datetime.fromisoformat(game['开球']) if game.get('开球') else None
        if kickoff is None:
            notices.append(dict(比赛=gid,原因='体彩完场未确认开球时间，不计缺阵'))
        claims=[c for c in prior if c['比赛']==gid]+loc.get('声明',[])
        valid=[]; skip=Counter()
        for c in claims:
            url=urlkey(c['网址']); m,b=source.get(url)
            if not b or not kickoff or not claim_time(c,m,b,kickoff,trial):
                skip['没有可核对的开球前原文']+=1
                continue
            # “赛前稿”和“近况页”分开。近况页只读取开球前留档的声明。
            if c['渠道']=='近况页' and not c.get('登记'):
                skip['无赛前近况页留档']+=1
                continue
            participant = c['球队ID'] in (game['主队ID'],game['客队ID'])
            if not participant or ' '.join(c['核句'].split()) not in visible(b):
                skip['原文核句或球队身份未证实']+=1
                continue
            valid.append((c,m))
        # D-031：API-Football 有首发的以它为准，Sportsmole 和官网退为第二家。
        actual_meta,actual=api_actual(game)
        scorer=score_api if actual else score_one
        if not actual:
            actual_meta,actual=find_actual(source,game,loc,[c['网址'] for c in claims],sports_cache)
        notices.append(dict(比赛=gid,赛事=game['赛事'],主队=game['主队'],客队=game['客队'],
                            已核声明=len(valid),忽略字句=dict(skip),实际=actual_meta['url'] if actual else None))
        groups={}
        supplemental=None
        checked_minutes=False
        for c,m in valid:
            side='主' if c['球队ID']==game['主队ID'] else '客'
            variants=[c['球员'],*c.get('别名',[])]
            result, note=scorer(variants,actual.get(side) if actual else None)
            scoring_meta=actual_meta
            if result=='未核' and actual and note.startswith('列于替补') and scorer is score_one:
                if not checked_minutes:
                    supplemental=official_minutes(source,game,actual_meta,actual,loc)
                    checked_minutes=True
                if supplemental:
                    extra_meta,extra_actual=supplemental
                    result,note=score_one(variants,extra_actual[side])
                    if result!='未核':
                        scoring_meta=extra_meta
                        note+='（欧足联出场时间表）'
            label=c['渠道'] if c['渠道']=='近况页' else m['channel']+'·赛前稿'
            group=(label,c['球队ID'],key(c['球员']))
            row=dict(zip(FIELDS,[str(kickoff.date()),game['赛事'],gid,label,c['球队ID'],c['球员'],
                                result,note,m['url'],m['checked'],scoring_meta['url'] if actual else '',
                                scoring_meta['checked'] if actual else '']))
            if group not in groups:
                groups[group]=row
        if not groups:
            reason='无可定在开球前且明确的缺阵声明' if actual else '未见同场已核实际名单及可计分声明'
            rows.append(dict(zip(FIELDS,[str(kickoff.date() if kickoff else previous_day),game['赛事'],gid,
                    '—','','','未核',reason,'','',actual_meta['url'] if actual else '',
                    actual_meta['checked'] if actual else ''])))
        else:
            rows.extend(groups.values())
    # API-Football 不经网页访问流水，不进外链自查。
    urls={r[k] for r in rows for k in ('声明来源','实际来源') if r[k] and not r[k].startswith(API_BASE)}
    proofs = visit_index(urls)
    if urls!=proofs.keys():
        raise Blocker('赛后来源外链自查缺记录：'+', '.join(sorted(urls-proofs.keys())))
    outfile(ROOT/'数据/渠道记分.csv',rows)
    counts = Counter(r['结果'] for r in rows)
    by_group={}
    for r in rows:
        g=by_group.setdefault((r['赛事'],r['渠道']),Counter())
        g[r['结果']]+=1
    result=dict(范围='体彩指定日完场，手动试跑' if trial else '前一日今日名单的已完场',
                场数=len(games),有实际名单=sum(bool(n.get('实际')) for n in notices),
                可计分场数=len({r['比赛编号'] for r in rows if r['结果'] in ('对','错')}),
                对=counts['对'],错=counts['错'],未核=counts['未核'],
                逐渠道=[dict(赛事=k[0],渠道=k[1],**counts) for k,counts in sorted(by_group.items())],
                场次=notices,错误=[dict(比赛=r['比赛编号'],赛事=r['赛事'],渠道=r['渠道'],球员=r['球员'],说明=r['说明'])
                    for r in rows if r['结果']=='错'],请求数=sum(source.client.counts.values()),
                缺口=sorted(source.client.gaps),用时秒=round(monotonic()-start,2))
    save(folder/'赛后核对.json',result)
    save(folder/'赛后来源自查.json',proofs)
    return result
