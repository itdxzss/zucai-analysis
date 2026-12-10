"""把日更赛果与未赛日历接入重建，保留渠道原值和核对状态。"""
import hashlib
import json
import re
import sqlite3
from collections import Counter
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic

from 历史来源 import FD, TC, QT, expected_files, football_data, freeze, season_for
from 同场核名 import BJ, ALIASES, ROWS, CELLS, score_pair, titan_records
from 存量积分榜 import standings
from 存量入库 import TABLES
from 存量赛程 import clean, csv_rows
from 每日.通用 import LOCAL, ROOT, Blocker, read, save, local_day
from 时间 import iso_time

DAY = timedelta(days=1)
NAMES = {r['中文名']:int(r['leagueId']) for r in csv_rows('赛事.csv')}
LEAGUES = {v:k for k,v in NAMES.items()}
LABELS = ALIASES | {alias:r['中文名'] for r in csv_rows('赛事.csv')
                    for alias in r['球探赛事名'].split('；') if alias}
ROSTER = {r['体彩teamId']:r for r in csv_rows('球队对照表.csv')}
NAMES_BY_SITE = {QT:{}, FD:{}}
for row in [*ROSTER.values(),*csv_rows('非体彩球队.csv')]:
    for site, prefix in ((QT,'球探'),(FD,'football-data')):
        for name in [row[prefix+'名字'],*row[prefix+'别名'].split('；')]:
            if name:
                NAMES_BY_SITE[site][name] = row.get('体彩teamId') or row['本地编号']
TEAM_NAMES = NAMES_BY_SITE[QT]
PROVISIONAL = '单源（待核）'


def pair_key(row):
    return row['league'],row['home_id'],row['away_id']


def candidates(row, rows):
    day = date.fromisoformat(row['date'])
    exact = [candidate for candidate in rows if candidate['date']==row['date']]
    return exact or [candidate for candidate in rows if abs((date.fromisoformat(candidate['date'])-day).days)==1]


def with_ids(row, site):
    return dict(row,home_id=NAMES_BY_SITE[site].get(row['home']),away_id=NAMES_BY_SITE[site].get(row['away']))


def compatible(first, second):
    return (tuple(first['score']) == tuple(second['score']) and
            (not first['half'] or not second['half'] or tuple(first['half']) == tuple(second['half'])))


def calendar_results(capture, day):
    pages = capture['球探']['各页']
    records = {}
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        present = sorted((p for p in pages if p.startswith('Over_') and '快照' in pages[p]),
                         key=lambda p:p != f'Over_{day:%Y%m%d}.htm')
        for name in present:
            src = pages[name]
            path = dest/name
            path.symlink_to(ROOT/src['快照'])
            for r in titan_records(dest,NAMES,LABELS):
                dt = date.fromisoformat(r['date'])
                if abs((dt-day).days)>1:
                    continue
                old = records.get(r['id'])
                if old:
                    signature = ('league','date','time','home','away','score','half')
                    if any(old[k]!=r[k] for k in signature):
                        raise Blocker(f"球探相邻日历对同一完场的字段不一致：{r['id']}")
                    continue
                records[r['id']] = with_ids(dict(r,site=QT,raw={},url=src['url'],checked=src['checked'],
                        season=season_for(r['league'],dt),kick=f"{dt}T{r['time']}:00+08:00"), QT)
            path.unlink()
    return list(records.values())


def local_results(folder, day):
    result = defaultdict(list)
    manifest = read(folder/'来源.json')
    for item in football_data(folder,manifest):
        if abs((item['date']-day).days)>1 or item['score'] is None:
            continue
        row = with_ids(dict(item,date=str(item['date'])), FD)
        result[pair_key(row)].append(row)
    return result


def result_groups(capture, fd_folder):
    day = date.fromisoformat(capture['赛果日期'])
    if not set(str(day+offset*DAY) for offset in (-1,0,1)) <= capture.get('体彩各日',{}).keys():
        raise Blocker('重取含北京日期前后各一天的体彩赛果后再配对')
    records = calendar_results(capture,day)
    qt_index, official_index = defaultdict(list), defaultdict(list)
    for row in records:
        qt_index[pair_key(row)].append(row)
    official_ids = set()
    for games in capture['体彩各日'].values():
        for r in games:
            league = LEAGUES.get(int(r['leagueId']))
            if not league:
                continue
            h,a = str(r['homeTeamId']),str(r['awayTeamId'])
            item = dict(site=TC,league=league,raw_league=r['leagueName'],date=r['matchDate'],
                        home_id=h,away_id=a,home=h,away=a,raw=r,kick=None,
                        season=season_for(league,date.fromisoformat(r['matchDate'])),
                        score=score_pair(r['sectionsNo999']),half=score_pair(r['sectionsNo1']),
                        ref=str(r['matchId']),url=r['来源']['url'],checked=r['来源']['checked'])
            if item['ref'] in official_ids:
                raise Blocker(f"体彩比赛号跨日重复：{item['ref']}")
            official_ids.add(item['ref'])
            official_index[pair_key(item)].append(item)
    fd_index = local_results(fd_folder,day)
    matched, provisional, differences, finished, omissions = [], [], [], [], []
    paired, used = set(), set()
    for key, official in official_index.items():
        for tc in official:
            pairs = candidates(tc,qt_index[key])
            qt = pairs[0] if len(pairs)==1 else None
            if tc['date']!=str(day) and not any(p['date']==str(day) for p in pairs):
                continue
            row = dict(比赛=tc['ref'],赛事=tc['league'],主队ID=tc['home_id'],客队ID=tc['away_id'],
                       主队=tc['raw']['allHomeTeam'],客队=tc['raw']['allAwayTeam'],
                       体彩=tc['raw']['sectionsNo999'])
            if tc['score']:
                finished.append(row)
            used.update(p['id'] for p in pairs)
            if not qt or not tc['score']:
                differences.append(dict(row,原因='体彩无有效全场' if not tc['score'] else
                                    '球探同主客不唯一' if pairs else '球探前后一天没有同主客完场'))
                continue
            row.update(球探=':'.join(map(str,qt['score'])),开球=qt['kick'],球探场次=qt['id'])
            if [item['ref'] for item in candidates(qt,official)]!=[tc['ref']] or qt['id'] in paired:
                raise Blocker(f"体彩与球探在前后一天不能唯一配对：{tc['ref']}、{qt['id']}")
            if not compatible(tc,qt):
                differences.append(dict(row,原因='全场比分不同' if tc['score']!=qt['score'] else '半场比分不同',
                                        体彩半场=tc['half'],球探半场=qt['half']))
                continue
            if tc['home_id'] not in ROSTER or tc['away_id'] not in ROSTER:
                differences.append(dict(row,原因='有体彩球队未入名册'))
                continue
            paired.add(qt['id'])
            matched.append({QT:qt,TC:tc})

    target = [r for r in records if r['date']==str(day)]
    singles = []
    for qt in target:
        key = pair_key(qt)
        if qt['id'] in used:
            continue
        row = dict(赛事=qt['league'],主队=qt['home'],客队=qt['away'],球探=':'.join(map(str,qt['score'])),
                   球探场次=qt['id'])
        if not all(key):
            omissions.append(dict(row,原因='球探球队尚无核定名或本地编号，暂不能入库'))
            continue
        if candidates(qt,official_index[key]):
            omissions.append(dict(row,原因='有前后一天的挂牌记录，需核定同场后才能入库'))
            continue
        matches = candidates(qt,fd_index.get(key,()))
        if matches and (len(matches)!=1 or [item['id'] for item in candidates(matches[0],qt_index[key])]!=[qt['id']]):
            raise Blocker(f"本机 Football-data 和球探在前后一天不能唯一配对：{qt['id']}")
        if matches:
            fd = matches[0]
            if not compatible(qt,fd):
                raise Blocker(f"本机 Football-data 与球探比分不一致：{fd['ref']} 和 {qt['id']}")
            matched.append({QT:qt,FD:fd})
        else:
            singles.append(dict(row,原因='体彩未售且本机 Football-data 无同场赛果'))
            provisional.append({QT:dict(qt,state=PROVISIONAL)})

    return dict(双源=matched,单源入库=provisional,差异=differences,球探单源=singles,
                球探缺口=omissions,体彩完场=finished,球探完场=len(target))


def batch_games(batch):
    return [*batch['双源'],*batch.get('单源入库',[])]


def next_fixtures(capture):
    seen = set()
    fixtures = []
    for name, meta in capture['球探']['各页'].items():
        if not name.startswith('Next_') or '快照' not in meta:
            continue
        page_day = datetime.strptime(name,'Next_%Y%m%d.htm').date()
        raw = (ROOT/meta['快照']).read_bytes().decode('gb18030',errors='replace')
        for ident, tr in ROWS.findall(raw):
            cells = CELLS.findall(tr)
            if len(cells)<6 or ident in seen:
                continue
            label, clock, state, h, score, a = map(clean,cells[:6])
            league = LABELS.get(label,label)
            if league not in NAMES or score!='-':
                continue
            hd,ad = [re.sub(r'\[[^\]]*\]|[(（]中[)）]','',n).strip() for n in (h,a)]
            hi,ai = TEAM_NAMES.get(hd),TEAM_NAMES.get(ad)
            if not any(ROSTER.get(t,{}).get('本季范围')=='是' for t in (hi,ai)):
                continue
            for year in (page_day.year,page_day.year+1,page_day.year-1):
                try:
                    kick = datetime.strptime(f'{year}-{clock}','%Y-%m-%d %H:%M').replace(tzinfo=BJ)
                    if abs((kick.date()-page_day).days)<=1:
                        break
                except ValueError:
                    pass
            else:
                continue
            if kick<iso_time(meta['checked']):
                continue
            seen.add(ident)
            fixtures.append(dict(zip(TABLES['赛季赛程'].split(),[
                'QT'+ident,league,season_for(league,kick.date()),str(kick.date()),kick.isoformat(timespec='seconds'),
                hi,hd,ai,ad,state or '未赛',None,[dict(channel=QT,url=meta['url'],checked=meta['checked'],ref=ident)]])))
    return fixtures


def current_football_data():
    base = ROOT/'快照/历史导入来源'
    latest = max(base.glob('20*'))
    old = read(latest/'来源.json')
    changed,missing = [],[]
    for name in expected_files():
        file = ROOT/'本机/football-data'/name
        try:
            blob = hashlib.sha256(file.read_bytes()).hexdigest()
        except FileNotFoundError:
            missing.append(name)
            continue
        if old['足球文件'].get(name,{}).get('sha256')!=blob:
            changed.append(name)
    if not changed:
        return dict(批次=latest.name,变动=[],缺=missing)
    # 原文件正替换而暂时读不到时，只继承上一个合法快照。
    selected = freeze(old['体彩快照日期'],previous=latest)
    new = read(selected/'来源.json')
    changed = [k for k,v in new['足球文件'].items() if old['足球文件'].get(k,{}).get('sha256')!=v['sha256']]
    return dict(批次=selected.name,变动=sorted(changed),缺=new['缺文件'],读取时变动=new['读取时变动'])


def daily_files():
    return sorted(LOCAL.glob('????-??-??/入库批次.json'))


def was_available(db, lid, row):
    day = date.fromisoformat(row['date'])
    matches = db.execute("""SELECT 比赛ID,半场比分,全场比分,体彩matchId,开球日期 FROM 比赛
        WHERE 赛事=? AND 主队ID=? AND 客队ID=? AND 开球日期 BETWEEN ? AND ?""",
        (lid,row['home_id'],row['away_id'],str(day-DAY),str(day+DAY))).fetchall()
    matches = [m for m in matches if m[4]==str(day)] or matches
    if len(matches)>1:
        raise Blocker(f"库内前后一天同主客多场：{day} {pair_key(row)}")
    return matches[0] if matches else None


def merge_result(db, leagues, group):
    from 重建 import load_games, load_game_sources, score
    row = group[QT]
    lid = leagues[row['league']]
    tc = group.get(TC)
    existing = was_available(db,lid,row)
    if not existing:
        load_games(db,[group],leagues)
        return
    mid,half,full,sport_id,_ = existing
    if (full and full!=score(row['score']) or
            half and row['half'] and half!=score(row['half']) or
            tc and sport_id is not None and str(sport_id)!=tc['ref']):
        raise Blocker(f"日更与库内同场资料冲突：{row['ref']}")
    previous = {site:(ht,ft) for site,ht,ft in db.execute(
        'SELECT 渠道,半场比分,全场比分 FROM 比赛来源 WHERE 比赛ID=?',(mid,))}
    additions = {}
    for site,item in group.items():
        if site in previous:
            p_half,p_full = previous[site]
            if (p_full and p_full != score(item['score']) or
                    p_half and item['half'] and p_half!=score(item['half'])):
                raise Blocker(f"日更与库内同渠道比分冲突：{site} {item['ref']}")
            if p_full is None:
                db.execute('UPDATE 比赛来源 SET 全场比分=?,半场比分=COALESCE(半场比分,?),状态=? WHERE 比赛ID=? AND 渠道=?',
                           (score(item['score']),score(item['half']),item.get('state','完'),mid,site))
        else:
            additions[site] = item
    # 沿用球探确认的北京时间开球日，渠道原日期仍保存在比赛来源。
    db.execute('UPDATE 比赛 SET 开球日期=?,开球时间=?,半场比分=COALESCE(半场比分,?),'
               '全场比分=?,体彩matchId=COALESCE(体彩matchId,?) WHERE 比赛ID=?',
               (row['date'],row['kick'],score((tc or row)['half'] or row['half']),
                score(row['score']),tc['ref'] if tc else None,mid))
    load_game_sources(db,mid,additions)
    count = db.execute('SELECT COUNT(*) FROM 比赛来源 WHERE 比赛ID=? AND 全场比分=?',
                       (mid,score(row['score']))).fetchone()[0]
    state = '完' if count>=2 else PROVISIONAL
    db.execute('UPDATE 比赛来源 SET 状态=? WHERE 比赛ID=? AND 渠道=?',(state,mid,QT))


def load_daily(db, leagues):
    files = [(p,read(p)) for p in daily_files()]
    for _,batch in files:
        for group in batch_games(batch):
            merge_result(db,leagues,group)
    for p,batch in files:
        day = p.parent.name
        # 本日未赛只取重新公布的球探日历。已完场定位存在比赛表。
        fixed = batch['未赛']
        for name, rows in (('赛季赛程',fixed),('赛季积分榜',standings(db,date.fromisoformat(day),batch['榜页']))):
            fields = TABLES[name].split()
            db.execute(f'DELETE FROM "{name}" WHERE 日期=?',(day,))
            db.executemany(f'INSERT INTO "{name}" VALUES ({",".join("?" for _ in range(len(fields)+1))})',
                           ([day,*[json.dumps(r[k],ensure_ascii=False) if isinstance(r[k],(list,dict)) else r[k]
                                   for k in fields]] for r in rows))
    # D-031：9.1 对上且比分一致的 API-Football 赛果，当一个来源并进来。
    from 每日.接口 import load_api_results
    load_api_results(db, LOCAL)


def stored_results(db, games):
    from 重建 import score
    stored = {}
    for group in games:
        row = group[QT]
        match = was_available(db,NAMES[row['league']],row)
        if not match or not match[2]:
            continue
        mid = match[0]
        sources = [r[0] for r in db.execute(
            'SELECT 渠道 FROM 比赛来源 WHERE 比赛ID=? AND 全场比分=?',(mid,score(row['score'])))]
        stored[row['id']] = (mid,sources)
    return stored


def source_summary(after, batch):
    """来源计数、双源一致、球探单源。process 和 recount 共用。"""
    source_counts = Counter('体彩加球探' if TC in channels else
                            '本机文件加球探' if FD in channels else
                            'API加球探' if 'API-Football' in channels else PROVISIONAL
                            for _,channels in after.values())
    return dict(双源一致=len(after)-source_counts[PROVISIONAL],来源计数=dict(source_counts),
                球探单源=[r for r in batch['球探单源'] if r['球探场次'] in after and len(after[r['球探场次']][1])==1])


def recount(day, kb_path=None, folder=None):
    """D-032：早上 API 赛果并进知识库.db 以后，重算 早更新.json 的 来源计数、双源一致、球探单源，
    让日报 9.1 一节和 API 一节对得上。没有 早更新.json 或 入库批次.json 就不动，返回 None。"""
    folder = Path(folder) if folder else local_day(day)
    early_path, batch_path = folder/'早更新.json', folder/'入库批次.json'
    if not early_path.is_file() or not batch_path.is_file():
        return None
    early, batch = read(early_path), read(batch_path)
    kb_path = kb_path or ROOT/'知识库.db'
    with sqlite3.connect('file:'+str(kb_path)+'?mode=ro',uri=True) as db:
        after = stored_results(db,batch_games(batch))
    new = source_summary(after,batch)
    old = {k:early.get(k) for k in new}
    if new != old:
        early.update(new)
        early['接口并入后重算'] = dict(原双源一致=old['双源一致'],原来源计数=old['来源计数'],
                               原球探单源场数=len(old['球探单源'] or []))
        save(early_path,early)
    return dict(early_path=str(early_path),改动=new != old,**{k:new[k] for k in ('双源一致','来源计数')})


def process(day, capture):
    from subprocess import run
    start = monotonic()
    folder = local_day(day)
    fd = current_football_data()
    folder_fd = ROOT/'快照/历史导入来源'/fd['批次']
    batch = result_groups(capture,folder_fd)
    games = batch_games(batch)
    batch['赛果日期'] = capture['赛果日期']
    batch['未赛'] = next_fixtures(capture)
    batch['榜页'] = capture['Sportsmole']
    path = folder/'入库批次.json'
    old = path.read_bytes() if path.is_file() else None
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        before = stored_results(db,games)
    save(path,batch)
    try:
        result = run(['python3',str(ROOT/'系统/重建.py'),'--仅重建数据库','--快照',fd['批次']],
                     capture_output=True,text=True,check=False)
        if result.returncode:
            raise Blocker('重建未发布：'+(result.stderr.strip().splitlines() or ['无错误输出'])[-1])
    except BaseException:
        if old is None:
            path.unlink(missing_ok=True)
        else:
            from 每日.通用 import replace
            replace(path,old)
        raise
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        after = stored_results(db,games)
        if (len(after)!=len(games) or len({mid for mid,_ in after.values()})!=len(games)
                or any(not set(g)<=set(after[g[QT]['id']][1]) for g in games)):
            raise Blocker('重建后日更比赛数或有效来源不一致')
        mismatches = []
        coverage = defaultdict(lambda:dict(库榜行=0,对照行=0,差异行=0))
        for league,team,compared,diff,reason in db.execute(
                'SELECT 赛事,球队,渠道榜,差异,原因 FROM 赛季积分榜 WHERE 日期=? ORDER BY 赛事,球队',(str(day),)):
            row = coverage[league]
            row['库榜行']+=1
            if compared:
                row['对照行']+=1
                if (dif:=json.loads(diff)):
                    row['差异行']+=1
                    mismatches.append(dict(赛事=league,球队=team,差异=dif,说明=reason))
    result = dict(入库=len(after),**source_summary(after,batch),其中新增=len(after.keys()-before.keys()),
                  已在库=len(before),体彩完场数=len(batch['体彩完场']),球探完场数=batch['球探完场'],体彩差异=batch['差异'],
                  球探缺口=batch['球探缺口'],未赛场数=len(batch['未赛']),未赛公布截止=capture['球探']['未赛公布截止'],
                  比对覆盖={name:coverage[name] for name in NAMES},榜差异=mismatches,本机文件=fd,
                  重建=result.stdout.strip(),用时秒=round(monotonic()-start,2))
    save(folder/'早更新.json',result)
    return result
