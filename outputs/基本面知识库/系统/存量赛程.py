"""取库内本季已赛和球探截至采集时已公布的未赛赛程，保留来源定位。"""
import csv
import html
import json
import re
from datetime import datetime
from pathlib import Path

from 同场核名 import BJ, CELLS, ROWS, TAGS
from 球队名册 import ROOT
from 时间 import iso_time

FIELDS = '比赛标识 赛事 赛季 开球日期 开球时间 主队ID 主队 客队ID 客队 状态 全场比分 来源'.split()


def csv_rows(name):
    with (ROOT/'数据'/name).open(newline='') as f:
        return list(csv.DictReader(f))


def clean(s):
    return ' '.join(html.unescape(TAGS.sub(' ',s)).split())


def season(name,year):
    if name in {'瑞超','挪超','芬超','韩职','美职','巴甲'}:
        return str(year)
    return f'{year}/{year+1}' if name=='日职' else f'{year}-{str(year+1)[2:]}'


def source(meta):
    return {k:meta[k] for k in ('channel','url','checked')}


def fixtures(db, day, folder):
    teams=csv_rows('球队对照表.csv')
    scope={r['体彩teamId'] for r in teams if r['本季范围']=='是'}
    leagues=csv_rows('赛事.csv')
    labels={n:r['中文名'] for r in leagues for n in r['球探赛事名'].split('；')}
    names={}; display={}
    for r in teams+csv_rows('非体彩球队.csv'):
        tid=r.get('体彩teamId') or r['本地编号']
        display[tid]=r.get('简称') or r['球探名字'] or r['football-data名字']
        for name in [r['球探名字'],*r['球探别名'].split('；')]:
            if name:names[name]=tid
    origins={}
    for mid,site,url,ts,ref in db.execute('SELECT 比赛ID,来源.渠道,原始链接,获取时间,定位 FROM 比赛来源 JOIN 来源 USING(来源ID) ORDER BY 来源ID'):
        origins.setdefault(mid,[]).append(dict(channel=site,url=url,checked=ts,ref=ref))
    records=[]
    for mid,league,ss,d,k,h,a,ft in db.execute('SELECT 比赛ID,中文名,赛季,开球日期,开球时间,主队ID,客队ID,全场比分 FROM 比赛 JOIN 赛事 ON 赛事.leagueId=比赛.赛事 WHERE 全场比分 IS NOT NULL ORDER BY 开球日期,比赛ID'):
        if ss==season(league,day.year) and {h,a}&scope:
            records.append(dict(zip(FIELDS,[mid,league,ss,d,k,h,display[h],a,display[a],'已赛',ft,origins[mid]])))
    seen=set()
    for p in sorted((folder/'球探').glob('Next_*.htm')):
        m=json.loads(p.with_suffix('.meta.json').read_text())
        text=p.read_bytes().decode('gb18030',errors='replace')
        if '/image/error_404.gif' in text:
            continue
        for ident,body in ROWS.findall(text):
            cells=CELLS.findall(body)
            label,clock,state,h,score,a=map(clean,cells[:6])
            if label not in labels:continue
            k=datetime.strptime(f'{day.year}-{clock}','%Y-%m-%d %H:%M').replace(tzinfo=BJ)
            if k<iso_time(m['checked']) or ident in seen or score!='-':continue
            h,a=[re.sub(r'\[[^\]]*\]|[(（]中[)）]', '',n).strip() for n in (h,a)]
            hid,aid=names.get(h),names.get(a)
            if not {hid,aid}&scope:continue
            seen.add(ident)
            records.append(dict(zip(FIELDS,['QT'+ident,labels[label],season(labels[label],day.year),str(k.date()),
                k.isoformat(timespec='seconds'),hid,h,aid,a,state or '未赛',None,[dict(source(m),ref=ident)]])))
    return records
