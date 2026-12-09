"""把双源同比分赛果与公开未赛日历接入重建，保留渠道原值。"""
import hashlib
import json
import re
import sqlite3
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic

from 历史来源 import TC, QT, expected_files, freeze, season_for
from 同场核名 import BJ, ALIASES, ROWS, CELLS, score_pair, titan_records
from 存量积分榜 import standings
from 存量入库 import TABLES
from 存量赛程 import clean, csv_rows
from 每日.通用 import LOCAL, ROOT, Blocker, read, save, local_day

DAY = timedelta(days=1)
NAMES = {r['中文名']:int(r['leagueId']) for r in csv_rows('赛事.csv')}
LEAGUES = {v:k for k,v in NAMES.items()}
LABELS = ALIASES | {alias:r['中文名'] for r in csv_rows('赛事.csv')
                    for alias in r['球探赛事名'].split('；') if alias}
ROSTER = {r['体彩teamId']:r for r in csv_rows('球队对照表.csv')}
TEAM_NAMES = {}
for row in [*ROSTER.values(),*csv_rows('非体彩球队.csv')]:
    for name in [row['球探名字'],*row['球探别名'].split('；')]:
        if name:
            TEAM_NAMES[name] = row.get('体彩teamId') or row['本地编号']


def result_groups(capture):
    day = date.fromisoformat(capture['赛果日期'])
    pages = capture['球探']['各页']
    records = {}
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        # 优先采用页面日期等于开球日期的定位，邻页只补覆盖。
        present = sorted((p for p in pages if p.startswith('Over_') and '快照' in pages[p]),
                         key=lambda p:p != f'Over_{day:%Y%m%d}.htm')
        for name in present:
            src = pages[name]
            path = dest/name
            path.symlink_to(ROOT/src['快照'])
            for r in titan_records(dest,NAMES,LABELS):
                if r['date']!=str(day):
                    continue
                old = records.get(r['id'])
                if old:
                    signature = ('league','date','time','home','away','score','half')
                    if any(old[k]!=r[k] for k in signature):
                        raise Blocker(f"球探相邻日历对同一完场的字段不一致：{r['id']}")
                    continue
                records[r['id']] = dict(r,url=src['url'],checked=src['checked'])
            path.unlink()

    by_pair = defaultdict(list)
    for r in records.values():
        by_pair[r['league'],TEAM_NAMES.get(r['home']),TEAM_NAMES.get(r['away'])].append(r)
    matched, differences, finished = [], [], []
    used = set()
    for official in capture['体彩']:
        lid = int(official['leagueId'])
        league = LEAGUES.get(lid)
        ident = str(official['matchId'])
        final = score_pair(official['sectionsNo999'])
        if not league:
            continue
        h,a = str(official['homeTeamId']),str(official['awayTeamId'])
        pairs = by_pair[league,h,a]
        row = dict(比赛=ident,赛事=league,主队ID=h,客队ID=a,主队=official['allHomeTeam'],
                   客队=official['allAwayTeam'],体彩=official['sectionsNo999'])
        if final:
            finished.append(row)
        if len(pairs)!=1 or not final:
            differences.append(dict(row,原因='体彩无有效全场' if not final else
                                    '球探同日同主客不唯一' if pairs else '球探无同日已核名场次'))
            continue
        qt = pairs[0]
        row.update(球探=':'.join(map(str,qt['score'])),开球=f"{day}T{qt['time']}:00+08:00",球探场次=qt['id'])
        used.add(qt['id'])
        half = score_pair(official['sectionsNo1'])
        if qt['score']!=final or half and qt['half'] and half!=qt['half']:
            differences.append(dict(row,原因='全场比分不同' if qt['score']!=final else '半场比分不同',
                                    体彩半场=official['sectionsNo1'],球探半场=qt['half']))
            continue
        if h not in ROSTER or a not in ROSTER:
            differences.append(dict(row,原因='有体彩球队未入名册'))
            continue
        shared = dict(league=league,date=str(day),kick=row['开球'],season=season_for(league,day),
                      home_id=h,away_id=a)
        matched.append({
            QT: dict(shared,site=QT,raw_league=qt['raw_league'],home=qt['home'],away=qt['away'],raw={},
                     score=qt['score'],half=qt['half'],ref=qt['ref'],url=qt['url'],checked=qt['checked']),
            TC: dict(shared,site=TC,raw_league=official['leagueName'],home=h,away=a,raw=official,
                     score=final,half=half,ref=ident,url=official['来源']['url'],checked=official['来源']['checked'])
        })
    only_qt = [dict(赛事=row['league'],主队=row['home'],客队=row['away'],球探=':'.join(map(str,row['score'])),
                    球探场次=ident,原因='体彩未找到按已核队名配对的完场') for ident,row in records.items() if ident not in used]
    return dict(双源=matched,差异=differences,球探单源=only_qt,体彩完场=finished,球探完场=len(records))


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
            if kick<datetime.fromisoformat(meta['checked']):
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
        if not file.is_file():
            missing.append(name)
            continue
        blob = hashlib.sha256(file.read_bytes()).hexdigest()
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
    key = (lid,row['home_id'],row['away_id'])
    matches = db.execute("""SELECT 比赛ID,半场比分,全场比分,体彩matchId FROM 比赛
        WHERE 赛事=? AND 主队ID=? AND 客队ID=? AND 开球日期=?""",(*key,row['date'])).fetchall()
    if len(matches)>1:
        raise Blocker(f"库内同日同主客多场：{row['date']} {key}")
    return matches[0] if matches else None


def load_daily(db, leagues):
    # 重建入口以脚本运行时__main__也可调用，函数定义本身不会再次执行主程序。
    from 重建 import load_games, load_game_sources, score
    files = [(p,read(p)) for p in daily_files()]
    for _,batch in files:
        for group in batch['双源']:
            row = group[TC]
            existing = was_available(db,leagues[row['league']],row)
            if not existing:
                load_games(db,[group],leagues)
                continue
            mid,half,full,sport_id = existing
            if (full and full!=score(row['score']) or
                    half and row['half'] and half!=score(row['half']) or
                    sport_id is not None and str(sport_id)!=row['ref']):
                raise Blocker(f"日更与库内同场资料冲突：{row['ref']}")
            previous = {site:(ht,ft) for site,ht,ft in db.execute(
                'SELECT 渠道,半场比分,全场比分 FROM 比赛来源 WHERE 比赛ID=?',(mid,))}
            additions = {}
            for site,item in group.items():
                if site in previous:
                    p_half,p_full = previous[site]
                    if p_full != score(item['score']) or p_half and item['half'] and p_half!=score(item['half']):
                        raise Blocker(f"日更与库内同渠道比分冲突：{site} {item['ref']}")
                else:
                    additions[site] = item
            db.execute('UPDATE 比赛 SET 开球时间=COALESCE(开球时间,?), 半场比分=COALESCE(半场比分,?), '
                       '全场比分=?,体彩matchId=? WHERE 比赛ID=?',
                       (row['kick'],score(row['half'] or group[QT]['half']),score(row['score']),row['ref'],mid))
            load_game_sources(db,mid,additions)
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


def existing_ids(db, rows):
    return {row[0] for row in db.execute('SELECT 体彩matchId FROM 比赛 WHERE 体彩matchId IS NOT NULL')
            if str(row[0]) in rows}


def process(day, capture):
    from subprocess import run
    start = monotonic()
    folder = local_day(day)
    batch = result_groups(capture)
    batch['赛果日期'] = capture['赛果日期']
    batch['未赛'] = next_fixtures(capture)
    batch['榜页'] = capture['Sportsmole']
    path = folder/'入库批次.json'
    old = path.read_bytes() if path.is_file() else None
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        before = existing_ids(db,{r[TC]['ref'] for r in batch['双源']})
    fd = current_football_data()
    save(path,batch)
    try:
        result = run(['python3',str(ROOT/'系统/重建.py'),'--仅重建数据库','--快照',fd['批次']],
                     capture_output=True,text=True,check=False)
        if result.returncode:
            raise Blocker('重建未发布：'+result.stderr.splitlines()[-1])
    except BaseException:
        if old is None:
            path.unlink(missing_ok=True)
        else:
            from 每日.通用 import replace
            replace(path,old)
        raise
    with sqlite3.connect('file:'+str(ROOT/'知识库.db')+'?mode=ro',uri=True) as db:
        pairs = {r[TC]['ref'] for r in batch['双源']}
        after = existing_ids(db,pairs)
        if {str(x) for x in after} != pairs:
            raise Blocker('重建后双源入库数量不一致')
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
    result = dict(双源一致=len(matched:=batch['双源']),其中新增=len(after-before),已在库=len(before),
                  体彩完场数=len(batch['体彩完场']),球探完场数=batch['球探完场'],体彩差异=batch['差异'],
                  球探单源=batch['球探单源'],未赛场数=len(batch['未赛']),未赛公布截止=capture['球探']['未赛公布截止'],
                  比对覆盖={name:coverage[name] for name in NAMES},榜差异=mismatches,本机文件=fd,重建=result.stdout.strip(),用时秒=round(monotonic()-start,2))
    save(folder/'早更新.json',result)
    return result
