"""阶段 5 的持久化、来源核对和按站点限速。"""
import fcntl
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

SYSTEM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYSTEM))
from 阶段一取数 import ROOT, allowed, blocked_page, dump, forbidden_domain, groups, http, now, snapshot
from 时间 import iso_time  # noqa: F401  解析 ISO 时间都用它（D-032）

LOCAL = ROOT / '本机/每日'
ARCHIVE = ROOT / '快照/每日'
LEDGER = ROOT / '本机/访问流水'
SPORT = 'https://webapi.sporttery.cn'
TITAN = 'https://bf.titan007.com'
MOLE = 'https://www.sportsmole.co.uk'
SPORT_LIST = '/gateway/jc/football/getMatchCalculatorV1.qry?poolCode=hhad,had&channel=c'
SPORT_RESULT = '/gateway/uniform/football/getUniformMatchResultV1.qry?'
CHANNELS = {urlsplit(u).hostname: n for u, n in ((SPORT, '体彩官网'), (TITAN, '球探'), (MOLE, 'Sportsmole'))}
DENIED = {'cityam.com', 'dongqiudi.com', 'dongdianqiu.com', 'cindy.cat',
          'arietiform.com', 'xiaohongdan.com', '256newsroom.com', 'football-mania.com'}
GATE = re.compile(r'(?:log in|sign in|subscribe|register) to (?:read|continue)(?: reading)? (?:the |this |full )?article|'
                  r'connectez-vous pour lire la suite|abonnez-vous pour lire la suite|'
                  r'inscríbete para seguir leyendo|regístrate para seguir leyendo|'
                  r'prenumerera eller logga in för att läsa|inloggen om het hele artikel', re.I)
REPRINT = re.compile(r'(?:转载自|原文来自|消息来源)\s*[:：]?\s*懂球帝|'
                     r'(?:originally published by|republished from|adapted from|source\s*:|'
                     r'according to|as (?:first )?reported by)\s*(?:the )?'
                     r'(?:BBC Sport|ESPN|Transfermarkt|Sofascore|The Guardian)\b', re.I)


class Unavailable(RuntimeError):
    pass


class Blocker(RuntimeError):
    """会影响结果对错，须执行任务书 1.3。"""


def read(path):
    return json.loads(path.read_bytes())


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save(path, obj):
    replace(path, dump(obj) + b'\n')


def batch_name():
    return now().strftime('%Y%m%d-%H%M%S-%f')


def local_day(day):
    return LOCAL / str(day)


def lines(path):
    if path.is_file():
        with path.open() as handle:
            for line in handle:
                if line.endswith('\n'):
                    yield json.loads(line)


def family(host):
    p = host.lower().strip('.').split('.')
    count = 3 if len(p) > 2 and '.'.join(p[-2:]) in {'co.uk', 'com.br', 'com.au', 'co.jp', 'co.kr', 'com.sa', 'com.tr'} else 2
    return '.'.join(p[-count:])


def family_of(url):
    return family(urlsplit(url).hostname or '')


def visible(raw):
    text = raw.decode('utf-8', errors='replace')
    text = re.sub(r'<(script|style)\b[^>]*>.*?</\1\s*>|<!--.*?-->', ' ', text, flags=re.I | re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', text)).split())


def old_blocks():
    result = set()
    for path in (ROOT / '快照/球队近况').glob('*/新闻/*'):
        if path.name.endswith(('-blocked.json', '-拦截.json')):
            p = read(path)
            url = p.get('url') or p.get('meta', {}).get('url')
            if url:
                result.add(family_of(url))
    return result


class Client:
    def __init__(self, folder):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.index = {}
        for file in LEDGER.glob('*.jsonl'):
            first = next(lines(file), None)
            if first:
                self.index.setdefault(family_of(first['url']), set()).add(file)
        self.stopped = old_blocks()
        self.rules = {}
        self.counts = Counter()
        self.gaps = set()

    def logs(self, site):
        return (row for path in self.index.get(site, ()) for row in lines(path))

    def _request(self, site, host, url, delay):
        log_file = LEDGER / (CHANNELS.get(host, host) + '.jsonl')
        # Other processes can add a new hostname in this family after Client creation.
        self.index.setdefault(site, set()).add(log_file)
        for file in LEDGER.glob('*.jsonl'):
            if file in self.index[site]:
                continue
            first = next(lines(file), None)
            if first and family_of(first['url']) == site:
                self.index[site].add(file)
        rows = list(self.logs(site))
        day = now().date().isoformat()
        if sum(r['start'].startswith(day) for r in rows) >= 1000:
            raise Unavailable('已达同站北京时间当日 1,000 次')
        last = max((r['ended'] for r in rows), default=0)
        time.sleep(max(0, last + delay - time.time()))
        self.counts[site] += 1
        try:
            meta, raw = http(CHANNELS.get(host, host), url)
        except OSError as exc:
            raise Unavailable('连接失败：' + str(exc)) from exc
        if meta['status'] in (401,403,429,503,567) or (
                not raw.startswith(b'%PDF-') and (blocked_page(raw, meta['status']) or GATE.search(visible(raw)))):
            self._stop(site, meta, '被拦，不绕')
            raise Unavailable(f"被拦，不绕（HTTP {meta['status']}）")
        return meta, raw

    def _stop(self, site, meta, reason):
        self.stopped.add(site)
        flag = LEDGER / '每日停用' / (site + '.json')
        if not flag.exists():
            snapshot(flag, dump(dict(meta=meta, 原因=reason)))

    def fetch(self, url, suffix='html', redirect=False):
        url = urldefrag(url)[0]
        p = urlsplit(url)
        host = p.hostname
        site = family_of(url)
        if (p.scheme != 'https' or not host or p.netloc != host or '.' not in host or forbidden_domain(url)
                or site in DENIED or re.search(r'(^|\.)(?:mirror|translate|staging|backend|origin|proxy)(\.|$)',host)):
            raise Unavailable('决策已停用或不是原站 HTTPS 地址')
        lock = LEDGER / '每日锁' / (site + '.lock')
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open('a') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                meta, raw = self._fetch_locked(site, host, url, suffix)
            except Unavailable as exc:
                self.gaps.add((site, str(exc)))
                raise
        if redirect and meta['status'] in (301,302,303,307,308) and meta.get('location'):
            target = urljoin(url,meta['location'])
            if target != url and family_of(target) == site:
                return self.fetch(target,suffix)
        return meta, raw

    def _fetch_locked(self, site, host, url, suffix):
        if site in self.stopped or (LEDGER/'每日停用'/(site+'.json')).exists():
            raise Unavailable('此前被拦或原站受限，已停用')
        period = (host,now().date())
        if period not in self.rules:
            rob_url = 'https://' + host + '/robots.txt'
            try:
                r, data = self._request(site,host,rob_url,2.1)
                status = r['status']
                usable = 400 <= status < 500 or status == 200 and not re.search(br'<html|<!doctype',data,re.I)
                rules = data.decode('utf-8-sig',errors='replace') if status == 200 and usable else ''
                path = self.folder / f'{host}-{batch_name()}-robots.json'
                snapshot(path,dump(dict(meta=r,valid=usable,rules=rules)))
            except Unavailable:
                self.rules[period] = None
                raise
            self.rules[period] = groups(rules) if usable else None
        policy = self.rules[period]
        if policy is None:
            raise Unavailable('robots.txt 无法核读')
        p = urlsplit(url)
        if not allowed(p.path + ('?' + p.query if p.query else ''),policy):
            raise Unavailable('AI 不可访问（robots.txt）')
        delay = max([2.1]+[float(v) for g in policy for k,v in g if k=='crawl-delay' and re.fullmatch(r'\d+(?:\.\d+)?',v)])
        if delay > 60:
            raise Unavailable('robots.txt 要求的间隔超过 60 秒')
        meta, raw = self._request(site,host,url,delay)
        if meta['status'] == 200:
            if suffix == 'html':
                text = visible(raw)
                canon = re.search(br'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)',raw,re.I)
                origin = family_of(canon[1].decode(errors='replace')) if canon else site
                if REPRINT.search(text) or (origin != site and (origin in self.stopped or origin in DENIED)):
                    self._stop(site,meta,'转载受限原站')
                    raise Unavailable('转载受限原站')
            blob = self.folder / (batch_name()+'-'+hashlib.sha256(url.encode()).hexdigest()[:12]+'.'+suffix)
            meta = dict(meta,快照=str(blob.relative_to(ROOT)))
            snapshot(blob,raw)
            snapshot(blob.with_suffix('.meta.json'),dump(meta))
        else:
            self.gaps.add((site,'HTTP '+str(meta['status'])))
        return meta, raw

    def required(self, url, suffix='json'):
        try:
            meta, raw = self.fetch(url,suffix)
            if meta['status'] != 200:
                raise Unavailable(f"HTTP {meta['status']}")
            val = json.loads(raw)
            if val.get('success') is not True:
                raise Unavailable('业务返回失败')
            return meta,val['value']
        except (Unavailable,KeyError,ValueError,TypeError) as exc:
            raise Blocker(str(exc)) from exc


def read_quota(path):
    """只提取 Codex 状态事件的周计数，避免读出余额、提示或凭据。"""
    status = None
    with path.open('rb') as f:
        f.seek(max(0,path.stat().st_size-8_000_000))
        if f.tell():
            f.readline()
        for line in f:
            if b'"type":"token_count"' not in line or not line.endswith(b'\n'):
                continue
            event = json.loads(line)
            p = event.get('payload',{})
            if p.get('type') != 'token_count':
                continue
            limits = p.get('rate_limits') or {}
            weekly = next((v for v in (limits.get('primary'),limits.get('secondary'))
                           if v and v.get('window_minutes')==10080),None)
            info = p.get('info') or {}
            if weekly:
                status = dict(采样=event.get('timestamp'),周额度已用=weekly['used_percent'],
                              重置=weekly['resets_at'],令牌=info.get('total_token_usage'))
    return status
