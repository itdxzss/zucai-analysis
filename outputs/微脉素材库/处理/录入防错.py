"""对照当日原图文字与拟录值。只提示差异，不用 OCR 覆盖人工，不查赛果猜选择。"""
from datetime import date
import hashlib,json,re
from 公共 import LOCAL,dump,read
from 读当日行 import flat
from 当日行复核 import row,sig

# 已发布的 13 至 17 日按原流程保留，历史回放可显式调用 inspect_image。
START='2026-11-18'
# 只用于核对同一张图的题头和帖名，不据此给方案归家或合并来源。
SHORT={'猴子':'猴子俱乐部','巴萨':'巴萨俱乐部团队','梅西':'传奇梅西','大风车':'福建大风车',
       '豫北小老弟':'豫北老弟','星光':'星光足球','糖果':'糖果体育','耕耘':'耕耘足球A'}

def identity_risks(title,header,group):
    title,header,group=map(flat,(title,header,group))
    if group=='大风车' and '大风车' in title:
        return ['帖名为简称，核对福建大风车水印和历史系列']
    brands=[s for s in re.split(r'[,，、/。+]+',title) if len(s)>=2 and s in header]
    if not group or not brands or group in header:return []
    if any(s==group or SHORT.get(s)==group for s in brands):return []
    return ['题头和帖名指向其他家 '+'、'.join(brands)]

def risks(plan):
    flags=[]
    legs=plan['legs']
    series=plan['series']
    # 只提示已核实的易混写法。新表确实不同的，核图说明后仍可独立登记。
    prior={('狼图腾','总进球'):'总进0',('北哥','2.0'):'2.0赔率',
           ('福建大风车','2.0'):'二串一',('福建大风车','总进球'):'进球'}
    old=prior.get((plan['group'],series))
    if old:flags.append('核对是否为原有系列 '+old)
    if '半全' in series and not any(k=='HAFU' for l in legs for k,v in l['main']):
        flags.append('系列与玩法不符')
    if '单关' in series and len(legs)>1:flags.append('单关系列有多场')
    if re.search(r'3串4|三串四',series) and plan.get('minimum_hits')!=2:
        flags.append('核对三串四容错条件')
    return flags

def auto_risks(plan):
    flags=risks(plan)
    if re.search('[零一二三四五六七].{0,3}球',plan['raw']):flags.append('中文球数逐字核')
    if any(l['main']==[['HAD','平']] for l in plan['legs']):flags.append('单平核对双平或半全场漏字')
    if any(len(l['main'])>=3 for l in plan['legs']):flags.append('三项及以上核漏选')
    return flags

def fields(p):
    if p.get('sport')=='篮球':
        return dict(家=p['group'],系列=p['subseries'],场次选择=[
            [l['number'],l['selection']] for l in p['legs']])
    return dict(家=p['group'],系列=p['series'],场次主防=sig(p),投入=p.get('shown_stake'),
                返还=p.get('shown_amount'),最低命中=p.get('minimum_hits'))

def basketball_risks(header,p):
    flags=[]
    if re.match('火狼女[蓝篮]球',flat(header)) and (p['group'],p['subseries'])!=('火狼女','让分'):
        flags.append('火狼女篮球表核对原家和让分系列')
    numbers=[l['number'] for l in p['legs']]
    if len(set(numbers))!=len(numbers):
        flags.append('篮球同场重复，核对场次，无法区分则待核')
    return flags

def inspect_image(day,im,lines,plans):
    """已拆单的多单图沿用逐图核图流程，单行解析不能直接取代多单。"""
    if len(plans)!=1:return
    p=plans[0]
    header=flat(lines[0]['text']) if lines else ''
    if p.get('sport')=='篮球':
        q=dict(rows=lines,plan=None)
        faults=basketball_risks(header,p)
    elif p.get('sport')=='足球':
        q=row(lines,date.fromisoformat(day))
        faults=risks(p)
        faults.extend(identity_risks(im['title'],header,p['group']))
    else:return
    if q['plan']:
        a=q['plan']
        if sig(a)!=sig(p):faults.append('场次、玩法、选项或主防不一致')
        for key,name in [('shown_stake','投入'),('shown_amount','返还')]:
            if p.get(key) is not None and p[key]!=a[key]:
                faults.append(name+'与当日识别行不同')
    if not faults:return
    evidence=dict(日期=day,图号=im['id'],散列=im['sha256'],帖子=im['title'],图头=header,
                  当日识别行=[v['text'] for v in q['rows']],拟录=fields(p),差异=faults)
    raw=json.dumps(evidence,sort_keys=True,ensure_ascii=False).encode()
    evidence['核对码']=hashlib.sha256(raw).hexdigest()[:16]
    return evidence

def check(day,records,folder=None):
    """原图上的勘误写进核图文件。证据变化会使旧核差说明自动失效。"""
    folder=folder or LOCAL/'录入防错'
    path=folder/(day+'.json')
    history=read(path) if path.exists() else {}
    current=set()
    unresolved=[]
    for k,r in records.items():
        review=r.get('review',{})
        plans=[review['basketball']] if review.get('basketball') else review.get('plans',r.get('accepted',[]))
        if not plans:continue
        im=r['image']
        vision=r.get('vision',{})
        lines=[dict(text=t) for t in vision.get('today',[])]
        header=vision.get('header','')
        if header and (not lines or header!=lines[0]['text']):lines.insert(0,dict(text=header))
        item=inspect_image(day,im,lines,plans)
        if not item:continue
        code=item['核对码']
        current.add(code)
        notes=review.get('核差说明',{})
        reason=notes.get(code) if isinstance(notes,dict) else None
        if not isinstance(reason,str) or not reason.strip():
            unresolved.append(k)
            item.update(状态='待核原图')
        else:
            item.update(状态='已核原图',原因=reason.strip())
        item['处理记录']=history.get(code,{}).get('处理记录',[])
        history[code]=item
    for code,old in history.items():
        if code not in current:
            old['状态']='本轮未再触发，保留原差异'
            r=records.get(old['图号'],{})
            v=r.get('review',{})
            notes=v.get('核差说明',{})
            if isinstance(notes,dict) and notes.get(code):old['原因']=notes[code]
            old['本轮拟录']=([fields(v['basketball'])] if v.get('basketball') else
                            [fields(p) for p in v.get('plans',r.get('accepted',[]))])
        action={k:old[k] for k in ('状态','原因','本轮拟录') if k in old}
        log=old.setdefault('处理记录',[])
        if not log or log[-1]!=action:log.append(action)
    if history:dump(path,history)
    if unresolved:
        raise ValueError(f'{len(unresolved)} 张图与录入有差异，先核原图。详见 {path}。图号 '+'、'.join(unresolved[:8]))

