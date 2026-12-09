"""从日期整理表、原始名单和重建后的 SQLite 独立核对 3A。"""
import argparse
from collections import Counter
from datetime import date
import json
import re
import sqlite3

from 存量入库 import TABLES, read_batch
from 存量取数 import ROOT, scope


def check(day):
    day = str(day)
    batch = read_batch(ROOT/'数据/存量'/day/'整理表.json')
    db = sqlite3.connect((ROOT/'知识库.db').as_uri()+'?mode=ro', uri=True)
    try:
        for table, columns in TABLES.items():
            rows = db.execute(f'SELECT {",".join(columns.split())} FROM "{table}" WHERE 日期=? ORDER BY rowid', (day,))
            count = 0
            for count, (actual, record) in enumerate(zip(rows, batch[table], strict=True), 1):
                for value, key in zip(actual, columns.split()):
                    original = record[key]
                    if isinstance(original, (list, dict)):
                        value = json.loads(value)
                    if original != value:
                        raise ValueError(f'{table} 第 {count} 行 {key} 与整理表不符')
            print(table, count)
        if db.execute('PRAGMA integrity_check').fetchone() != ('ok',) or db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('SQLite 完整性或外键检查未通过')
    finally:
        db.close()

    teams = {t['体彩teamId'] for t in scope()}
    for table in ('球队资料','教练','伤停核查','球员本季数据'):
        if {r['球队ID'] for r in batch[table]} != teams:
            raise ValueError(f'{table} 与本季范围不一致')
    for table in ('赛季积分榜','球员','伤停'):
        if any(r['球队ID'] not in teams for r in batch[table]):
            raise ValueError(f'{table} 含范围外球队')
    for row in batch['赛季赛程']:
        if not teams.intersection((row['主队ID'],row['客队ID'])) or not row['来源']:
            raise ValueError(f'赛程范围或出处有误 {row["比赛标识"]}')
    by_id = {r['比赛标识']: r for r in batch['赛季赛程']}
    if len(by_id) != len(batch['赛季赛程']):
        raise ValueError('赛程出现重复场次')
    if any(not r['比赛依据'] or not r['渠道来源'] or (r['差异'] and not r['原因']) for r in batch['赛季积分榜']):
        raise ValueError('积分榜缺比赛、渠道或差异说明')

    current = Counter(r['球队ID'] for r in batch['球员'] if r['名单组']=='Current Squad')
    checked = 0
    excluded = []
    mismatches = []
    missing = []
    for team in batch['球队资料']:
        tid = team['球队ID']
        if current[tid] != (team['一线队人数'] or 0):
            raise ValueError(f'{tid} 的档案人数与球员行不符')
        page = ROOT/'快照/存量'/day/'Sportsmole/名单'/(tid+'.html')
        if not page.exists():
            missing.append(team['简称'])
        elif team['名单状态'].startswith('缺：'):
            excluded.append(team['简称'])
        else:
            total = re.search(r'Squad size</div>\s*<div[^>]*>(\d+)</div>', page.read_text())
            if total:
                checked += 1
                if int(total[1]) != current[tid]:
                    mismatches.append((tid, team['简称'], current[tid], int(total[1])))
            else:
                missing.append(team['简称'])
    print('名单身份作废或待核，已隔离：', '、'.join(excluded))
    print('缺原页或 Squad size：', '、'.join(missing))
    print('一线队行数与 Squad size 不符：', mismatches)
    if mismatches:
        raise ValueError('名单人数差异见上方逐队清单')

    for row in batch['伤停']:
        sources = {r['来源']['channel'] for r in row['各家记录']}
        if row['比赛标识'] not in by_id or not sources:
            raise ValueError('伤停缺比赛或来源')
        if row['核对状态']=='确认' and len(sources)<2:
            raise ValueError('确认伤停不足两个来源')
    actual = Counter(r['球队ID'] for r in batch['伤停'])
    if any(r['伤停条目']!=actual[r['球队ID']] for r in batch['伤停核查']):
        raise ValueError('球队伤停条数与逐场明细不符')
    print(f'{len(teams)} 支，{checked} 页原站人数核对；整理表逐值、SQLite 完整性和外键检查通过')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('day', type=date.fromisoformat)
    check(parser.parse_args().day)
