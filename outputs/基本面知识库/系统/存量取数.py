"""3A 公开页快照。复用同日原件；限速、robots 和访问流水沿用阶段一。"""
import argparse
import csv
import json
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import URLError

from 阶段一取数 import ROOT, fetch, now, snapshot, dump, SITES

SITES['英超官网'] = 'https://www.premierleague.com'


def scope():
    with (ROOT/'数据/球队对照表.csv').open(newline='') as f:
        return [r for r in csv.DictReader(f) if r['本季范围']=='是']


def collect(site, url, dest, cached=None):
    meta = dest.with_suffix('.meta.json')
    if meta.exists():
        return
    if cached:
        source, data = cached
    else:
        for attempt in range(2):
            try:
                source, data = fetch(site,urlsplit(url).path)
                break
            except (URLError, TimeoutError) as err:
                # 仅传输中断按原 URL 复核一次。拒访与校验页不重试。
                if attempt==0:continue
                failure=dict(status=None,error=str(err))
            except RuntimeError as err:
                if not str(err).startswith('未取得公开数据 404 '):raise
                failure=dict(status=404)
            snapshot(meta,dump(dict(channel=site,url=url,checked=now().isoformat(timespec='seconds'),**failure)))
            return
    snapshot(dest,data)
    snapshot(meta,dump(source))


def g0(day,site):
    ledger = ROOT/'实施/证据/阶段0'/site/'本轮实测.jsonl'
    folder = ROOT/'原始'/str(day)/site
    cache = {}
    for line in ledger.read_text().splitlines():
        m = json.loads(line)
        if m.get('status')!=200 or not m['checked'].startswith(str(day)):
            continue
        files = list(folder.glob('*-'+m['label']))
        if len(files)==1:
            cache[m['url']] = m,files[0]
    return cache


def run(kind,day):
    base=ROOT/'快照/存量'/str(day)
    if kind=='球探':
        for delta in range(14):
            name=(day+timedelta(days=delta)).strftime('Next_%Y%m%d.htm')
            collect(kind,SITES[kind]+'/football/'+name,base/kind/name)
    elif kind=='球队':
        site='Sportsmole'
        cache=g0(day,site)
        for r in scope():
            if not r['Sportsmole球队页']:
                continue
            url=r['Sportsmole球队页']+'squad.html'
            item=cache.get(url)
            collect(site,url,base/site/'名单'/(r['体彩teamId']+'.html'),
                    (item[0],item[1].read_bytes()) if item else None)
    elif kind=='英超官网':
        for page in ('/en/latest-player-injuries','/en/news/4425344'):
            collect(kind,SITES[kind]+page,base/kind/(page.split('/')[-1]+'.html'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind',choices=('球探','球队','英超官网'))
    parser.add_argument('day',type=date.fromisoformat)
    args=parser.parse_args()
    run(args.kind,args.day)
