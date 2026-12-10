"""核对日更实际引用的外链以及北京时间访问账。只读原件，输出证据不含正文。"""
import csv
import hashlib
from collections import Counter, defaultdict
from datetime import datetime

from 历史来源 import FD
from 每日.通用 import LEDGER, ROOT, Blocker, family_of, lines, local_day, now, read, save
from 每日.入库 import batch_games
from 近况外链自查 import urlkey, visit_index
from 时间 import iso_time


def used_urls(day):
    source=local_day(day)
    urls=set()
    p=source/'入库批次.json'
    if p.is_file():
        obj=read(p)
        urls.update(m['url'] for g in batch_games(obj) for site,m in g.items() if site!=FD)
        urls.update(m['url'] for g in obj['未赛'] for m in g['来源'])
        coverage=read(source/'早更新.json')['比对覆盖']
        urls.update(m['url'] for name,m in obj['榜页'].items() if coverage[name]['对照行'])
    p=source/'今日名单.json'
    if p.is_file():
        urls.add(read(p)['来源']['url'])
    p=ROOT/'数据/渠道记分.csv'
    if p.is_file():
        with p.open(newline='') as f:
            urls.update(r[k] for r in csv.DictReader(f) for k in ('声明来源','实际来源') if r[k])
    for p in source.glob('近况-*/引用自查.json'):
        urls.update(read(p))
    return {urlkey(s) for s in urls}


def check_local_results(day):
    source = local_day(day)
    path = source/'入库批次.json'
    if not path.is_file():
        return 0
    rows = [g[FD] for g in batch_games(read(path)) if FD in g]
    if not rows:
        return 0
    base = ROOT/'快照/历史导入来源'
    folder = base/read(source/'早更新.json')['本机文件']['批次']
    manifest = read(folder/'来源.json')['足球文件']
    checked = set()
    for row in rows:
        name,sep,line = row['ref'].partition('#L')
        if not sep or not line.isdecimal() or name not in manifest or manifest[name]['url']!=row['url']:
            raise Blocker('本机赛果没有可回查的文件或 CSV 行号')
        if name not in checked:
            if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=manifest[name]['sha256']:
                raise Blocker('本机赛果快照 SHA-256 核对失败')
            checked.add(name)
    return len(rows)


def request_audit(day, since=None):
    groups=defaultdict(list)
    prefix=str(day)
    for path in LEDGER.glob('*.jsonl'):
        for r in lines(path):
            if r['start'].startswith(prefix):
                groups[family_of(r['url'])].append(r)
    counts=Counter({k:len(v) for k,v in groups.items()})
    selected=Counter()
    gaps=[]
    all_selected=[]
    for site,entries in groups.items():
        entries.sort(key=lambda r:r['start'])
        for r in entries:
            if since is None or r['start']>=since:
                selected[site]+=1
                all_selected.append(r)
        for a,b in zip(entries,entries[1:]):
            if since is None or b['start']>=since:
                gaps.append(iso_time(b['start']).timestamp()-a['ended'])
    stops=[]
    for path in (LEDGER/'每日停用').glob('*.json'):
        meta=read(path)['meta']
        if not meta['start'].startswith(prefix) or since is not None and meta['start']<since:
            continue
        repeats=sum(r['start']>meta['start'] for r in groups[family_of(meta['url'])])
        stops.append(dict(网站=path.stem,时间=meta['checked'],其后请求=repeats))
    minimum=min(gaps,default=None)
    if (minimum is not None and minimum<2 or max(counts.values(),default=0)>1000
            or any(r['其后请求'] for r in stops)):
        raise Blocker('原站访问记录超限、间隔不足 2 秒或停用后仍有请求')
    return dict(起点=since,按站请求=dict(sorted(selected.items())),总请求=len(all_selected),
                北京日单站最高=max(counts.values(),default=0),
                最短同站间隔=round(minimum,4) if minimum is not None else None,本轮停用=stops)


def check(day, publish=False, since=None):
    begin=now().isoformat(timespec='seconds')
    wanted=used_urls(day)
    proofs=visit_index(wanted)
    if wanted!=proofs.keys():
        raise Blocker('日更外链缺核读记录：'+', '.join(sorted(wanted-proofs.keys())))
    report=dict(核查于=begin,外链数=len(wanted),引用=proofs,本机赛果数=check_local_results(day),
                访问=request_audit(day,since))
    if publish:
        save(ROOT/'实施/证据/阶段5'/f'{day}-引用自查.json',report)
        save(local_day(day)/'日更自查.json',report)
    return report
