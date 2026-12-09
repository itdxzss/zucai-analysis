"""用现有球探日历补本季范围内欧战队的国内赛果。所有输入均为本机快照。"""
import csv
import json
from datetime import date, timedelta
from pathlib import Path

from 历史来源 import QT, competitions, season_for
from 同场核名 import titan_records
from 球队名册 import ROOT

# 仅在本库使用的赛事 ID。负数与体彩 leagueId 分开。
LOCAL = {name: -n for n, name in enumerate(
    '丹麦超 克亚甲 匈甲 土超 塞浦甲 奥甲 希腊超 捷甲 斯亚甲 斯伐超 比甲 波兰超 罗甲 苏超 葡甲 阿塞超'.split(), 1)}


def team_rows(name):
    with (ROOT/'数据'/name).open(newline='') as f:
        return list(csv.DictReader(f))


def domestic_rows(manifest):
    full = {r['中文名'] for r in competitions()}
    teams = team_rows('球队对照表.csv')
    belongs = {name:r['本赛季所属联赛'] for r in teams
               if r['本季范围']=='是' and r['本赛季所属联赛'] not in full
               for name in [r['球探名字'], *r['球探别名'].split('；')] if name}
    day = date.fromisoformat(manifest['体彩快照日期'])
    cutoff = day - timedelta(days=1)
    first = date(cutoff.year - (cutoff.month < 7), 7, 1)
    lookup = set(belongs.values())
    if lookup - LOCAL.keys():
        raise ValueError(f'外部联赛尚无本地编号：{lookup - LOCAL.keys()}')
    seen = set()
    for r in titan_records(ROOT/'快照/球探日历'/day.isoformat(), lookup, {}):
        dt = date.fromisoformat(r['date'])
        if not first <= dt <= cutoff or r['league'] not in (belongs.get(r['home']), belongs.get(r['away'])):
            continue
        if r['id'] in seen:
            raise ValueError(f"球探比赛重复：{r['ref']}")
        seen.add(r['id'])
        src = manifest['球探页'][r['ref'].split('#')[0]]
        yield dict(r, site=QT, date=dt, kick=f"{dt}T{r['time']}:00+08:00",
                   season=season_for(r['league'],dt), url=src['url'], checked=src['checked'], raw={})


def register_leagues(db, rows):
    first = {}
    for r in rows:
        first.setdefault(r['league'],r)
    for name,r in first.items():
        db.execute('''INSERT INTO 赛事(leagueId,中文名,全称,档,球探赛事名,代码依据,体彩来源,获取时间)
                      VALUES (?,?,?,'国内补录',?,?,?,?)''',
                   (LOCAL[name],name,name,name,'D-014；负数为本库编号','无体彩来源；球探 '+r['url'],r['checked']))


def append_opponents(rows):
    """一次登记首见对手；复跑保留既有 N 编号。读取后核对再追加。"""
    local = team_rows('非体彩球队.csv')
    known = {name for r in team_rows('球队对照表.csv')+local
             for name in [r['球探名字'],*r['球探别名'].split('；')] if name}
    next_id = max(int(r['本地编号'][1:]) for r in local) + 1
    new = []
    for r in sorted(rows,key=lambda x:(x['date'],x['time'],x['id'])):
        for name in (r['home'],r['away']):
            if name in known:
                continue
            known.add(name)
            new.append({'本地编号':f'N{next_id:04}', '球探名字':name, '赛事':r['league'],
                        '第一次出现的日期':str(r['date']), '首见渠道':QT, '首见链接':r['url']+'#'+r['id'],
                        '获取时间':r['checked'], '核对依据':'D-014；球探国内联赛单源'})
            next_id += 1
    if new:
        with (ROOT/'数据/非体彩球队.csv').open('a',newline='') as f:
            csv.DictWriter(f,fieldnames=list(local[0]),lineterminator='\n').writerows(new)
    return len(new)


if __name__=='__main__':
    folder = max((ROOT/'快照/历史导入来源').glob('20*'))
    rows = list(domestic_rows(json.loads((folder/'来源.json').read_text())))
    print(f'{len(rows)} 场，新增 {append_opponents(rows)} 支本地编号对手')
