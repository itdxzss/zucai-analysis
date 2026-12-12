"""从中国竞彩网赛事详情按竞彩 ID 查北京时间，校验销售日、场号、两队和比赛日。"""
from datetime import date, datetime, timedelta
import argparse, hashlib, json, time, csv, io
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from 公共 import ROOT, check_review, read, save, dump

BASE=ROOT/'赛果回执'
KICK=BASE/'开球'
TZ=ZoneInfo('Asia/Shanghai')
URL='https://webapi.sporttery.cn/gateway/uniform/football/getMatchHeadV1.qry?source=web&sportteryMatchId='

def index():
    out={}
    for p in sorted(BASE.glob('*/索引.json')):
        for entry in read(p)['files']:
            if not entry['file'].startswith('赛果-'): continue
            raw=(p.parent/entry['file']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry['sha256']: raise ValueError('赛果回执有变化')
            for m in json.loads(raw)['value']['matchResult']:
                out[int(m['matchId'])]=m
    return out

def sale_day(m):
    d=date.fromisoformat(m['matchDate'])
    wd=int(str(m['matchNum'])[0])
    diff=(d.isoweekday()-wd)%7
    if diff>1 or not 1<=wd<=7: raise ValueError('销售日待核 '+str(m['matchId']))
    return str(d-timedelta(days=diff))

def verify(m,doc):
    v=doc.get('value') or {}
    for a,b in [('matchId','sportteryMatchId'),('matchNumStr','matchNum'),('homeTeamId','sportteryHomeTeamId'),('awayTeamId','sportteryAwayTeamId')]:
        if not m.get(a) or str(m[a])!=str(v.get(b)): raise ValueError(f'{b}不符')
    t=datetime.strptime(v['matchDateTime'],'%Y-%m-%d %H:%M')
    if not doc.get('success') or str(t.date())!=m['matchDate']: raise ValueError('开球日不符')
    if m.get('poolStatus')!='Refund' and v.get('fullCourtGoal') and m.get('sectionsNo999') and v['fullCourtGoal']!=m['sectionsNo999']:raise ValueError('比分不符')
    return t.strftime('%Y-%m-%d %H:%M')

def detail(m,fetch=False):
    mid=str(m['matchId'])
    p=KICK/(mid+'.json')
    url=URL+mid
    if p.exists():
        raw=p.read_bytes()
        meta=read(KICK/(mid+'.meta'))
        if meta['url']!=url or meta['sha256']!=hashlib.sha256(raw).hexdigest():raise ValueError('详情校验失败 '+mid)
    elif fetch:
        check_review()
        time.sleep(.50)
        req=Request(url,headers={'User-Agent':'Mozilla/5.0','Referer':'https://www.sporttery.cn/'})
        with urlopen(req,timeout=12) as resp: raw=resp.read()
        verify(m,json.loads(raw))
        dump(KICK/(mid+'.meta'),dict(url=url,sha256=hashlib.sha256(raw).hexdigest(),checked=datetime.now(TZ).isoformat()))
        save(p,raw)
    else:
        return None
    return verify(m,json.loads(raw))

def schedule(day):
    matches={}
    for mid,m in index().items():
        if sale_day(m)!=day:continue
        n=str(m['matchNum'])[-3:]
        if n in matches: raise ValueError(f'一号多场 {day} {n}')
        when=detail(m)
        matches[n]=dict(mid=mid,number=n,home=m['allHomeTeam'],away=m['allAwayTeam'],
            league=m['leagueNameAbbr'],match_date=m['matchDate'],kickoff=when,line=m.get('goalLine') or None,
            official_status=m.get('poolStatus'),schedule_url=URL+str(mid),url=f'https://webapi.sporttery.cn/gateway/uniform/football/getFixedBonusV1.qry?matchId={mid}&clientCode=3001')
    return matches

def run(start,end,fetch=True):
    check_review()
    rows=[]
    for mid,m in sorted(index().items(),key=lambda t:(sale_day(t[1]),t[1]['matchNum'])):
        day=sale_day(m)
        if not start<=day<=end:continue
        reason=''
        try: when=detail(m,fetch)
        except (OSError,ValueError,KeyError,TypeError) as e:
            reason=str(e)[:90]
            print(day,mid,reason,flush=True)
            when=None
        rows.append([day,m['matchNumStr'],mid,m['allHomeTeam'],m['allAwayTeam'],when,reason,URL+str(mid),m.get('poolStatus')])
        if len(rows)%30==0:print(day,len(rows),flush=True)
    buf=io.StringIO(newline='')
    w=csv.writer(buf)
    w.writerow(['销售日','场号','体彩编号','主队','客队','开球时间（北京）','待查','官方详情','官方状态'])
    w.writerows(rows)
    save(BASE/f'历史赛程_{start}_{end}.csv',buf.getvalue().encode('utf-8-sig'))
    print('赛果列表',len(rows),'开球已验证',sum(bool(r[5]) for r in rows))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('start',type=lambda d:date.fromisoformat(d).isoformat())
    p.add_argument('end',type=lambda d:date.fromisoformat(d).isoformat())
    p.add_argument('--本机',action='store_true')
    a=p.parse_args()
    run(a.start,a.end,not a.本机)
