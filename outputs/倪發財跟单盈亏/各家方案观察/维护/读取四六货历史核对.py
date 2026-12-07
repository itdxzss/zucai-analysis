"""从已归档的原图转录及体彩回执读取选项与开奖，不使用发布者末栏判定。"""
import hashlib
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

root = Path(sys.argv[1])
archive = '赛果复核/四六货-20261128至20261205/体彩原始回执.zip'
history = json.loads((root/'历史资料/2026-12-06_补图02_往期转录.json').read_text())
source, = [s for s in history['sources'] if s['group']=='四六货' and s['id']=='41']
assert hashlib.sha256((root/source['path']).read_bytes()).hexdigest()==source['sha256']
picks = sorted((r for r in history['rows'] if r['group']=='四六货' and r['source_id']==source['id']
                and '2026-11-28' <= r['date'] <= '2026-12-05'),key=lambda r:r['date'], reverse=True)
assert len(picks)==len({r['date'] for r in picks})==7
zh={'H':'胜','D':'平','A':'负'}
data=[]
seen=set()
with ZipFile(root/archive) as z:
    lists=[]
    for f in z.namelist():
        if f.startswith('开奖列表/'):
            a=json.loads(z.read(f));assert a['success'];lists.extend(a['value']['matchResult'])
    for p in picks:
        day=date.fromisoformat(p['date']); dayno='周'+'一二三四五六日'[day.weekday()]
        raw=''.join(p['plan'].split()); pattern=r'(\d{3})(23球|让[胜平负]|[胜平负]{1,2})'
        parts=re.findall(pattern,raw)
        assert len(parts)==2 and ''.join(n+v for n,v in parts)==raw
        for num,pick in parts:
            key=dayno+num
            r,=[r for r in lists if r['matchNumStr']==key and r['matchDate'] in (str(day),str(day+timedelta(days=1)))]
            mid=r['matchId']; assert mid not in seen;seen.add(mid)
            api=json.loads(z.read(f'红框内14场/{mid}.json'));v=api['value'];o=v['oddsHistory']
            assert api['success'] and str(v['isCancel'])=='0' and str(r['matchResultStatus'])=='2'
            assert r['allHomeTeam']==o['homeTeamAllName'] and r['allAwayTeam']==o['awayTeamAllName']
            assert mid==o['matchId'] and r['sectionsNo999']==v['sectionsNo999']
            code='TTG' if pick=='23球' else 'HHAD' if pick.startswith('让') else 'HAFU' if len(pick)==2 else 'HAD'
            res,=[x for x in v['matchResultList'] if x['code']==code]
            assert res['matchId']==mid and str(res['refundStatus'])=='0'
            ans=res['combination']
            if code=='TTG':actual=ans+'球';options=['2球','3球']
            elif code=='HHAD':actual='让'+zh[ans];options=[pick];assert res['goalLine']==r['goalLine']
            elif code=='HAFU':actual=''.join(zh[a] for a in ans.split(':'));options=[pick]
            else:actual=zh[ans];options=[pick]
            data.append(dict(day=str(day),number=key,home=r['allHomeTeam'],away=r['allAwayTeam'],
                market={'TTG':'总进球','HAD':'胜平负','HAFU':'半全场','HHAD':'让球胜平负'}[code],options=options,actual=actual,
                line=int(r['goalLine']) if code=='HHAD' else None,ht=r['sectionsNo1'],ft=r['sectionsNo999'],mid=mid))
assert len(seen)==14
print(json.dumps({'image':source['path'],'archive':archive,'data':data},ensure_ascii=False))
