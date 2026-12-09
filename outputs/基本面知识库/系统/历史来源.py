"""2A 输入快照及逐场读取。只读本机文件；日期统一为北京时间。"""
import csv
import hashlib
import io
import json
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

from 同场核名 import BJ, UK, FIRST, score_pair, titan_records
from 球队名册 import ROOT, matches

FD, QT, TC = 'football-data.co.uk', '球探', '体彩官网'
CALENDAR = {'瑞超','挪超','芬超','韩职','美职','巴甲'}
SEASONS = ('2425','2526','2627')


def competitions():
    with (ROOT/'数据/赛事.csv').open(newline='') as f:
        return list(csv.DictReader(f))


def fd_codes():
    return {r['football-data代码'].split('/')[-1]:r['中文名']
            for r in competitions() if r['football-data代码']}


def expected_files():
    for code, league in fd_codes().items():
        if league in CALENDAR or league=='日职':
            yield code+'.csv'
        else:
            for season in SEASONS:
                yield f'{code}_{season}.csv'


def freeze(day, previous=None):
    dest=ROOT/'快照/历史导入来源'
    dest.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        build=Path(tmp)/'输入'
        build.mkdir()
        manifest={'体彩快照日期':day, '足球文件':{}, '缺文件':[], '读取时变动':[], '球探页':{}}
        for name in expected_files():
            src=ROOT/'本机/football-data'/name
            try:
                before = src.stat()
                data = src.read_bytes()
                after = src.stat()
            except FileNotFoundError:
                manifest['缺文件'].append(name)
                continue
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, len(data), after.st_mtime_ns):
                manifest['读取时变动'].append(name)
                continue
            code,*season=src.stem.split('_')
            route=f'mmz4281/{season[0]}/{code}.csv' if season else 'new/'+name
            manifest['足球文件'][name]=dict(url='https://www.football-data.co.uk/'+route,
                checked=datetime.now(BJ).isoformat(timespec='seconds'), sha256=hashlib.sha256(data).hexdigest())
            (build/name).write_bytes(data)
        if previous:
            retained = json.loads((previous/'来源.json').read_text())['足球文件']
            for name, meta in retained.items():
                if name not in manifest['足球文件']:
                    (build/name).write_bytes((previous/name).read_bytes())
                    manifest['足球文件'][name] = meta
        ledger=ROOT/'本机/访问流水/球探.jsonl'
        for line in ledger.read_text().splitlines():
            m=json.loads(line)
            name=m['url'].split('/')[-1]
            if m.get('status')==200 and name.startswith('Over_') and m['checked'].startswith(day):
                manifest['球探页'][name]=dict(url=m['url'],checked=m['checked'])
        manifest['建档时间']=datetime.now(BJ).isoformat(timespec='seconds')
        (build/'来源.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        path=dest/datetime.now(BJ).strftime('%Y%m%d-%H%M%S-%f')
        build.rename(path)
    return path


def season_for(league, dt):
    if league == '日职':
        if dt.year < 2026:
            return str(dt.year)
        if dt.year == 2026 and 2 <= dt.month <= 6:
            return '2026特别'
        if dt.year == 2026 and dt.month < 8:
            raise ValueError(f'日职特别赛季与秋春赛季之外的日期：{dt}')
        first = dt.year - (dt.month < 8)
        return f'{first}/{first+1}'
    if league in CALENDAR:
        return str(dt.year)
    first=dt.year-(dt.month<7)
    return f'{first}-{str(first+1)[-2:]}'


def football_data(folder, manifest):
    codes=fd_codes()
    for file,m in manifest['足球文件'].items():
        blob=(folder/file).read_bytes()
        if hashlib.sha256(blob).hexdigest()!=m['sha256']:
            raise ValueError(f'快照校验失败 {file}')
        code,*season=Path(file).stem.split('_')
        for line,r in enumerate(csv.DictReader(io.StringIO(blob.decode('utf-8-sig'))),2):
            if not r.get('Date'):
                continue
            label=r.get('Season')
            if label and label not in ('2024','2025','2026','2026/2027'):
                continue
            if label is None:
                label = f'20{season[0][:2]}-{season[0][2:]}'
            local=datetime.strptime(r['Date'],'%d/%m/%Y' if len(r['Date'].split('/')[-1])==4 else '%d/%m/%y').date()
            tm=(r.get('Time') or '').strip()
            dt=datetime.combine(local,time.fromisoformat(tm),UK).astimezone(BJ) if tm else None
            if dt is None:
                raise ValueError(f'{file}:{line} 无时分，无法确认英区跨日')
            def goals(a,b):
                return score_pair(f'{r.get(a)}:{r.get(b)}')
            yield dict(site=FD,league=codes[code],raw_league=r.get('Div') or r['League'],date=dt.date(),kick=dt.isoformat(timespec='seconds'),
                season=label,home=r.get('HomeTeam') or r['Home'],away=r.get('AwayTeam') or r['Away'],
                half=goals('HTHG','HTAG'),score=goals('FTHG','FTAG') or goals('HG','AG'),
                ref=f'{file}#L{line}',url=m['url'],checked=m['checked'],raw=r)


def all_rows(folder, manifest, leagues):
    day=manifest['体彩快照日期']
    until=date.fromisoformat(day)-timedelta(days=1)
    yield from football_data(folder,manifest)
    labels = {label:r['中文名'] for r in competitions() for label in r['球探赛事名'].split('；')}
    directory = ROOT/'快照/球探日历'/day
    for n in range((until-FIRST).days+1):
        name = (FIRST+timedelta(days=n)).strftime('Over_%Y%m%d.htm')
        if name not in manifest['球探页'] or not (directory/name).is_file():
            raise ValueError(f'球探日历或来源缺页：{name}')
    for r in titan_records(directory,leagues,labels):
        dt=date.fromisoformat(r['date'])
        if FIRST<=dt<=until:
            m=manifest['球探页'][r['ref'].split('#')[0]]
            yield dict(r,site=QT,date=dt,kick=f"{dt}T{r['time']}:00+08:00",
                       season=season_for(r['league'],dt),url=m['url'],checked=m['checked'],raw={})
    for r in matches(day, set(leagues.values())):
        dt=date.fromisoformat(r['matchDate'])
        yield dict(site=TC,league=r['leagueNameAbbr'],raw_league=r['leagueName'],date=dt,kick=None,season=season_for(r['leagueNameAbbr'],dt),
                   home=str(r['homeTeamId']),away=str(r['awayTeamId']),half=score_pair(r['sectionsNo1']),
                   score=score_pair(r['sectionsNo999']),ref=str(r['matchId']),url=r['url'],checked=r['checked'],raw=r)
