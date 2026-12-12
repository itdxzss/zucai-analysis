"""只解析能完整匹配的当日行。列识别有歧义时保留原文并送人工。"""
import re, unicodedata
from datetime import date

def flat(s):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',s))

def options(value):
    if value=='双平':return [['HAD','平'],['HHAD','平']]
    if re.fullmatch(r'让[胜平负]',value): return [['HHAD',value[1]]]
    if re.fullmatch(r'[胜平负]',value): return [['HAD',value]]
    if re.fullmatch(r'[胜平负]{2}(?:[/、][胜平负]{2})*', value):
        return [['HAFU',v] for v in re.split('[/、]',value)]
    if value.endswith('球'):
        v=value.removeprefix('进')[:-1]
        if re.fullmatch(r'[0-6](?:[.、/球,]?[0-6]){0,2}',v):
            vals=re.findall('[0-6]',v)
            if len(vals)==len(set(vals)): return [['TTG',v] for v in vals]
        if v=='7+':return [['TTG',v]]
    raise ValueError('玩法或选项待核')

def legs_of(raw,day):
    wd=date.fromisoformat(day).isoweekday()
    s=flat(raw).replace('|','')
    nums=list(re.finditer(r'(?<![0-9])(?:[1-7]?0[0-9]{2})(?![0-9])',s))
    if not nums or nums[0].start()!=0:raise ValueError('场号需人工确认')
    legs=[]
    for i,match in enumerate(nums):
        number=match.group()
        if len(number)==4 and number[0]!=str(wd):raise ValueError('星期场号不符')
        text=s[match.end():nums[i+1].start() if i+1<len(nums) else len(s)]
        value=text.strip('./,、+-').removeprefix('场')
        if not value:raise ValueError('选项待核')
        legs.append(dict(number=number[-3:],main=options(value),cover=[],selection=value,odds=None))
    if len({l['number'] for l in legs})!=len(legs):raise ValueError('同场多玩法待核')
    return legs

def candidate(lines,day):
    d=date.fromisoformat(day)
    pattern=re.compile(rf'^(?:{d.year}[./年-])?0?{d.month}[./月-]0?{d.day}(?!\d)日?')
    today=[l['text'] for l in lines if pattern.match(flat(l['text']))]
    head=lines[0]['text'] if lines else ''
    data=dict(header=head,today=today,plan=None)
    if len(today)!=1:
        return data,['多行或多单需分拆' if today else '未定位到当日行']
    cells=[flat(v) for v in today[0].split('|')]
    if not pattern.fullmatch(cells[0]):return data,['日期列需核实']
    # 不用 3 位场号当金额。仅采信完整可分的投入、返还两列。
    pairs=[i for i in range(2,len(cells)-1) if re.fullmatch(r'[1-9]\d{1,5}',cells[i])
           and re.fullmatch(r'[1-9]\d{1,7}(?:\.\d{1,2})?',cells[i+1])]
    if len(pairs)!=1:return data,['投入或返还列不明确']
    pos=pairs[0]
    picks=cells[1:pos]
    if picks and picks[0] in list('一二三四五六日'):
        if picks.pop(0)!='一二三四五六日'[d.weekday()]: return data,['星期不符']
    raw=' | '.join(picks)
    try:legs=legs_of(raw,day)
    except ValueError as e:return data,[str(e)]
    data['plan']=dict(group=None,series=None,sport='足球',raw=raw,legs=legs,shown_stake=int(cells[pos]),
                      shown_amount=float(cells[pos+1]),odds=None,printed=''.join(cells[pos+2:]) or None,unclear=[])
    return data,[]
