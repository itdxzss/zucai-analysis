"""仅在决定开始一个新观察批次时执行。保存当时的入选依据，日常刷新不调用。"""
import json, hashlib, sys
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from openpyxl import load_workbook

here=Path(__file__).resolve().parent
root=here.parent
tz=ZoneInfo('Asia/Shanghai')
now=datetime.now(tz)
dest=root/'观察名单'/(now.strftime('%Y-%m-%d')+'.json')
if dest.exists(): raise SystemExit(f'当天已有锁定名单，原件保持不变：{dest.name}')
rule=json.loads((here/'重点观察条件.json').read_text())
book=root/'各家历史方案参考.xlsx'
w=load_workbook(book,read_only=True,data_only=True)
s=w['历史汇总']
rows=[r for r in s.iter_rows(min_row=10,values_only=True) if r[0] in w.sheetnames]
ends=[r[3] for r in w['历史索引'].iter_rows(min_row=9,values_only=True) if r[0] in w.sheetnames and isinstance(r[3],datetime)]
as_of=max(ends).date().isoformat()
items=[]
for r in rows:
    n=r[9]+r[10];lo=r[3];odds=r[2];rate=r[1];eligible=r[7]
    if lo is None or lo<=0 or odds is None or rate is None or n<rule['minDecided'] or not r[8] or eligible/r[8]<rule['minCoverage']:continue
    high=rate>=rule['minHit'];price=odds>=rule['minOdds']
    if not (high or price):continue
    tier='重点观察' if high and price else '高赔率对照' if price else '高命中对照'
    items.append(dict(group=r[0],tier=tier,hit_rank=1+sum(v[1] is not None and v[1]>rate for v in rows),
        net_rank=1+sum(v[3] is not None and v[3]>lo for v in rows),rate=rate,odds_lo=odds,odds_hi=r[15],
        net_lo=lo,net_hi=r[4],roi_lo=r[17],wins=r[9],losses=r[10],judged=r[8],priced=eligible,pending=r[12]))
tiers=['重点观察','高赔率对照','高命中对照']
items.sort(key=lambda x:(tiers.index(x['tier']),x['net_rank'],x['group']))
out=dict(locked=now.strftime('%Y-%m-%d %H:%M:%S'),history_through=as_of,unit=s['B4'].value,
         rule=rule,source_sha256=hashlib.sha256(book.read_bytes()).hexdigest(),members=items)
w.close()
if not items: raise SystemExit('当期没有符合条件的来源。')
dest.parent.mkdir(exist_ok=True)
with dest.open('x',encoding='utf8') as f:json.dump(out,f,ensure_ascii=False,indent=2);f.write('\n')
print(out['locked'],[(t,sum(x['tier']==t for x in items)) for t in tiers])
