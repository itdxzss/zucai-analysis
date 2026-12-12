"""只读回查历史原图转录、逐期计算和三个层级的 Excel 汇总。"""
import hashlib
import json
import math
import re
import sys
import zipfile
from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import range_boundaries

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
file = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "各家历史方案参考.xlsx"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "系统"))
from 口径 import verdict_of
overrides = {x["id"]: x for x in json.loads((root/"维护"/"末栏补判.json").read_text())["rows"]}
cents = lambda x: x.quantize(D(".01"), rounding=ROUND_HALF_UP)

def test(actual, wanted, name):
    if wanted is None:
        ok = actual is None or actual == ""
    elif isinstance(wanted, (int, float, D)):
        ok = isinstance(actual, (int, float)) and math.isclose(actual, float(wanted), rel_tol=1e-12, abs_tol=1e-6)
    else:
        ok = actual == wanted
    if not ok:
        raise AssertionError(f"{name} 显示 {actual!r}，应为 {wanted!r}")

def odds(r):
    stake, amount = r["stake_printed"], r["amount_printed"]
    if r["kind"] != "方案" or not stake or amount is None:
        return None
    val = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?:[–—～-]([0-9]+(?:\.[0-9]+)?))?", str(amount))
    if not val:
        return None
    lo, hi = D(val[1])/D(str(stake)), D(val[2] or val[1])/D(str(stake))
    return (lo, hi) if 1 <= lo <= hi else None

def judge(r):
    ov = overrides.get(r["id"], {})
    return verdict_of({**r, "source": r["group"], "override_verdict": ov.get("verdict"), "override_n": ov.get("n")})

rows = []
seen = {}
periods_by_source = defaultdict(dict)
for path in sorted((root/"历史资料").glob("*_往期转录.json")):
    d = json.loads(path.read_text())
    pics = {s["id"]: s for s in d["sources"]}
    for s in pics.values():
        pic = root / s["path"]
        assert hashlib.sha256(pic.read_bytes()).hexdigest() == s["sha256"]
        for p in s.get("period_summaries", []):
            periods_by_source[s["group"]][(s["series"], p["period"])] = p
        if s.get("duplicate_file"):
            assert pic.read_bytes() == (root/s["duplicate_file"]).read_bytes()
    for r in d["rows"]:
        key = (r["group"], r["series"], r["date"], r["day_index"], r["plan"] or "", r["kind"])
        if key in seen: continue
        seen[key] = d["batch"]
        r["path"] = pics[r["source_id"]]["path"]
        r["_key"] = (r["group"], r["series"], r["date"], r["day_index"], r["image_row"], r["plan"],r["path"])
        r["_odds"] = odds(r)
        r["_result"], r["_n"] = judge(r)
        rows.append(r)
by_source, by_series, by_id = defaultdict(list), defaultdict(list), {}
for r in rows:
    by_source[r["group"]].append(r)
    by_series[(r["group"],r["series"])].append(r)
    assert r["_key"] not in by_id
    by_id[r["_key"]] = r
with zipfile.ZipFile(file) as z: assert z.testzip() is None
wd, wf = load_workbook(file, data_only=True), load_workbook(file, data_only=False)
panels=any(r.get("sweep_grade") for r in rows)
hoops=[r for f in sorted((root/'篮球记录').glob('????-??-??.json'))
       for r in json.loads(f.read_text())['rows'] if r['kind']=='历史自报']
assert wd.sheetnames == ["历史汇总","命中率榜","模拟盈亏榜","历史索引",*by_source,"原图与说明"]+(["扫盘分项"] if panels else [])+(["篮球历史"] if hoops else [])
for sh in wf:
    assert len(sh.tables) == 1
    tb = next(iter(sh.tables.values()))
    assert tb.autoFilter is not None and tb.autoFilter.ref == tb.ref
for sh in wd:
    for row in sh:
        for c in row:
            assert c.data_type != "e",(sh.title,c.coordinate,c.value)
summary = wd["历史汇总"]
unit = D(str(summary["B4"].value))
assert unit > 0
if hoops:
    sh=wd['篮球历史']; stored={r[-1]:r for r in sh.iter_rows(min_row=8,max_col=14,values_only=True)}
    assert set(stored)=={p['id'] for p in hoops}
    for p in hoops:
        row=stored[p['id']]
        assert (row[0].date().isoformat(),row[1:8])==(p['date'],(p['series'],p['raw'],p['stake'],p['amount'],p['result_printed'],p['self_reported'],p['periods']))
        priced_win = p['self_reported']=='命中' and (p['stake'] or 0)>0 and (p['amount'] or 0)>0
        if p['periods']>0 and (p['self_reported']=='未中' or priced_win):
            cost=unit*p['periods']
            ret=cents(unit*D(str(p['amount']))/D(str(p['stake']))) if priced_win else D(0)
            values=(cost,ret,ret-cost)
        else:
            values=(None,None,None)
        for j,v in enumerate(values,8):test(row[j],v,p['id'])
    n=sum(p['periods'] for p in hoops);w=sum(p['self_reported']=='命中' for p in hoops)
    priced_net = [r[10] for r in stored.values() if isinstance(r[10], (int, float))]
    for addr,v in [('B4',len(hoops)),('D4',n),('F4',w),('H4',w/n if n else None),('J4',sum(priced_net) if priced_net else None)]:test(sh[addr].value,v,'篮球历史 '+addr)
for group,recs in by_series.items():
    priced = any(r["_odds"] for r in recs)
    for r in recs:
        s, n, q = r["_result"], r["_n"], r["_odds"]
        take = n if priced and (s in ("未中","保本") or (s == "命中" and q)) else 0
        r["_take"] = take
        r["_cost"] = cents(unit*take) if take else None
        r["_returns"] = None if not take else (D(0), D(0)) if s == "未中" else (r["_cost"], r["_cost"]) if s == "保本" else tuple(cents(unit*v) for v in q)

def expected(recs):
    wins = sum(r["_result"] == "命中" for r in recs)
    miss = sum(r["_n"] for r in recs if r["_result"]=="未中")
    missrows = sum(r["_result"]=="未中" for r in recs)
    even = sum(r["_result"]=="保本" for r in recs)
    pending = sum(r["_result"]=="待判" for r in recs)
    sim = [r for r in recs if r["_take"]]
    q = [r["_odds"] for r in recs if r["_odds"]]
    quotes = [sum(v[k] for v in q)/len(q) if q else None for k in (0,1)]
    count = sum(r["_take"] for r in sim)
    cost = sum(r["_cost"] for r in sim) if sim else None
    ret = [sum(r["_returns"][k] for r in sim) if sim else None for k in (0,1)]
    net = [v-cost if sim else None for v in ret]
    return [wins/(wins+miss) if wins+miss else None, quotes[0], *net,cost,ret[0],count,wins+miss+even,wins,miss,even,pending,
            wins+miss+even-count,len(q),quotes[1],ret[1],net[0]/cost if sim else None,wins/(wins+missrows) if wins+missrows else None,
            cents(ret[0]-unit*len(sim)) if sim else None,sum(r["kind"]=="方案" for r in recs),missrows,len(sim)]

def metrics(sh, nr, recs):
    for j,v in enumerate(expected(recs),2):
        c = sh.cell(nr,j)
        test(c.value,v,sh.title+"!"+c.coordinate)

visited, details = set(), 0
for g,recs in by_source.items():
    sh,fs=wd[g],wf[g]
    tb = next(iter(fs.tables.values()))
    _, head, width, end = range_boundaries(tb.ref)
    if g in periods_by_source:
        for i, ((series, period), p) in enumerate(periods_by_source[g].items(), end+4):
            expected_row = [period, series, p["issued"], p["hits"], p["misses"],
                            p["monthly_longest_hit"], p["monthly_longest_miss"], p["result_printed"]]
            assert [sh.cell(i,j).value for j in range(1,9)] == expected_row, (g, period)
    has_sy=any(r.get('cumulative_printed') is not None for r in recs)
    assert width==(28 if has_sy else 27) and fs.sheet_view.pane is not None
    if has_sy: assert sh.cell(head,28).value=='图示累计 SY（元）'
    metrics(sh,5,recs)
    series_names=list(dict.fromkeys(r["series"] for r in recs))
    if len(series_names)>1:
        for i, name in enumerate(series_names,6):
            assert sh.cell(i,1).value == name
            metrics(sh,i,by_series[(g,name)])
    for nr in range(head+1,end+1):
        a=[sh.cell(nr,j).value for j in range(1,28)]
        image, imrow = re.fullmatch(r"图([0-9]+) · 第([0-9]+)行",a[11]).groups()
        pathstr=re.fullmatch(r'=HYPERLINK\("((?:[^"]|"")*)","查看原图"\)',fs.cell(nr,13).value).group(1).replace('""','"')
        id=(g,a[1],a[0].date().isoformat(),a[2],int(imrow),a[3],pathstr)
        r=by_id[id]
        if has_sy: test(sh.cell(nr,28).value,r.get('cumulative_printed'),r['id']+' 图示累计')
        assert id not in visited
        visited.add(id); details+=1
        assert r["source_id"]==image
        for v,k in zip(a[3:11],("plan","stake_printed","amount_printed","score_printed","result_printed","kind","quality","method")):
            test(v,r[k],r["id"]+" "+k)
        assert a[12]=="查看原图" and r["path"] in fs.cell(nr,13).value
        test(a[13],r["note"],r["id"]+" 备注")
        res,n,take,q,cost,ret=r["_result"],r["_n"],r["_take"],r["_odds"],r["_cost"],r["_returns"]
        for j,v in {14:res,15:n if res=="未中" else 0,16:n,19:q[0] if q else None,20:q[1] if q else None,21:take,22:cost,
                    23:ret[0] if ret else None,24:ret[1] if ret else None,25:ret[0]-cost if ret else None,26:ret[1]-cost if ret else None}.items():
            test(a[j],v,r["id"]+" "+sh.cell(nr,j+1).coordinate)
assert len(visited)==len(rows)
_, h, _, e=range_boundaries(next(iter(wf["历史汇总"].tables.values())).ref)
for nr in range(h+1,e+1):
    name=summary.cell(nr,1).value
    metrics(summary,nr,by_source[name]); assert "#'"+name+"'!A1" in wf["历史汇总"].cell(nr,1).value
metrics(summary,e+1,rows)
for j,v in enumerate(expected(rows)[:8],2):
    test(summary.cell(7,j).value,v,"首页合计 "+str(j))
idx=wd["历史索引"]; fi=wf["历史索引"]
for nr in range(9,9+len(by_series)):
    g,s=idx.cell(nr,1).value,idx.cell(nr,2).value
    recs=by_series[(g,s)]; v=expected(recs)
    assert idx.cell(nr,3).value.date().isoformat()==min(r["date"] for r in recs)
    assert idx.cell(nr,4).value.date().isoformat()==max(r["date"] for r in recs)
    for c, exp in {5:v[19],6:sum(r["quality"]=="部分遮挡" for r in recs),7:sum(r["kind"]!="方案" for r in recs),11:v[0],12:v[1],13:v[2],14:v[3],15:v[6],16:v[7]}.items():
        test(idx.cell(nr,c).value,exp,s+" 索引 "+str(c))
    assert "MATCH" in fi.cell(nr,9).value and fi.cell(nr,10).value.startswith("=HYPERLINK(")
all_stats={g:expected(rr) for g,rr in by_source.items()}
rules=json.loads((root/'维护'/'重点观察条件.json').read_text())
def hist_class(t):
    if t[0] is None:return '无胜负记录'
    if t[2] is None or t[1] is None:return '无可算盈亏'
    if t[8]+t[9]<rules['minDecided']:return '样本较少'
    if t[6]/max(t[7],1)<rules['minCoverage']:return '计资覆盖不足'
    if t[2]<=0:return '未盈利'
    good=t[0]>=rules['minHit'];price=t[1]>=D(str(rules['minOdds']))
    return '重点观察' if good and price else '高赔率对照' if price else '高命中对照' if good else '其他盈利'
for tab,k in [('命中率榜',0),('模拟盈亏榜',2)]:
    sh=wd[tab];form=wf[tab]
    order=sorted(all_stats,key=lambda g:(all_stats[g][k] is None,-(all_stats[g][k] or 0)))
    n_numeric=sum(x[k] is not None for x in all_stats.values())
    test(sh['A5'].value,n_numeric,tab+'参评数')
    for i,g in enumerate(order,9):
        a=all_stats[g];v=a[k];rank=1+sum(t[k] is not None and t[k]>v for t in all_stats.values()) if v is not None else None
        cov=a[6]/a[7] if a[7] else None;f=hist_class(a)
        metrics_row=([a[0],a[8],a[8]+a[9],a[1],a[2],a[16],f,a[6],a[7],cov,a[11],a[14],a[3],a[4]] if k==0 else
            [a[2],a[16],a[1],a[0],a[6],a[7],cov,f,a[4],a[3],a[14],a[8],a[8]+a[9],a[11]])
        for j,value in enumerate([rank,g,*metrics_row],1):
            test(sh.cell(i,j).value,value,tab+sh.cell(i,j).coordinate+' '+g)
        formula=lambda c:getattr(c.value,'text',c.value)
        assert formula(form.cell(i,2)).startswith('=HYPERLINK(') and 'MATCH(' in formula(form.cell(i,17))
    assert form.sheet_view.pane is not None
print('逐家核对了两份完整榜单的名次、报价、净盈亏、覆盖率和观察分类。')
print(f"回读通过。{len(by_source)}家、{len(by_series)}个系列、{details}条原文及逐笔结算一致。")
print("合计", [round(float(v),6) if isinstance(v,(D,float)) else v for v in expected(rows)])
