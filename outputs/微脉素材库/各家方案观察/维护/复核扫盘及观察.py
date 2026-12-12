"""只读回查收单、原图、两本表的分项结果与历史页首。"""
import json, hashlib, re, zipfile
from pathlib import Path
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from math import isclose
from openpyxl import load_workbook
from openpyxl.utils import range_boundaries
ROOT=Path(__file__).resolve().parents[1]
get=lambda p:json.loads(p.read_text())
def equal(a,b):
    if b is None:return a in (None,'')
    if isinstance(b,(int,float)):return isinstance(a,(int,float)) and isclose(a,b,abs_tol=.00001)
    return a==b
def check(a,b,msg):
    if not equal(a,b):raise ValueError(f'{msg}。显示 {a!r}，预期 {b!r}')
def load_xlsx(name):
    f=ROOT/name
    with zipfile.ZipFile(f) as z: assert z.testzip() is None
    return load_workbook(f,data_only=True)
ob=load_xlsx('各家方案观察.xlsx');hi=load_xlsx('各家历史方案参考.xlsx')
days={f.stem:get(f) for f in sorted((ROOT/'收单记录').glob('????-??-??.json'))}
results={}
for f in sorted((ROOT/'赛果记录').glob('????-??-??.json')):
    results.update(get(f)['results'])
group_plan=defaultdict(list);matches={};plans={};panel_records={}
def evaluate(options, result):
    if not options:return None
    if not result:return '待开奖'
    if result['state']=='无效':return '无效'
    markets=result['markets']
    if any(markets.get(k)==v for k,v in options):return '命中'
    if any(markets.get(k) in (None,'') for k,_ in options):return '待核对'
    return '未中'
for day,d in days.items():
    images={s['id']:s for s in d['images']};assert len(images)==len(d['images'])
    for i in images.values():
        assert hashlib.sha256((ROOT/i['path']).read_bytes()).hexdigest()==i['sha256']
        if i.get('duplicate_of'):
            first=images[i['duplicate_of']]
            assert first['received']<=i['received'] and (first['group'],first['series'])==(i['group'],i['series'])
            if first['sha256']!=i['sha256']:assert i.get('reviewed_original_sha256')==first['sha256'] and i['comparison']['review']
    for m in d['matches']:
        matches[day,m['number']]=(m,results.get(str(m['mid'])))
    for p in d['plans']:
        assert p['id'] not in plans and all(x in images for x in p['images'])
        kos=[matches[day,l['number']][0].get('kickoff') for l in p['legs']]
        first=min(kos) if all(kos) else None
        eligibility='时间待证' if not p.get('received') or not first else '赛前' if p['received']<first else '迟到'
        verdicts=[]
        for l in p['legs']:
            o=matches[day,l['number']][1]
            v=evaluate(l['main'],o)
            if v=='未中' and l.get('cover'):
                v=evaluate(l['cover'],o);v='仅防守' if v=='命中' else v
            verdicts.append(v)
        verdict=next((v for v in ('无效','待核对','待开奖','未中','仅防守') if v in verdicts),'命中')
        plans[p['id']]=(p,eligibility,verdict,first);group_plan[p['group']].append(p)
        if len(p['legs'])==1:panel_records[p['group'],day,p['legs'][0]['number']]=(p,eligibility)
for sh in ob:
 for row in sh:
  for c in row:
   if c.data_type=='e':raise AssertionError((sh.title,c.coordinate,c.value))
hsummary=hi['历史汇总'];hfamily={str(r[0]):r for r in hsummary.iter_rows(min_row=10,values_only=True) if r[0] in group_plan}
for g,arr in group_plan.items():
    sh=ob[g]
    expected=hfamily.get(g)
    name=g+' 历史摘要'
    if expected is None:
        assert g not in hi.sheetnames
        for cell in ('B3','D3','F3','H3'):
            check(sh[cell].value,None,name+' '+cell)
    else:
        check(sh['B3'].value,expected[1] if expected[1] is not None else '无记录',name)
        check(sh['F3'].value,hsummary['B4'].value,name)
        if expected[2] is None:check(sh['D3'].value,'无报价',name)
        elif abs(expected[2]-expected[15])<.000001:check(sh['D3'].value,expected[2],name)
        if expected[3] is None:check(sh['H3'].value,'无赔率，无法测算',name)
        elif expected[3]==expected[4]:check(sh['H3'].value,expected[3],name)
    ids=set()
    for r in sh.iter_rows(min_row=5,values_only=True):
        if len(r)<15 or r[14] not in plans: continue
        p,e,win,first=plans[r[14]]
        assert p['group']==g and p['id'] not in ids
        ids.add(p['id'])
        if p.get('shown_cumulative') is not None:
            assert sh['P4'].value=='图示累计 SY（元）'
            check(r[15],p['shown_cumulative'],p['id']+' 图示累计')
        for a,b in [(r[2].strftime('%Y-%m-%d %H:%M') if r[2] else None,p['received']),(r[3],p['raw']),(r[4].strftime('%Y-%m-%d %H:%M') if r[4] else None,first),(r[5],e),(r[6],win),(r[7],p.get('shown_stake')),(r[8],p.get('shown_amount')),(r[9],p.get('printed'))]:check(a,b,p['id'])
    assert ids=={p['id'] for p in arr}
total=next(r for r in ob['各家总览'].values if r[0]=='全部来源')
check(total[2],len(plans),'观察总数');check(total[3],sum(v[1]=='赛前' for v in plans.values()),'赛前')
check(total[11],sum(v[1]=='迟到' for v in plans.values()),'迟到')
overview=ob['各家总览']
# 汇总页每家及加权合计回查历史原表。两个金额端点及空值均须保留。
hist_indices=(1,2,15,3,4,7,8,9,10,14)
hist_headers=('历史命中率','平均赔率下限','平均赔率上限','模拟净盈亏下限（元）','模拟净盈亏上限（元）','可计资期','已判期','命中期','未中期','报价行数')
assert tuple(c.value for c in overview[7][13:23])==hist_headers
seen_summary=set()
for line in overview.iter_rows(min_row=8,values_only=True):
    if line[0]=='全部来源':break
    g=line[0]; assert g in group_plan and g not in seen_summary
    seen_summary.add(g)
    expected=hfamily.get(g)
    for j,i in enumerate(hist_indices,13):
        check(line[j],expected[i] if expected is not None else None,g+'总览 '+hist_headers[j-13])
assert seen_summary==set(group_plan)
hist_all=next(r for r in hsummary.values if r[0]=='全部来源合计')
all_hist_names={r[0] for r in hsummary.iter_rows(min_row=10,values_only=True) if r[0] in hi.sheetnames}
if all_hist_names==set(hfamily):
    for j,i in enumerate(hist_indices,13):check(total[j],hist_all[i],'历史合计 '+hist_headers[j-13])
check(overview['A5'].value,len(group_plan),'首页来源数')
for c,i in [('D5',3),('J5' if '完场复核' in ob.sheetnames else 'G5',4),('N5',19),('Q5',18),('S5',20),('U5',21)]:
    check(overview[c].value,total[i],'首页摘要 '+c)
if '完场复核' in ob.sheetnames:
    final_rows=list(ob['完场复核'].iter_rows(min_row=7,max_row=7+len(group_plan),values_only=True))
    check(overview['G5'].value,sum(total[5:8]),'首页完场已核')
    for r,f in zip(overview.iter_rows(min_row=8,max_row=8+len(group_plan),values_only=True),final_rows):
        for out,ix in [(5,2),(6,3),(7,4),(8,7),(4,8)]:check(r[out],f[ix],r[0]+'完场/正式')
        check(sum(r[23:26]),r[4],r[0]+'正式分项')
assert ('累计 '+str(total[1])+' 个系列、'+str(total[2])+' 条方案') in overview['A2'].value
if total[13] is not None:assert (format(total[13],'.2%')) in overview['A3'].value
for net in total[16:18]:
    if isinstance(net,(int,float)):assert format(abs(net),',.2f') in overview['A3'].value
cohort_files=sorted((ROOT/'观察名单').glob('????-??-??.json')) if (ROOT/'观察名单').exists() else []
if cohort_files:
    wsh=ob['重点观察'];cohorts=[get(f) for f in cohort_files]
    ledger={}; people={}
    for j,c in enumerate(cohorts):
        limit=cohorts[j+1]['locked'] if j+1<len(cohorts) else None
        rule=c['rule'];lock=c['locked']
        for m in c['members']:
            key=(lock,m['group']);assert key not in people
            assert m['wins']+m['losses']>=rule['minDecided'] and m['priced']/m['judged']>=rule['minCoverage'] and m['net_lo']>0
            clean=m['rate']>=rule['minHit'];price=m['odds_lo']>=rule['minOdds']
            assert clean or price
            check(m['tier'],'重点观察' if clean and price else '高赔率对照' if price else '高命中对照','锁定条件')
            check(m['rate'],m['wins']/(m['wins']+m['losses']),'锁定命中率')
            result=people[key]=(m,[])
            for id,(p,e,v,first) in plans.items():
                if p['group']!=m['group'] or e!='赛前' or not first or first<=lock or limit and first>limit:continue
                assert id not in ledger
                one=all(len(l['main'])==1 and not l.get('cover') for l in p['legs'])
                stake=p.get('shown_stake');pay=p.get('shown_amount')
                has=isinstance(stake,(int,float)) and isinstance(pay,(int,float)) and 0<stake<=pay
                cls='单一报价' if one and has else '报价待核' if one else '分注待核'
                cost=c['unit'] if cls=='单一报价' and v in ('未中','命中') else None
                ret=None if cost is None else 0 if v=='未中' else float((Decimal(str(cost))*Decimal(str(pay))/Decimal(str(stake))).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
                net=None if cost is None else ret-cost
                ledger[id]=(p,first,lock,v,cls,cost,ret,net)
                result[1].append((v,net))
    lines=list(wsh.values)
    detail_head=next(i for i,line in enumerate(lines) if line[5]=='方案编号')
    seen=set()
    for rr in lines[detail_head+1:]:
        id=rr[5]
        if not id:continue
        assert id not in seen and id in ledger;seen.add(id)
        p,ko,lock,v,cls,cost,ret,net=ledger[id]
        for a,b in [(rr[1],p['group']),(rr[2].strftime('%Y-%m-%d %H:%M'),p['received']),(rr[3].strftime('%Y-%m-%d %H:%M'),ko),(rr[4],p['raw']),(rr[6],p.get('shown_stake')),(rr[7],p.get('shown_amount')),(rr[8],'赛前'),(rr[9],v),(rr[10],cls),(rr[12],int(cost is not None)),(rr[13],net),(rr[14],cost),(rr[15],ret),(rr[16].strftime('%Y-%m-%d %H:%M:%S'),lock)]:
            check(a,b,'名单逐单 '+id)
    assert seen==set(ledger)
    def after(vals):
        ver=[v for v,_ in vals];cash=[net for _,net in vals if net is not None]
        win=ver.count('命中');cover=ver.count('仅防守');loss=ver.count('未中');void=ver.count('无效');done=win+cover+loss
        return (len(vals),done,win,len(vals)-done-void,win/done if done else None,len(cash),sum(cash) if cash else None,cover,loss,void)
    summary_seen=set()
    for rr in lines[8:8+len(people)]:
        key=(rr[20].strftime('%Y-%m-%d %H:%M:%S'),rr[1])
        assert key not in summary_seen;summary_seen.add(key);m,vals=people[key]
        for j,v in enumerate([m['tier'],m['group'],m['rate'],m['odds_lo'],m['net_lo'],m['roi_lo'],m['wins']+m['losses'],*after(vals),m['priced'],m['judged'],m['net_rank']]):
            check(rr[j],v,'名单汇总 '+m['group'])
    assert set(people)==summary_seen
    recent=[v for (lock,g),(m,vals) in people.items() if lock==cohorts[-1]['locked'] and m['tier']=='重点观察' for v in vals]
    orig=[v for m,vals in people.values() for v in vals]
    for label,expect in [('本期重点组合计',after(recent)),('全部名单合计',after(orig))]:
        rr=next(row for row in lines if row[0]==label)
        for act,exp in zip(rr[7:17],expect):check(act,exp,'锁定后 '+label)
    for addr,val in [('A5',sum(m['tier']=='重点观察' for m in cohorts[-1]['members'])),('C5',after(recent)[0]),('E5',after(recent)[1]),('G5',after(recent)[4]),('I5',after(recent)[5]),('K5',after(recent)[6])]:check(wsh[addr].value,val,'赛前重点组 '+addr)
    print('锁定名单已复核。重点组登记 '+str(len(recent))+' 单，连同对照组共有 '+str(len(ledger))+' 单。')
archives=list((ROOT/'扫盘记录').glob('*.json')) if (ROOT/'扫盘记录').exists() else []
basket=[(d,r) for f in (ROOT/'篮球记录').glob('????-??-??.json') for d in [get(f)] for r in d['rows'] if r['kind']=='当日收单']
if basket:
    sh=ob['篮球收单']; stored={r[-1]:r for r in sh.iter_rows(min_row=8,max_col=14,values_only=True)}
    assert set(stored)=={p['id'] for _,p in basket} and not(set(stored)&set(plans))
    for d,p in basket:
        r=stored[p['id']]
        schedule=get(ROOT/d['schedule']['path'])
        assert hashlib.sha256((ROOT/d['schedule']['path']).read_bytes()).hexdigest()==d['schedule']['sha256']
        games={m['matchNumStr'][-3:]:m for g in schedule['value']['matchInfoList'] if g['businessDate']==p['date'] for m in g['subMatchList']}
        first=min(games[l['number']]['matchDate']+' '+games[l['number']]['matchTime'][:5] for l in p['legs'])
        assert (r[0].date().isoformat(),r[1:6],r[6].strftime('%Y-%m-%d %H:%M'),r[7].strftime('%Y-%m-%d %H:%M'),r[8],r[9])==(p['date'],(p['series'],p['raw'],p['stake'],p['amount'],p['result_printed']),p['received'],first,p['elig'],p['verdict'])
    assert sh['B4'].value==len(basket) and sh['H4'].value==sum(p['verdict']=='待开奖' for _,p in basket)
if archives:
    mode_data={True:{},False:{}}
    for f in archives:
        d=get(f)
        for p in d['rows']:
            mode_data[p['date']<d['batch']][p['group'],p['date'],p['number']]=p
    for history,book in [(True,hi),(False,ob)]:
        sh=book['扫盘分项']; rng=next(iter(sh.tables.values())).ref;_,h,_,last=range_boundaries(rng);seen=set()
        aggregate=defaultdict(list);stars=defaultdict(list)
        for rr in sh.iter_rows(min_row=h+1,max_row=last,values_only=True):
            key=(rr[0],rr[1].date().isoformat(),str(rr[2])[-3:]);p=mode_data[history][key]
            assert key not in seen; seen.add(key)
            if history:
                res=p['official']; raw=get(ROOT/res['evidence']);assert raw['success'] and str(raw['value']['oddsHistory']['matchId'])==str(p['mid'])
                eligible=True
                rr0=raw['value']['sectionsNo999']; assert rr0==rr[17]
                # Some regular result markets are not offered. A published exact score still determines the winner of the match.
                if 'HAD' not in res['markets']:
                    a,b=map(int,rr0.split(':'));res=dict(res,markets=dict(res['markets'],HAD='胜' if a>b else '负' if a<b else '平'))
            else:
                res=matches[(key[1],key[2])][1];eligible=panel_records[key][1]=='赛前'
            verdicts={}
            for k,ix in [('primary',6),('backup',8),('goals',10),('halves',12),('scores',14)]:
                v=evaluate(p['options'][k],res);check(rr[ix],v,str(key)+' '+k);verdicts[k]=v
                if history and p['options'][k]:assert (v=='命中')==p['grades_printed'][k]
                if eligible and v:
                    aggregate[(p['group'],k)].append(v)
                    label={'primary':'主推','backup':'次选','goals':'总进球','halves':'半全场','scores':'比分'}[k]
                    if label in p['stars']:stars[k].append(v)
            ks=['primary','backup'] if key[0]=='指导员初盘' else ['primary','goals','halves','scores']
            vv=[verdicts[k] for k in ks if verdicts[k]];anyv=next((r for r in ['命中','无效','待核对','待开奖'] if r in vv),'未中')
            check(rr[15],anyv,str(key)+' 覆盖')
            if eligible:aggregate[(p['group'],'any')].append(anyv)
        assert seen==set(mode_data[history])
        labels={'首选':'primary','胜平负栏':'primary','次选':'backup','总进球':'goals','半全场':'halves','比分':'scores','首选或次选':'any','任一玩法':'any'}
        for i in range(6,h-1):
            g=sh.cell(i,1).value;label=sh.cell(i,2).value
            if label not in labels:continue
            vals=aggregate[g,labels[label]];done=sum(x in ('命中','未中') for x in vals);hit=vals.count('命中')
            for col,val in [(3,len(vals)),(4,done),(5,hit),(6,hit/done if done else None)]:check(sh.cell(i,col).value,val,g+str(label))
        for i,k in enumerate(('primary','goals','halves','scores'),6):
            vals=stars[k];done=sum(x in ('命中','未中') for x in vals)
            for j,expect in [(12,len(vals)),(13,done),(14,vals.count('命中'))]:check(sh.cell(i,j).value,expect,'红星 '+k)
print('复核通过。'+str(len(group_plan))+'家，'+str(len(plans))+'条观察记录，'+str(total[3])+'条赛前，'+str(total[11])+'条迟到。')
