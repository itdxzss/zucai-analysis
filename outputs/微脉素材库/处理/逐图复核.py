"""逐图交代采纳依据，扫盘和第三方汇总只作佐证。"""
from collections import Counter,defaultdict
from html import escape as e
import re
from 公共 import ROOT,LOCAL,save
from 去重 import signature

def kind(reason):
    if reason=='篮球另核':return '篮球'
    if reason=='逐图核对':return '当日核图'
    if reason=='票面与原表查重':return '扫盘、汇总或实票'
    if reason in ('投入返还不完整或多档奖金','缺少明确投入或返还'):return '金额'
    if reason in ('来源系列需核实','同表头系列需核','同表头系列待核','多张同表头需核系列','核实系列或日期',
                  '同名多图需核系列','发帖为武杰但图片品牌不同需核主防和归属','标题或系列被遮挡','需核日期'):
        return '家名、系列或日期'
    if reason in ('需核全图多单或与前帖比对','须核整页','多家汇总需与原始发图逐单比对',
                  '票面金额和重复证据待核','查票面与公开方案是否重复','核票与方案的对应关系'):
        return '扫盘、汇总或实票'
    return '玩法、场次、遮挡或金额'

def compare(doc,records,folder,write):
    mids={m['number']:m['mid'] for m in doc['matches']}
    def picks(p):
        return signature(dict(p,group='汇总',series='对照'),mids)[2]
    names=defaultdict(list)
    for p in doc['plans']:names[p['group']].append(p)
    short={'梅西':'传奇梅西','聚焦':'聚焦.足球','水花':'水花儿','海尔':'海尔兄弟','巴萨':'巴萨俱乐部团队'}
    output=[]
    for i,r in records.items():
        v=r.get('review',{})
        if not v.get('summary'):continue
        seen=set()
        counts=Counter()
        for j,t in enumerate(v['summary'],1):
            n=t['name']
            # “牛总2.0”里的 2.0 是系列，不能把“.0”当成系列去匹配另一家“牛总2”。
            g=next((x for x in sorted(set(short)|set(names),key=len,reverse=True) if n.startswith(x)
                    and (re.fullmatch(r'(?:[0-9]+(?:\.[0-9]+)?倍?|单关|半全场|比分|方丈高赔|3号)?',n[len(x):])
                         or any(n==x+p['series'] for p in names.get(x,[])))),n)
            if t.get('verified_group') in names:
                g=t['verified_group']
            g=short.get(g,g)
            eq=[p for p in names[g] if picks(p)==picks(t)]
            ref='、'.join(p['id'] for p in eq)
            if (n,picks(t)) in seen:
                state='表内重列'
            elif eq:state='同家选号相同'
            elif names[g]:state='同家未见相同单'
            else:state='无同名原单佐证'
            seen.add((n,picks(t)))
            counts[state]+=1
            note=''
            if n=='梅西比分' and state=='同家未见相同单':
                original=next((p for p in names[g] if p['series']=='比分'),None)
                if original:
                    note='原表当天为'+original['raw']+'，汇总改用了前一天的场号，以原表为准'
                    ref=original['id']
            if n in ('京城','杰哥'):
                maybe=[p for p in doc['plans'] if p['group'] in ('京诚','武杰','杰哥球探') and picks(p)==picks(t)]
                if maybe:
                    note='相近名称有同选，未直接认作同一家'
                    ref='、'.join(p['id'] for p in maybe)
            output.append([i,r['image']['title'],j,n,t['raw'],state,ref,note])
        r['summary_check']=dict(counts)
    write(folder/'汇总逐项查重.csv',['汇总原图','发帖名','图内顺序','原单名','原文选号','核对结论','关联原单','说明'],output)
    print('汇总行',len(output),Counter(x[5] for x in output))

def shown(p):
    amt=p.get('shown_amount_text') or p.get('shown_amount')
    if p.get('odds') and amt is None:return '赔率 '+str(p['odds'])
    return str(p.get('shown_stake') or '未写')+' / '+str(amt or '未写')

def report(doc,records,folder,write):
    compare(doc,records,folder,write)
    audited=[]; scans=[]; ticket=[]; basket=[]; pages=defaultdict(list)
    for k,r in records.items():
        im=r['image'];v=r.get('review',{})
        if r.get('basketball'):
            p=r['basketball']
            basket.append([k,im['published'],p['group'],p['series'],p['subseries'],p['raw'],shown(p),
                p['first_kickoff'],p['post_elig'],p['verdict'],' / '.join(l['number']+' '+l['score']+' '+l['verdict'] for l in p['legs'] if not p.get('conflict')),','.join(p['images']),p['note']])
        if 'prior_reason' not in v:continue
        reason=v['prior_reason']
        category=kind(reason)
        items=v.get('plans') or ([v['basketball']] if v.get('basketball') else [])
        refs=[v.get('ticket_of') or r.get('reference')]+v.get('also_shown',[])
        refs='、'.join(x for x in refs if x)
        if v.get('ticket_of'):
            ticket.append([k,v['ticket_of'],items[0]['group'],items[0]['raw'],shown(items[0]),'同一方案，票面留作佐证'])
        raw=' / '.join(p['group']+' '+p.get('subseries',p['series'])+'　'+p['raw'] for p in items)
        amount=' · '.join(shown(p) for p in items)
        notes=list(dict.fromkeys(p['note'] for p in items))
        if 'sweep' in v:
            s=v['sweep']
            for num,selection in s['items'].items():
                scans.append([k,im['published'],s['sport'],s['group'],num,selection,s['note']])
            notes.insert(0,f"{s['group']}有{len(s['items'])}场。"+s['note'])
        if 'summary_check' in r:
            notes.append('，'.join(f'{a} {b} 条' for a,b in r['summary_check'].items())+'。只作对照，不添单。')
        if v.get('no_plan_reason'):notes.append(v['no_plan_reason'])
        if r['issues']:notes.extend(r['issues'])
        why=' '.join(dict.fromkeys(notes))
        state='实票已合并' if v.get('ticket_of') else r['status']
        if v.get('plans') and len(items)>1:state+=f' {len(items)} 单'
        if r['status']=='待人工':category='未计入'
        if r['status']=='已跳过':category='已跳过'
        audited.append([k,im['published'],im['title'],kind(reason),reason,state,raw,amount,why,refs])
        pages[category].append('<article><div class="meta">'+e(im['published'][11:])+'　'+e(im['title'])+'　<b>'+e(state)+'</b>　<a target="_blank" href="../'+e(im['path'])+'">打开原图 '+e(k)+'</a></div><div>'+e(raw)+'</div><div class="note">'+e(why)+'</div>'+
             ('<small>图示投入 / 金额　'+e(amount)+'</small>' if amount else '')+
             ('<small>　对照图　'+e(refs)+'</small>' if refs else '')+'</article>')
    write(folder/'篮球核对.csv',['原图','发帖','家','系列','分项','原文','图示投入 / 金额','首场时间（赛程图）','发帖时效','整单','客主比分及判定','关联图','说明'],basket)
    write(folder/'原待核逐图处理.csv',['图号','原帖时间','标题','原分类','原标记','现在状态','本次登记','图示投入 / 金额','判读依据','相关原图'],audited)
    write(folder/'扫盘分场.csv',['原图','原帖时间','项目','家','场号','图上方向（简写）','核对说明'],scans)
    write(folder/'实票查重.csv',['票面图号','原表图号','家','逐场选项','图示投入 / 金额','结论'],ticket)
    html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>佳佳 · 逐图核对</title>
<style>body{font:16px/1.65 system-ui;color:#183438;background:#f5f8f7;margin:3% auto;padding:0 4%;max-width:1040px}a,b{color:#00665b}details{background:white;border:1px solid #d9e4e2;border-radius:10px;margin:12px 0}summary{cursor:pointer;font-weight:650;padding:14px 20px}article{border-top:1px solid #e2e8e7;padding:15px 20px}small,.note{color:#526671}.meta{font-size:15px;margin-bottom:6px}.note{margin-bottom:5px}#hold b{color:#a43f15}a{display:inline-block}input{padding:10px;width:75%;max-width:520px;font:inherit;border:1px solid #8ca8a6;border-radius:6px}h1{font-size:24px}</style>
'''
    html+=f'<h1>佳佳 · {doc["date"]} 逐图核对 {len(audited)} 张</h1><p>已跳过 {len(pages["已跳过"])} 张，待核 {len(pages["未计入"])} 张。只要能确认当天选择，缺金额也保留方案。原图在本机，点击图号可看全图。</p><input placeholder="搜家名、场号或原图编号" type="search">'
    for title in ['已跳过','未计入','当日核图','金额','家名、系列或日期','玩法、场次、遮挡或金额','扫盘、汇总或实票','篮球']:
        cards=pages[title]
        if cards:html+='<details '+('open id="hold"' if title in ('未计入','已跳过') else '')+'><summary>'+title+f'　{len(cards)} 张</summary>'+''.join(cards)+'</details>'
    html+='''<script>document.querySelector("input").oninput=ev=>{let q=ev.target.value.trim().toLowerCase();for(let d of document.querySelectorAll("details")){for(let a of d.querySelectorAll("article"))a.hidden=!a.textContent.toLowerCase().includes(q);d.hidden=!d.querySelector("article:not([hidden])");d.open=q?true:d.id==="hold"}}</script></html>'''
    save(LOCAL/(doc['date']+'待核原图索引.html'),html.encode())
    print('逐图分类',Counter(x[3] for x in audited),'当前状态',Counter(r['status'] for r in records.values()))
    return sum(x[9]!='待核对' for x in basket)

