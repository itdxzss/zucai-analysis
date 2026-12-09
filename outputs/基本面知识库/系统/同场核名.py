"""用同赛事、北京时间相差至多一天、主客顺序及全场比分核对球队名。"""
import argparse
import csv
import html
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from 球队名册 import ROOT, matches, valid_score

BJ = ZoneInfo('Asia/Shanghai')
UK = ZoneInfo('Europe/London')
DAY = timedelta(days=1)
FIRST = date(2025, 12, 1)
ALIASES = {'欧冠杯':'欧冠', '欧罗巴杯':'欧罗巴', '沙特联':'沙职', '瑞典超':'瑞超', '日职联':'日职',
           '韩K联':'韩职', '美职业':'美职', '巴西甲':'巴甲'}
ROWS = re.compile(r"<tr\b[^>]*\bsId=['\"]?(\d+)['\"]?[^>]*>(.*?)</tr>", re.I|re.S)
CELLS = re.compile(r'<td\b[^>]*>(.*?)</td>', re.I|re.S)
TAGS = re.compile('<[^>]+>')


def fd_codes():
    out = {}
    for line in (ROOT/'实施/任务书.md').read_text().splitlines():
        if line.startswith(('| 一 |', '| 二 |')):
            cells = [s.strip() for s in line.strip('|').split('|')]
            if cells[5] != '—':
                out[cells[5].split('/')[-1]] = cells[1]
    return out


def fd_records(last):
    codes = fd_codes()
    for file in sorted((ROOT/'本机/football-data').glob('*.csv')):
        code = file.stem.split('_')[0]
        if code not in codes:
            continue
        with file.open(encoding='utf-8-sig', errors='replace', newline='') as f:
            for number, row in enumerate(csv.DictReader(f), 2):
                ds = (row.get('Date') or '').strip()
                if not ds:
                    continue
                fmt = '%d/%m/%Y' if len(ds.split('/')[-1])==4 else '%d/%m/%y'
                dt = datetime.strptime(ds, fmt)
                if not FIRST-DAY*2 <= dt.date() <= last+DAY:
                    continue
                tm = (row.get('Time') or '').strip()
                if not tm:
                    continue  # 无时分不能确定跨日，不投票。
                dt = datetime.combine(dt.date(), datetime.strptime(tm,'%H:%M').time(), UK)
                bj = dt.astimezone(BJ).date()
                if not FIRST-DAY <= bj <= last+DAY:
                    continue
                home, away = (row.get(a) or row.get(b) for a,b in [('HomeTeam','Home'), ('AwayTeam','Away')])
                hs, as_ = (row.get(a) or row.get(b) or '' for a,b in [('FTHG','HG'), ('FTAG','AG')])
                if not home or not away or not hs.isdigit() or not as_.isdigit():
                    continue
                yield dict(league=codes[code], date=str(bj), home=home.strip(), away=away.strip(),
                           score=(int(hs),int(as_)), id=(codes[code], str(bj), home, away),
                           ref=f'{file.name}#L{number}')


def titan_records(directory, names):
    for file in sorted(directory.glob('Over_*.htm')):
        base = datetime.strptime(file.stem,'Over_%Y%m%d').date()
        page = file.read_bytes().decode('gb18030', errors='replace')
        for ident, tr in ROWS.findall(page):
            cells = CELLS.findall(tr)
            if len(cells)<7:
                continue
            text = [html.unescape(TAGS.sub('', s)).strip() for s in cells[:6]]
            league, kickoff, state, home, result, away = text
            league = ALIASES.get(league, league)
            if league not in names or state!='完':
                continue
            stamp = re.fullmatch(r'(\d+)日(\d\d:\d\d)',kickoff)
            score = re.fullmatch(r'(\d+)\s*-\s*(\d+)', result)
            if not stamp or not score:
                continue
            actual = next((d for d in (base,base+DAY,base-DAY) if d.day==int(stamp[1])), None)
            if actual is None:
                raise ValueError(f'{file.name} 比赛日期异常：{kickoff}')
            teams = [re.sub(r'\[[^\]]*\]|[(（]中[)）]', '', s).strip() for s in (home,away)]
            yield dict(league=league,date=str(actual),home=teams[0],away=teams[1],
                       score=tuple(map(int,score.groups())),id=ident,ref=file.name+'#'+ident)


def tally(games, records):
    index = defaultdict(dict)
    for rec in records:
        key = (rec['league'],rec['date'],rec['score'])
        index[key][rec['id']] = rec
    ballots = defaultdict(list)
    counts = Counter()
    for game in games:
        if not valid_score(game):
            continue
        result = tuple(map(int,game['sectionsNo999'].split(':')))
        kickoff = date.fromisoformat(game['matchDate'])
        candidates = {}
        for d in (kickoff-DAY,kickoff,kickoff+DAY):
            candidates.update(index.get((game['leagueNameAbbr'],str(d),result),{}))
        counts[len(candidates)]+=1
        if len(candidates)!=1:
            continue
        other = next(iter(candidates.values()))
        for side in ('home','away'):
            ballots[game[side+'TeamId']].append(dict(name=other[side],side=side,
                        matchId=game['matchId'], matchDate=game['matchDate'], ref=other['ref']))
    return ballots, counts


def summary(ballots, teams):
    return Counter('自动' if len({v['name'] for v in vs})==1 and len(vs)>=3 else
                   '冲突' if len({v['name'] for v in vs})>1 else '不足3票'
                   for team in teams for vs in [ballots.get(team,[])])


def analyse(day, site):
    games = list(matches(day))
    last = date.fromisoformat(day)-DAY
    names = {r['leagueNameAbbr'] for r in games}
    if site=='球探':
        directory=ROOT/'快照/球探日历'/day
        missing=[FIRST+DAY*i for i in range((last-FIRST).days+1)
                 if not (directory/(FIRST+DAY*i).strftime('Over_%Y%m%d.htm')).exists()]
        if missing:
            raise ValueError(f'缺 {len(missing)} 个日历页，不能据此核算全期覆盖')
        records=titan_records(directory,names)
    else:
        records=list(fd_records(last))
        names={r['league'] for r in records}
    games=[r for r in games if r['leagueNameAbbr'] in names]
    teams={r[side+'TeamId'] for r in games for side in ('home','away')}
    ballots, counts=tally(games,records)
    folder=ROOT/'本机/球队核对'/day
    folder.mkdir(parents=True,exist_ok=True)
    (folder/(site+'计票.json')).write_text(json.dumps(ballots,ensure_ascii=False,indent=1))
    print(site, len(names),'项赛事',len(teams),'支队',dict(summary(ballots,teams)),
          '候选数分布',dict(sorted(counts.items())))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('day')
    parser.add_argument('site', choices=['球探','football-data'])
    args=parser.parse_args()
    analyse(args.day,args.site)
