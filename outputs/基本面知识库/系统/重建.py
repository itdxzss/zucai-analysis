"""从两份球队表和本机的原始快照重建 SQLite，再生成阶段 2 报告。

初次读取用户下载：python3 系统/重建.py --准备来源 2026-12-09
复算：python3 系统/重建.py [--快照 YYYYMMDD-HHMMSS-ffffff]
"""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from 历史来源 import FD, QT, TC, all_rows, freeze
from 核名自查 import check
from 球队名册 import ROOT
from 欧战队国内赛果 import LOCAL, domestic_rows, register_leagues
from 历史报告 import reports
from 存量入库 import load_snapshot
from 存量积分榜 import report as standings_report

SYSTEM = Path(__file__).resolve().parent
STATS = 'HS AS HST AST HxG AxG HC AC HY AY HR AR HF AF'.split()


def read_csv(file):
    with (ROOT/'数据'/file).open(newline='') as f:
        return list(csv.DictReader(f))


def load_teams(db):
    roster = read_csv('球队对照表.csv')
    owners = check(roster)
    fields = list(roster[0])
    for field in fields:
        if '"' in field:
            raise ValueError(f'队表表头异常：{field}')
        db.execute(f'ALTER TABLE 球队 ADD COLUMN "{field}" TEXT')
    field_sql = ','.join('"' + f + '"' for f in fields)
    db.executemany(f'INSERT INTO 球队(球队ID,{field_sql}) VALUES ({",".join("?" for _ in range(1+len(fields)))})',
                   ([r['体彩teamId'], *[r[f] or None for f in fields]] for r in roster))
    lookup = {}
    def register(row, tid):
        for site, prefix in ((QT, '球探'), (FD, 'football-data')):
            for field in ('名字','别名'):
                for name in filter(None, row[prefix+field].split('；')):
                    if owners.setdefault(name.casefold(), tid) != tid:
                        raise ValueError(f'队名重叠：{name}')
                    lookup[site,name] = tid
    for row in roster:
        tid = row['体彩teamId']
        lookup[TC,tid] = tid
        register(row, tid)
    for row in read_csv('非体彩球队.csv'):
        tid = row['本地编号']
        db.execute('''INSERT INTO 球队(球队ID,本地编号,首见日期,首见渠道,首见链接,获取时间,出现过的赛事,
                   球探名字,球探别名,"football-data名字","football-data别名",备注) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                   (tid,tid,row['第一次出现的日期'],row['首见渠道'],row['首见链接'],row['获取时间'],row['赛事'],
                    row['球探名字'],row['球探别名'],row['football-data名字'],row['football-data别名'],row['核对依据']))
        register(row, tid)
    return lookup


def load_leagues(db):
    rows = read_csv('赛事.csv')
    fields = ('leagueId','中文名','全称','档','football-data代码','球探赛事名','Sportsmole代码','ESPN代码',
              'Understat代码','API-Football编号','代码依据','体彩来源','获取时间')
    db.executemany('INSERT INTO 赛事 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   ([r[f] or None for f in fields] for r in rows))
    return {r['中文名']:int(r['leagueId']) for r in rows}


def fixtures(rows, lookup):
    groups, by_date = [], defaultdict(list)
    for r in rows:
        site = r['site']
        try:
            home, away = (lookup[site,r[s]] for s in ('home','away'))
        except KeyError as err:
            raise ValueError(f'{r["ref"]} 的队名尚未登记：{err.args[0]}') from err
        key = r['league'],home,away
        day = r['date']
        choices = set()
        for delta in (0,-1,1):
            candidates = by_date.get((*key,day+timedelta(days=delta)), ())
            choices.update(i for i in candidates if site not in groups[i])
            if delta == 0 and choices:
                break
        if len(choices)>1:
            raise ValueError(f'多场日期接近，需核实：{site} {r["ref"]}')
        if choices:
            i = choices.pop()
        else:
            i = len(groups)
            groups.append({})
        by_date[(*key,day)].append(i)
        groups[i][site] = dict(r,home_id=home,away_id=away)
    return groups


def score(value):
    return None if value is None else f'{value[0]}:{value[1]}'


def num(value):
    if value is None or str(value).strip() in ('', 'x'):
        return None
    return float(value)


@lru_cache(maxsize=64)
def markets(header):
    columns = set(header)
    layouts = []
    for col in sorted(columns):
        if col.endswith('H') and col[:-1]+'D' in columns and col[:-1]+'A' in columns:
            p = col[:-1]
            market, keys = '胜平负', [col,p+'D',p+'A',None,None,None]
        elif col.endswith('AHH') and col[:-1]+'A' in columns:
            p = col[:-3]
            market, keys = '亚洲让球', [col,None,col[:-1]+'A','AHCh' if p.endswith('C') else 'AHh',None,None]
        elif col.endswith('>2.5') and col[:-4]+'<2.5' in columns:
            p = col[:-4]
            market, keys = '大小球', [None,None,None,None,col,p+'<2.5']
        else:
            continue
        close = p.endswith('C')
        layouts.append((p[:-1] if close else p,market,'收盘' if close else '开盘',keys))
    return layouts


def prices(r):
    raw = r['raw']
    if r['site']==TC:
        values = [num(raw[k]) for k in ('h','d','a')]
        if any(v is not None for v in values):
            yield ('体彩','胜平负','收盘',*values,None,None,None)
        if num(raw['goalLine']) is not None:
            yield ('体彩','让球胜平负','收盘',None,None,None,num(raw['goalLine']),None,None)
    if r['site']==FD:
        for company,market,when,keys in markets(tuple(raw)):
            values = [num(raw.get(k)) if k else None for k in keys]
            if all(values[i] is None for i in (0,1,2,4,5)):
                continue
            if market=='大小球':
                values[3] = 2.5
            yield (company,market,when,*values)


def load_games(db, groups, leagues):
    for group in groups:
        # 日期/时分首选有时分的本机 CSV、其次球探。比分优先体彩有效结果。
        first = next(iter(group.values()))
        tc = group.get(TC)
        result_rows = [group[k] for k in (TC,FD,QT) if k in group and group[k]['score'] is not None]
        half = next((r['half'] for r in result_rows if r['half'] is not None), None)
        final = result_rows[0]['score'] if result_rows else None
        ident = '|'.join((str(leagues[first['league']]),str(first['date']),first['home_id'],first['away_id']))
        mid = 'M'+hashlib.sha256(ident.encode()).hexdigest()[:20]
        db.execute('INSERT INTO 比赛 VALUES (?,?,?,?,?,?,?,?,?,?)',
                   (mid,leagues[first['league']],first['season'],str(first['date']),first['kick'],
                    first['home_id'],first['away_id'],score(half),score(final),tc['ref'] if tc else None))
        load_game_sources(db,mid,group)


def load_game_sources(db, mid, group):
    for site,r in group.items():
        sid = db.execute('INSERT INTO 来源(渠道,原始链接,获取时间,定位) VALUES (?,?,?,?)',
                         (site,r['url'],r['checked'],r['ref'])).lastrowid
        state = r.get('state') or ('完' if r['score'] is not None else r['raw'].get('sectionsNo999') or '缺全场比分')
        db.execute('INSERT INTO 比赛来源 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   (mid,sid,site,str(r['date']),r['kick'],r['season'],r['raw_league'],
                    r['raw'].get('allHomeTeam',r['home']),r['raw'].get('allAwayTeam',r['away']),
                    score(r['half']),score(r['score']),state))
        values = [num(r['raw'].get(k)) for k in STATS]
        if any(v is not None for v in values):
            db.execute('INSERT INTO 比赛统计 VALUES ('+','.join('?' for _ in range(17))+')',
                       (mid,sid,site,*values))
        db.executemany('INSERT INTO 赔率 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ((mid,sid,site,*p,r['checked']) for p in prices(r)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument('--准备来源',metavar='快照日期')
    src.add_argument('--快照',metavar='批次名')
    parser.add_argument('--仅重建数据库', action='store_true')
    args = parser.parse_args()
    start = time.monotonic()
    base = ROOT/'快照/历史导入来源'
    if args.准备来源:
        folder = freeze(args.准备来源)
    else:
        folder = base/args.快照 if args.快照 else max(base.glob('20*'))
    manifest = json.loads((folder/'来源.json').read_text())
    (ROOT/'本机').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'本机') as tmp:
        target = Path(tmp)/'知识库.db'
        db = sqlite3.connect(target)
        try:
            db.executescript((SYSTEM/'schema.sql').read_text())
            with db:
                leagues = load_leagues(db)
                lookup = load_teams(db)
                rows = all_rows(folder,manifest,leagues)
                groups = fixtures(rows,lookup)
                load_games(db,groups,leagues)
                extra = list(domestic_rows(manifest))
                register_leagues(db, extra)
                load_games(db, fixtures(extra, lookup), LOCAL)
                load_snapshot(db)
                from 每日.入库 import load_daily
                load_daily(db, leagues)
            if db.execute('PRAGMA integrity_check').fetchone()!=('ok',) or list(db.execute('PRAGMA foreign_key_check')):
                raise ValueError('SQLite 完整性检查失败')
            output = {} if args.仅重建数据库 else reports(db)
            if not args.仅重建数据库:
                output.update(standings_report(db))
        finally:
            db.close()
        os.replace(target, ROOT/'知识库.db')
        report_dir = ROOT/'报告'
        report_dir.mkdir(exist_ok=True)
        for name,body in output.items():
            file = Path(tmp)/name
            file.write_text(body)
            os.replace(file,report_dir/name)
    print(f'{folder.name}，{len(groups)} 场及 {len(extra)} 场外部联赛，从零重建及出表 {time.monotonic()-start:.2f} 秒')


if __name__=='__main__':
    main()
