"""用本机原页、逐人摘录和 2A 已赛库，生成 3A 日期批次。"""
import argparse
from collections import Counter
from datetime import date
import json
import sqlite3
from 存量取数 import ROOT, scope, snapshot, now
from 存量入库 import read_batch
from 球队页核验 import apply_reviews
from 存量赛程 import fixtures,csv_rows,season
from 存量积分榜 import standings
from 存量名单 import team_records
from 存量伤停 import injuries


def prepare(day):
    folder=ROOT/'快照/存量'/str(day)
    target=ROOT/'数据/存量'/str(day)
    teams=scope()
    db=sqlite3.connect((ROOT/'知识库.db').as_uri()+'?mode=ro',uri=True)
    try:
        games=fixtures(db,day,folder)
        table=standings(db,day)
    finally:
        db.close()
    profiles,coaches,players=team_records(teams,folder)
    checks,injured=injuries(teams,games,folder,target/'赛前稿摘录.txt')
    counts=Counter(r['赛事'] for r in games if r['状态']=='已赛')
    batch={'赛季赛程':games,'赛季积分榜':table,'球队资料':profiles,'教练':coaches,'球员':players,
           '伤停核查':checks,'伤停':injured,'球员本季数据':[dict(球队ID=r['体彩teamId'],状态='等 API-Football') for r in teams],
           '首发':[],'首发覆盖':[dict(赛事=l['中文名'],赛季=season(l['中文名'],day.year),有效已赛=counts[l['中文名']],
                                已有首发场数=0,覆盖率=0 if counts[l['中文名']] else None,状态='等 API-Football')
                                for l in csv_rows('赛事.csv')]}
    apply_reviews(batch, str(day))
    out=target/'整理表.json'
    blob=(json.dumps(batch,ensure_ascii=False,indent=1)+'\n').encode()
    if not out.exists():snapshot(out,blob)
    else:
        previous=read_batch(out)
        if any(previous[k]!=v for k,v in batch.items() if k!='赛季积分榜'):
            raise ValueError('已发布批次的其他表有变化，须另建更正批次')
        if previous['赛季积分榜']!=table:
            correction=target/now().strftime('积分榜更正-%Y%m%d-%H%M%S-%f.json')
            snapshot(correction,(json.dumps(table,ensure_ascii=False,indent=1)+'\n').encode())
            print(correction.name)
    print({k:len(v) for k,v in batch.items()})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('day',type=date.fromisoformat)
    prepare(parser.parse_args().day)
