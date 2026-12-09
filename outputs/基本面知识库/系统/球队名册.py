"""从完整的体彩月快照生成阶段 1 球队名册。"""
import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leagues():
    result = {}
    for line in (ROOT/'实施/任务书.md').read_text().splitlines():
        if line.startswith(('| 一 |', '| 二 |')):
            tier, name, number, *_ = [s.strip() for s in line.strip('|').split('|')]
            result[int(number)] = (tier, name)
    if len(result) != 23:
        raise ValueError('附录 A 的赛事数异常')
    return result


def matches(day, index=None):
    start = date(2025, 12, 1)
    end = date.fromisoformat(day) - timedelta(days=1)
    if index is None:
        index = leagues()
    seen = set()
    while start <= end:
        file = ROOT/'快照/体彩赛果'/day/(start.strftime('%Y-%m') + '.json')
        doc = json.loads(file.read_bytes())
        for row in doc['matchResult']:
            ident = row['matchId']
            if ident in seen:
                raise ValueError(f'跨月重复场次 {ident}')
            seen.add(ident)
            if row['leagueId'] in index:
                source = doc['pages'][row['sourcePage']-1]
                yield dict(row, url=source['url'], checked=source['checked'])
        start = (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def roster(day):
    entries = defaultdict(list)
    for r in sorted(matches(day), key=lambda r: (r['matchDate'], r['matchId'])):
        for side in ('home','away'):
            entries[r[side+'TeamId']].append((r, side))
    return entries


def valid_score(row):
    return re.fullmatch(r'\d+\s*:\s*\d+', row['sectionsNo999']) is not None


def write_roster(day):
    entries = roster(day)
    out = ROOT/'数据/球队.csv'
    with out.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['teamId','中文全名','简称','出现过的赛事','场次数','渠道','原始链接（末次）','获取时间（北京时间）'])
        for ident, games in sorted(entries.items()):
            match, side = games[-1]
            names = dict.fromkeys(r['leagueNameAbbr'] for r,_ in games)
            writer.writerow([ident,match['all'+side.title()+'Team'],match[side+'Team'],'、'.join(names),
                             sum(valid_score(r) for r,_ in games),'体彩官网',match['url'],match['checked']])
    print(f'{len(entries)} 支队；{sum(valid_score(r) for g in entries.values() for r,_ in g)//2} 场有效赛果。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('day', help='快照拉取日期 YYYY-MM-DD')
    write_roster(parser.parse_args().day)
