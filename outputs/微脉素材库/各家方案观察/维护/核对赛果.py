"""核对中国体育彩票官方开奖。直接运行会检查所有已开赛且仍未开奖的场次。"""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
import argparse, json, os, re, sys

ROOT=Path(__file__).resolve().parents[1]
TZ=ZoneInfo('Asia/Shanghai')
WD={'H':'胜','D':'平','A':'负'}
def atomic(p,b):
    p.parent.mkdir(parents=True,exist_ok=True)
    q=p.with_name('.'+p.name+'.tmp')
    q.write_bytes(b)
    os.replace(q,p)
def dump(p,o):
    atomic(p,(json.dumps(o,ensure_ascii=False,indent=2)+'\n').encode())
def normalize(doc,mid):
    if doc.get('success') is not True or not isinstance(doc.get('value'),dict):raise ValueError('官方未返回有效记录')
    v=doc['value']
    if str(v.get('oddsHistory',{}).get('matchId'))!=str(mid):raise ValueError('场次编号不一致')
    if str(v.get('isCancel','0'))=='1' or (v.get('sectionsNo999')=='无效场次' and not v.get('matchResultList')):return {'state':'无效','markets':{},'ft':None}
    rows=v.get('matchResultList') or []
    if not rows:return None
    markets={}
    for row in rows:
        if str(row.get('matchId'))!=str(mid):raise ValueError('赛果场次不一致')
        if str(row.get('refundStatus','0')) not in ('0',''):raise ValueError('有退款标记，需人工核对整场是否无效')
        k=row.get('code'); c=str(row.get('combination') or '')
        if k in ('HAD','HHAD') and c in WD: markets[k]=WD[c]
        elif k=='HAFU' and all(s in WD for s in c.split(':')) and len(c.split(':'))==2:markets[k]=''.join(WD[s] for s in c.split(':'))
        elif k=='TTG' and c in ('0','1','2','3','4','5','6','7','7+'):markets[k]='7+' if c in ('7','7+') else c
        elif k=='CRS' and c:markets[k]=c if re.fullmatch(r'\d+:\d+',c) else (row.get('combinationDesc') or c).replace('其它','其他')
    # 只有对应玩法的官方结果可以结算该腿。缺项留待复核。
    if not markets:return None
    ft=markets.get('CRS')
    if not ft or not re.fullmatch(r'\d+:\d+',ft):
        s=v.get('sectionsNo999')
        ft=s if isinstance(s,str) and re.fullmatch(r'\d+:\d+',s) else None
    return {'state':'已开奖','markets':markets,'ft':ft}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('dates',nargs='*',help='可选，竞彩销售日 YYYY-MM-DD')
    ap.add_argument('--快照目录',type=Path,help='导入本机已取得的 fixed-比赛ID.json 官方回执')
    ap.add_argument('--复查已开奖',action='store_true',help='复查已结结果。发生变化时在变更记录中保留前值')
    args=ap.parse_args()
    inputs=sorted((ROOT/'收单记录').glob('????-??-??.json'))
    if args.dates:inputs=[p for p in inputs if p.stem in args.dates]
    if args.dates and {p.stem for p in inputs}!=set(args.dates):raise SystemExit('指定销售日缺少收单记录')
    now=datetime.now(TZ); errors=[]; settled=0; pending=0
    for p in inputs:
        day=json.loads(p.read_text())
        dest=ROOT/'赛果记录'/p.name
        results=json.loads(dest.read_text()) if dest.exists() else {'date':p.stem,'results':{},'revisions':[]}
        dirty=not dest.exists()
        for m in day['matches']:
            mid=m['mid']; key=str(mid); old=results['results'].get(key)
            if old and old['state'] in ('已开奖','无效') and not args.复查已开奖:
                needed={k for plan in day['plans'] for leg in plan['legs'] if leg['number']==m['number'] for k,val in leg['main']+leg.get('cover',[])}
                if old['state']=='无效' or needed.issubset(old.get('markets',{})):continue
            if m.get('kickoff') and datetime.fromisoformat(m['kickoff']).replace(tzinfo=TZ)>now:continue
            try:
                if args.快照目录:
                    origin=args.快照目录/f'fixed-{mid}.json';raw=origin.read_bytes()
                    stamped=datetime.fromtimestamp(origin.stat().st_mtime,TZ)
                else:
                    u=f'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry?matchId={int(mid)}&clientCode=3001'
                    with urlopen(Request(u,headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.sporttery.cn/'}),timeout=12) as resp:raw=resp.read()
                    stamped=datetime.now(TZ)
                packet=json.loads(raw)
                normalized=normalize(packet,mid)
                info=packet["value"]["oddsHistory"]
                for side in ("home","away"):
                    if m.get(side) and m[side] not in (info.get(side+"TeamAllName"),info.get(side+"TeamAbbName")):
                        raise ValueError("主客队与官方开奖不符")

                if normalized is None: pending+=1; continue
                if old and all(normalized[k]==old[k] for k in normalized) and (ROOT/old['evidence']).is_file():continue
                if old:results['revisions'].append({'match':key,'previous':old,'updated':stamped.isoformat(timespec='seconds')})
                f=Path('赛果记录')/'官方回执'/p.stem/f'{mid}-{stamped:%Y%m%d-%H%M%S}.json'
                atomic(ROOT/f,raw)
                results['results'][key]=dict(normalized,checked=stamped.strftime('%Y-%m-%d %H:%M'),evidence=str(f))
                dirty=True;settled+=1
            except Exception as err:errors.append(f'{p.stem} {m["number"]} ({mid}) {err}')
        if dirty:dump(dest,results)
    print(f'新增或修正官方结果 {settled} 场，尚待公布 {pending} 场，查询失败 {len(errors)} 场。')
    for err in errors:print(err,file=sys.stderr)
    return bool(errors)
if __name__=='__main__':sys.exit(main())
