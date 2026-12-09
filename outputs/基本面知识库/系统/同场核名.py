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
ALIASES = {'欧会杯':'欧协联', '欧冠杯':'欧冠', '欧罗巴杯':'欧罗巴', '沙特联':'沙职', '瑞典超':'瑞超', '日职联':'日职',
           '韩K联':'韩职', '美职业':'美职', '巴西甲':'巴甲'}
# 日历把部分联赛的东西区、升降级或附加赛写在赛事名末尾。
for parent, variants in {
    '日职': ['日职联东','日职联西'], '德乙':['德乙升','德乙降'],
    '英冠':['英冠升','英冠附'], '法乙':['法乙保','法乙升','法乙附'],
    '荷甲':['荷甲附'], '荷乙':['荷乙附','荷乙附4'], '韩职':['韩K联升','韩K联冠','韩K联降'],
    '挪超':['挪超保'], '澳超':['澳超附'], '芬超':['芬超冠','芬超降'],
    '葡超':['葡甲升']  # 卡萨比亚与杜连斯两回合，在体彩列为葡超。
}.items():
    ALIASES.update(dict.fromkeys(variants,parent))
ROWS = re.compile(r"<tr\b[^>]*\bsId=['\"]?(\d+)['\"]?[^>]*>(.*?)</tr>", re.I|re.S)
CELLS = re.compile(r'<td\b[^>]*>(.*?)</td>', re.I|re.S)
TAGS = re.compile('<[^>]+>')


def score_pair(text):
    m = re.fullmatch(r'\s*(\d+)\s*[:-]\s*(\d+)\s*', text or '')
    return tuple(map(int, m.groups())) if m else None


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
                           half=score_pair(f"{row.get('HTHG')}:{row.get('HTAG')}"),
                           score=(int(hs),int(as_)), id=(codes[code], str(bj), home, away),
                           ref=f'{file.name}#L{number}')


def titan_records(directory, names, aliases=ALIASES):
    for file in sorted(directory.glob('Over_*.htm')):
        base = datetime.strptime(file.stem,'Over_%Y%m%d').date()
        page = file.read_bytes().decode('gb18030', errors='replace')
        for ident, tr in ROWS.findall(page):
            cells = CELLS.findall(tr)
            if len(cells)<7:
                continue
            text = [html.unescape(TAGS.sub('', s)).strip() for s in cells[:6]]
            league, kickoff, state, home, result, away = text
            raw_league = league
            league = aliases.get(league, league)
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
            yield dict(league=league,raw_league=raw_league,date=str(actual),time=stamp[2],home=teams[0],away=teams[1],
                       half=score_pair(html.unescape(TAGS.sub('',cells[6])).strip()),
                       score=tuple(map(int,score.groups())),id=ident,ref=file.name+'#'+ident)


def fixed_names(ballots):
    candidates = {team:votes[0]['name'] for team,votes in ballots.items()
                  if len(votes)>=3 and len({v['name'] for v in votes})==1}
    counts = Counter(candidates.values())
    return {team:name for team,name in candidates.items() if counts[name]==1}


def vote(ballots, game, other, round_no):
    for side in ('home','away'):
        ballots[game[side+'TeamId']].append(dict(
            name=other[side], side=side, matchId=game['matchId'], matchDate=game['matchDate'],
            ref=other['ref'], kind='直接' if round_no==0 else '传递', round=round_no))


def tally(games, records, *, half=True, propagate=True):
    index = defaultdict(dict)
    for rec in records:
        index[rec['league'],rec['date'],rec['score']][rec['id']] = rec
    ballots = defaultdict(list)
    pending = []
    for game in games:
        if not valid_score(game):
            continue
        result = score_pair(game['sectionsNo999'])
        halftime = score_pair(game['sectionsNo1']) if half else None
        kickoff = date.fromisoformat(game['matchDate'])
        choices = {}
        for d in (kickoff-DAY,kickoff,kickoff+DAY):
            choices.update(index.get((game['leagueNameAbbr'],str(d),result),{}))
        choices = [r for r in choices.values()
                   if not halftime or not r['half'] or halftime==r['half']]
        if len(choices)==1:
            vote(ballots, game, choices[0], 0)
        elif len(choices)>1:
            pending.append((game,choices))
    fixed = {}
    round_no = 0
    while propagate and pending:
        new = fixed_names(ballots)
        if fixed == new:
            break
        fixed = new
        owners = {name:team for team,name in fixed.items()}
        remaining = []
        round_no += 1
        for game, choices in pending:
            viable = [r for r in choices if all(
                fixed.get(game[side+'TeamId'],r[side])==r[side]
                and owners.get(r[side],game[side+'TeamId'])==game[side+'TeamId']
                for side in ('home','away'))]
            if len(viable)==1:
                vote(ballots,game,viable[0],round_no)
            elif viable:
                remaining.append((game,viable))
        pending = remaining
    return ballots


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
    volumes=Counter(r[side+'TeamId'] for r in games if valid_score(r) for side in ('home','away'))
    if site=='football-data':
        for label, half, propagate in [('原法',False,False),('原法加传递',False,True)]:
            baseline=tally(games,records,half=half,propagate=propagate)
            print(label,len(fixed_names(baseline)), '/',len(volumes),
                  '冲突',sum(len({v['name'] for v in vs})>1 for vs in baseline.values()))
    ballots=tally(games,records)
    fixed=fixed_names(ballots)
    folder=ROOT/'本机/球队核对'/day
    folder.mkdir(parents=True,exist_ok=True)
    (folder/(site+'计票.json')).write_text(json.dumps(ballots,ensure_ascii=False,indent=1))
    status = {}
    for team in sorted(teams):
        votes = ballots.get(team, [])
        names_voted = Counter(v['name'] for v in votes)
        if volumes[team] < 3:
            method = '场次不足'
        elif team in fixed:
            method = '自动'
        elif len(names_voted) > 1:
            method = '冲突'
        else:
            method = '人工核对'
        status[team] = {'有效赛果': volumes[team], '状态': method, '自动名字': fixed.get(team),
                        '直接票': sum(v['kind']=='直接' for v in votes),
                        '传递票': sum(v['kind']=='传递' for v in votes), '各名字得票': names_voted}
    (folder/(site+'核名状态.json')).write_text(json.dumps(status,ensure_ascii=False,indent=1))
    short=sorted(i for i in teams if volumes[i]<3)
    print(site,len(names),'项赛事',len(teams),'支队；有有效赛果',len(volumes),
          '场次不足',len(short),'自动',len(fixed),'分母含/不含场次不足',len(teams),len(teams)-len(short),
          '冲突',sum(len({v['name'] for v in vs})>1 for vs in ballots.values()),
          '球队票数',dict(Counter(v['kind'] for vs in ballots.values() for v in vs)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('day')
    parser.add_argument('site', choices=['球探','football-data'])
    args=parser.parse_args()
    analyse(args.day,args.site)
