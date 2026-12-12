"""当日单行独立复读。只解析完整的场次与选项，供核差使用。"""
import re
from 读当日行 import flat

def sig(p):
    return tuple(sorted((l['number'],tuple(sorted(map(tuple,l['main']))),tuple(sorted(map(tuple,l['cover'])))) for l in p['legs']))

def choices(t):
    t=t.strip('.,、/+-串').removeprefix('场')
    t=t.replace('主胜','胜').replace('主负','负')
    if t=='双平':return [['HAD','平'],['HHAD','平']]
    if re.fullmatch('(?:让[胜平负]){1,3}',t):
        return [['HHAD',x] for x in t[1::2]]
    if re.fullmatch('[胜平负]',t):return [['HAD',t]]
    if re.fullmatch('(?:[胜平负]{2}){1,3}',t):
        return [['HAFU',t[i:i+2]] for i in range(0,len(t),2)]
    s=t.translate(str.maketrans('零一二三四五六七','01234567'))
    if re.fullmatch(r'(?:进球数?|进)?[0-6](?:[球、/.,+]?[0-6]){0,2}球',s):
        return [['TTG',x] for x in re.findall(r'\d',s)]
    if re.fullmatch(r'(?:进球数?|进)?7\+?球',s):return [['TTG','7+']]
    if re.fullmatch(r'[(（{]\d球[）)}]',s):return choices(s[1:-1])
    if re.fullmatch(r'(?:让?[胜平负]|[胜平负]{2})(?:[./、,+](?:让?[胜平负]|[胜平负]{2})){1,3}',t):
        return [opt for item in re.split('[./、,+]',t) for opt in choices(item)]
    raise ValueError('玩法需核图')

def parse(line,d):
    cells=[flat(x) for x in line.split('|')]
    pairs=[i for i in range(2,len(cells)-1) if re.fullmatch(r'[1-9]\d{1,5}',cells[i])
           and re.fullmatch(r'[1-9]\d{1,7}(?:\.\d{1,2})?',cells[i+1])]
    if len(pairs)!=1:raise ValueError('金额列需核图')
    i=pairs[0]
    wd='一二三四五六日'[d.weekday()]
    parts=[x for x in cells[1:i] if not re.fullmatch(r'\d\d?:\d\d(?:截止)?',x)]
    text=''.join(parts).removeprefix('周'+wd).removeprefix(wd)
    hits=list(re.finditer(r'(?<![0-9])(?:'+str(d.isoweekday())+r')?0\d\d',text))
    if not hits or hits[0].start()!=0:raise ValueError('场号需核图')
    legs=[]
    for j,m in enumerate(hits):
        s=text[m.end():hits[j+1].start() if j+1<len(hits) else len(text)].strip('.,、/+-串')
        main=choices(s)
        if any(k=='HAFU' for k,v in main) and any(k!='HAFU' for k,v in main):raise ValueError('半全场疑似缺字')
        if len(set(map(tuple,main)))!=len(main):raise ValueError('重复选项')
        legs.append(dict(number=m.group()[-3:],main=main,cover=[],selection=s,odds=None))
    if len(set(l['number'] for l in legs))!=len(legs):raise ValueError('同场多玩法')
    return dict(sport='足球',legs=legs,raw=' | '.join(parts),odds=None,shown_stake=int(cells[i]),
                shown_amount=float(cells[i+1]),unclear=[],printed=None),cells[i+2:]

def row(lines,d):
    wd='一二三四五六日'[d.weekday()]
    pattern=rf'(?:{d.year}[年./-])?0?{d.month}[月./-]0?{d.day}(?!\d)[日号]?(?:周{wd})?'
    matches=[l for l in lines if re.match(pattern,flat(l['text']))]
    out=dict(rows=matches,plan=None)
    if len(matches)!=1:out['error']='多行需拆分' if matches else '未定位日期'
    elif not re.fullmatch(pattern,flat(matches[0]['text'].split('|')[0])):out['error']='日期列不清'
    else:
        try:out['plan'],out['tail']=parse(matches[0]['text'],d)
        except ValueError as e:out['error']=str(e)
    return out

