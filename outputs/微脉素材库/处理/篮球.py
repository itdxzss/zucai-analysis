"""篮球按原图分值回看。客队在前，主队在后。主队让分加到主队得分。"""
from collections import defaultdict
import re
from 公共 import ROOT, OBS, read, dump
import hashlib

def fixtures(day, timing):
    folder=ROOT/'赛果回执/篮球'/day
    index=read(folder/'索引.json')
    def checked(name):
        f=folder/name
        if hashlib.sha256(f.read_bytes()).hexdigest()!=index[name]['sha256']:
            raise ValueError('篮球回执变化 '+name)
        r=read(f)
        if not r['success']:raise ValueError(name)
        return r['value']
    matches={}
    for r in checked('官方赛果.json')['matchResult']:
        num=str(r['matchNum'])[-3:]
        if num not in timing['times'] or not r['matchNumStr'].startswith(timing['weekday']):continue
        mid=r['matchId']
        file=f'{mid}.json'
        details=checked(file)
        o,score=details['oddsHistory'],details['matchResult']
        away,home=map(int,r['finalScore'].split(':'))
        if not (mid==o['matchId']==score['matchId'] and score['poolStatus']=='Payout'
            and score['sectionsNo999']==r['finalScore'] and r['allHomeTeam']==score['homeTeamAllName']
            and r['allAwayTeam']==score['awayTeamAllName'] and num not in matches):
            raise ValueError('篮球队名、比分或编号异常 '+num)
        def offered(market):
            return sorted({float(x['goalLine']) for x in o[market]})
        matches[num]=dict(number=num,mid=mid,away=r['allAwayTeam'],home=r['allHomeTeam'],
            kickoff=r['matchDate']+' '+timing['times'][num],time_source=timing['image_id'],
            score=r['finalScore'],hdc=offered('hdcList'),hilo=offered('hiloList'),
            url=index[file]['url'],sha256=index[file]['sha256'])
        if o['mnlList'] and ((o['mnlList'][-1]['combination']=='H')!=(home>away)):
            raise ValueError('篮球主客方向不符 '+num)
    if set(matches)!=set(timing['times']):raise ValueError('篮球场次不齐')
    return matches,index['官方赛果.json']

def settle(leg,match):
    sel=leg['selection']
    a,h=map(int,match['score'].split(':'))
    if sel in ('主胜','主负'):
        return (h>a)==(sel=='主胜'),[]
    if sel=='主胜1-5或客胜1-5':
        return 1<=abs(h-a)<=5,[]
    if sel=='主胜1-5或6-10':
        return 1<=h-a<=10,[]
    if sel=='客胜1-5或6-10':
        return 1<=a-h<=10,[]
    m=re.fullmatch(r'(让胜|让负|大|小)([+-]?\d+(?:\.\d+)?)?',sel)
    if not m:return None,[]
    kind,s=m.groups()
    spread=kind.startswith('让')
    values=match['hdc' if spread else 'hilo']
    if s:
        values=[v for v in values if (v==float(s) if not spread or s[0] in '+-' else abs(v)==float(s))]
    outcomes={((h+v>a)==(kind=='让胜') if spread else (h+a>v)==(kind=='大')) for v in values}
    return (outcomes.pop() if len(outcomes)==1 else None),values

def archive(doc,records,*,write=True):
    day=doc['date']
    batch=[r for r in records.values() if r.get('review',{}).get('basketball')]
    if not batch:return None
    source=next(r['image']['id'] for r in records.values() if r.get('review',{}).get('times'))
    ref=records[source]
    timing=dict(image_id=source,times=ref['review']['times'],weekday=ref['review']['weekday'],sha256=ref['image']['sha256'])
    matches,receipt=fixtures(day,timing)
    rows=[]
    index={}
    for r in batch:
        im=r['image']
        i=im['id']
        p=r['review']['basketball']
        im.update(group=p['group'],series='篮球')
        key=(p['group'],p['subseries'],tuple(sorted((matches[l['number']]['mid'],l['selection']) for l in p['legs'])))
        if key in index:
            row=index[key]
            row['images'].append(i)
            r.update(status='篮球重复',reference=row['image_id'])
            continue
        legs=[]
        for l in p['legs']:
            m=matches[l['number']]
            outcome,lines=settle(l,m)
            legs.append(dict(l,mid=m['mid'],score=m['score'],checked_lines=lines,
                             verdict='待核对' if outcome is None else ('命中' if outcome else '未中')))
        ko=min(matches[l['number']]['kickoff'] for l in legs)
        why=p.get('conflict','')
        if not why and any(l['verdict']=='待核对' for l in legs):
            why='图示选择或分值未匹配体彩当天的公开记录，保留原图等待核对'
        row=dict(p,id='basket-'+i,image_id=i,images=[i],kind='历史原帖',date=day,published=im['published'],
            first_kickoff=ko,received=None,elig='历史原帖',post_elig='迟到' if im['published']>=ko else '赛前',
            legs=legs,verdict='待核对' if why else '未中' if any(l['verdict']=='未中' for l in legs) else '命中')
        rows.append(row)
        index[key]=row
        r['basketball']=row
        r.update(status='待人工' if why else '篮球已录',issues=[why] if why else [])
    by_image={r['image_id']:r for r in rows}
    for i,r in records.items():
        first=r.get('reference')
        if isinstance(first,str) and first in by_image:
            p=by_image[first]
            if i not in p['images']:p['images'].append(i)
            r['image'].update(group=p['group'],series='篮球')
    images={i:dict(path=records[i]['image']['path'],sha256=records[i]['image']['sha256']) for p in rows for i in p['images']}
    result=dict(batch=day,sport='篮球',origin='历史原帖',timing=timing,receipt=receipt,images=images,
                matches=sorted(matches.values(),key=lambda m:m['number']),rows=rows)
    if write:dump(OBS/'篮球记录'/(day+'.json'),result)
    return result

