#!/usr/bin/env python3
"""阶段 5 手动入口。只更新业务数据，不装定时、不运行 Git。"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path
from subprocess import TimeoutExpired
from time import monotonic

if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from 每日.通用 import ARCHIVE, Blocker, Client, batch_name, local_day, now, read, read_quota, save
from 每日.采集 import midday, morning, result_rows
from 每日.入库 import process
from 每日.近况 import read_helper, refresh
from 每日.赛后 import postmatch
from 每日.日报 import report
from 每日.自查 import check

DAY = timedelta(days=1)


def quota():
    ident=os.environ.get('CODEX_THREAD_ID')
    if not ident:
        return None
    files=list((Path.home()/'.codex/sessions').rglob('*-'+ident+'.jsonl'))
    if len(files)==1:
        return read_quota(files[0])
    return None


def stand_alone_batch(day,result_day):
    """9.4 单跑时不为凑齐早更新而重复拉 23 个榜。开球优先用昨日午档。"""
    from 每日.入库 import LEAGUES
    from 同场核名 import score_pair
    path=local_day(result_day)/'今日名单.json'
    if not path.is_file():
        return dict(体彩完场=[]),0
    ids={r['比赛']:r for r in read(path)['场次']}
    client=Client(ARCHIVE/str(day)/('赛后取体彩-'+batch_name()))
    finished = [dict(ids[str(row['matchId'])],赛事=LEAGUES.get(int(row['leagueId']),row['leagueNameAbbr']),
                     体彩=row['sectionsNo999']) for row in result_rows(client,result_day)
                if str(row['matchId']) in ids and score_pair(row['sectionsNo999'])]
    return dict(体彩完场=finished),sum(client.counts.values())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('步骤',choices=('早','午','近况','赛后','全部','报告','核读','额度','自查','接口'))
    parser.add_argument('网址',nargs='*')
    parser.add_argument('--日期',type=date.fromisoformat,default=now().date(),help='报告日期，北京时间')
    parser.add_argument('--赛果日',type=date.fromisoformat,help='默认报告日的前一天')
    parser.add_argument('--上限',type=int,default=40,help='当日近况最多球队数，试跑不得超过 40')
    parser.add_argument('--用现有采集',action='store_true',help='使用本机同日快照，避免重复请求或改变试跑口径')
    parser.add_argument('--不跑接口',action='store_true',help='早、午不调 API-Football（D-031）')
    parser.add_argument('--试跑',action='store_true',help='赛后核指定日体彩完场，不要求历史午档')
    parser.add_argument('--来源定位',type=Path,help='额外的本机逐场赛前稿核句及实际名单网址')
    parser.add_argument('--工作目录',type=Path,help='9.3 的核读工作目录')
    parser.add_argument('--时限秒',type=int,default=14400,help='整次运行的最长秒数')
    parser.add_argument('--阶段',choices=('开始','结束'),default='结束',help='额度采样记录位置')
    parser.add_argument('--发布证据',action='store_true',help='自查仅发布核读摘要与访问统计')
    parser.add_argument('--访问起点',help='自查可指定本轮起点，北京时间 ISO 格式')
    args=parser.parse_intermixed_args()
    if args.步骤=='接口':
        # 只跑 API-Football 的部分（D-031），给试跑用：每日.py 接口 早｜午 --日期 … [--赛果日 …]
        from 每日 import 接口
        part=args.网址[0] if args.网址 else ''
        if part not in ('早','午'):
            parser.error('接口后面跟 早（9.1 赛果和 9.4 首发）或 午（9.2 编号、伤停、赔率）')
        day=args.日期; result_day=args.赛果日 or day-DAY
        r=接口.morning(day,result_day) if part=='早' else 接口.midday(day)
        print(json.dumps(r,ensure_ascii=False,indent=1))
        return 0 if not r['失败'] else 4
    if args.步骤=='核读':
        if not args.工作目录 or not args.网址:
            parser.error('核读需要 --工作目录 和至少一个网址')
        read_helper(args.工作目录,args.网址)
        return 0
    day=args.日期; result_day=args.赛果日 or day-DAY
    folder=local_day(day)
    begin=monotonic()
    if not 0 < args.上限 <= 40 or args.时限秒<=0:
        parser.error('近况上限必须在 1～40 之间，时限必须为正')
    if args.步骤=='自查':
        audit=check(day,publish=args.发布证据,since=args.访问起点)
        print('日更外链',audit['外链数'],'个，均有 robots 允许、已读记录',flush=True)
        print(json.dumps(audit['访问'],ensure_ascii=False))
        return 0
    if args.步骤=='额度':
        capture=quota()
        if capture:
            save(folder/f'额度{args.阶段}.json',capture)
        print(json.dumps(capture,ensure_ascii=False))
        return 0
    if args.步骤=='全部' and not (folder/'额度开始.json').exists() and (sample:=quota()):
        save(folder/'额度开始.json',sample)
    def left():
        rest=args.时限秒-(monotonic()-begin)
        if rest<=0:
            raise TimeoutExpired('日更',args.时限秒)
        return rest
    step=args.步骤
    if step in ('早','全部'):
        capture=read(folder/'早采集.json') if args.用现有采集 else morning(day,result_day)
        if capture['赛果日期']!=str(result_day):
            raise Blocker('早更新快照的赛果日期不合指定日期')
        r=process(day,capture)
        print('9.1 入库',r['入库'],'双源一致',r['双源一致'],'新增',r['其中新增'],
              '未来赛程',r['未赛场数'],flush=True)
        if not args.不跑接口:
            from 每日 import 接口
            a=接口.morning(day,result_day)
            print('9.1/9.4 API-Football 请求',a.get('请求数',0),'失败',len(a['失败']),flush=True)
    if step in ('午','全部'):
        left()
        r=read(folder/'今日名单.json') if args.用现有采集 else midday(day)
        print('9.2 场次',len(r['场次']),'球队',len(r['球队']),flush=True)
        if not args.不跑接口:
            from 每日 import 接口
            a=接口.midday(day)
            print('9.2 API-Football 请求',a.get('请求数',0),'对上',a['对上'],'失败',len(a['失败']),flush=True)
    if step in ('近况','全部'):
        catalog=folder/'今日名单.json'
        if not catalog.is_file():
            raise Blocker('请先生成同一天的今日名单')
        r=refresh(day,read(catalog),args.上限,timeout=left())
        print('9.3 实核',r['排入'],'事实变更',len(r['改动']),flush=True)
    if step in ('赛后','全部'):
        left()
        path=folder/'入库批次.json'
        if args.试跑 and not path.is_file():
            raise Blocker('指定日的历史试跑要先有 9.1 的双源赛果快照')
        batch,initial=(read(path),0) if path.is_file() else stand_alone_batch(day,result_day)
        if '赛果日期' in batch and batch['赛果日期']!=str(result_day):
            raise Blocker('赛后核对日期和可用日更快照不一致')
        r=postmatch(day,result_day,batch,args.试跑,args.来源定位)
        if initial:
            r['请求数']+=initial
            save(folder/'赛后核对.json',r)
        print('9.4 完场',r['场数'],'对',r['对'],'错',r['错'],'未核',r['未核'],flush=True)
    if step in ('报告','全部'):
        if (sample:=quota()):
            save(folder/'额度结束.json',sample)
        print(report(day))
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Blocker as exc:
        print(f'须按任务书 1.3 记录并停止：{exc}',file=sys.stderr)
        raise SystemExit(2)
    except TimeoutExpired as exc:
        print(f'本轮时间用完，可核的中间快照仍在本机：{exc}',file=sys.stderr)
        raise SystemExit(3)
