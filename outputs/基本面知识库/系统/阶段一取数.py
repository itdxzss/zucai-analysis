"""阶段 1 的公开数据读取。依次运行 sport、titan 或用 fetch() 读 Sportsmole 队表。"""
import argparse
import calendar
import fcntl
import html
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlencode, urlsplit, urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo('Asia/Shanghai')
FIRST = date(2025, 12, 1)
SITES = {'体彩官网': 'https://webapi.sporttery.cn', '球探': 'https://bf.titan007.com',
         'Sportsmole': 'https://www.sportsmole.co.uk'}
REQUIRED = ('matchId matchDate matchNumStr leagueId leagueName leagueNameAbbr homeTeamId '
            'allHomeTeam awayTeamId allAwayTeam h d a goalLine sectionsNo1 sectionsNo999 '
            'winFlag matchResultStatus bettingSingle').split()
OPTIONAL = 'homeTeam awayTeam homeTeamAbbEnName awayTeamAbbEnName'.split()
AGENTS = {'chatgpt-user', 'claude-web', 'claude-user'}
# D-003、D-017 明确停用的域名，含子域名；本机历史快照不能重新成为引用。
FORBIDDEN_DOMAINS = ('football-data.co.uk', 'cityam.com', '20minutes.fr', 'arietiform.com', 'cindy.cat')


def forbidden_domain(url):
    parts = urlsplit(url)
    domain = (parts.hostname or '').lower().rstrip('.')
    # 检索偶尔返回包装了另一个网址的中转页。只向原站请求。
    target = unquote(unquote(parts.path + '?' + parts.query))
    if re.search(r'(?:^|[/=?&])aHR0cH(?:M6|ov)', target):
        return True
    if re.search(r'(?i)(?:^|[/=])https?(?::?/{1,2})[a-z0-9.-]+\.[a-z]{2,}', target):
        return True
    return any(domain == site or domain.endswith('.' + site) for site in FORBIDDEN_DOMAINS)


RULES = {}
BLOCKED_SITES = set()


def now():
    return datetime.now(ZONE)


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=1).encode()


def snapshot(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.link(f.name, path)
        finally:
            os.unlink(f.name)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http(site, url):
    if forbidden_domain(url):
        raise ValueError('决策已停用该站')
    directory = ROOT/'本机/访问流水'
    directory.mkdir(parents=True, exist_ok=True)
    headers = json.loads((ROOT/'系统/渠道实测配置.json').read_text())
    if site == '体彩官网':
        headers = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://www.sporttery.cn/'}
    with (directory/(site+'.jsonl')).open('a+') as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        log.seek(0)
        today = now().date().isoformat()
        entries = [json.loads(line) for line in log if line.strip()]
        if sum(entry['checked'].startswith(today) for entry in entries) >= 1000:
            raise RuntimeError('已达同站当日 1,000 次')
        if entries:
            delay = 1.1 if site == '体彩官网' else 2.1
            time.sleep(max(0, delay + entries[-1]['ended'] - time.time()))
        meta = {'channel': site, 'url': url, 'start': now().isoformat(timespec='milliseconds')}
        try:
            try:
                resp = build_opener(NoRedirect).open(Request(url, headers=headers), timeout=30)
            except HTTPError as exc:
                resp = exc
            with resp:
                meta['status'] = resp.status
                if resp.headers.get('Location'):
                    meta['location'] = resp.headers['Location']
                data = resp.read()
        except OSError as exc:
            meta['error'] = str(exc)
            raise
        finally:
            meta.update(checked=now().isoformat(timespec='seconds'), ended=time.time())
            log.write(json.dumps(meta, ensure_ascii=False)+'\n')
    return meta, data


def groups(content):
    result, agents, directives = [], [], []
    for line in content.splitlines():
        key, _, value = line.partition('#')[0].partition(':')
        key, value = key.strip().lower(), value.strip()
        if key == 'user-agent':
            if directives:
                result.append((agents, directives))
                agents, directives = [], []
            agents.append(value.lower())
        elif key in ('allow','disallow','crawl-delay') and agents:
            directives.append((key, value))
    result.append((agents, directives))
    specified = {agent for agents, _ in result for agent in agents}
    applicable = {agent if agent in specified else '*' for agent in AGENTS}
    return [[rule for group, rules in result if agent in group for rule in rules]
            for agent in sorted(applicable)]


def allowed(path, rules):
    for group in rules:
        hits = []
        for key, value in group:
            if key not in ('allow', 'disallow') or not value:
                continue
            pattern = re.escape(value.rstrip('$')).replace(r'\*', '.*')
            if re.match(pattern + ('$' if value.endswith('$') else ''), path):
                hits.append((len(value.replace('*','').rstrip('$')), key == 'allow'))
        if hits and not max(hits)[1]:
            return False
    return True


def blocked_page(data, status=None):
    """先识别拦截，连同 HTTP 200 的校验正文一起排除。"""
    if status in (401, 403, 429, 503, 567):
        return True
    if re.search(br'window\._cf_chl_opt|/cdn-cgi/challenge-platform', data, re.I):
        return True
    # 排除页面脚本、样式以及属性中的登录组件名，检查可见标题与正文。
    visible = re.sub(br'<(script|style)\b[^>]*>.*?</\1\s*>|<!--.*?-->', b' ', data, flags=re.I | re.S)
    visible = re.sub(br'<[^>]+>', b' ', visible)
    words = ' '.join(html.unescape(visible.decode('utf-8', errors='replace')).casefold().split())
    if re.search(r'just a moment|not a (?:bot|robot)|attention required|access denied|'
                 r'captcha|verify (?:that )?you (?:are|are a) human|checking your browser|'
                 r'human verification|人机(?:校验|验证)|人機(?:校驗|驗證)|验证码|驗證碼', words):
        return True
    if any(word.encode('gb18030') in visible for word in ('人机校验','人机验证','验证码')):
        return True
    return bool(re.search(br'<title[^>]*>\s*(?:log in|sign in)', data, re.I))


def fetch(site, path):
    if not path.startswith('/') or path.startswith('//') or (site == '球探' and '?' in path):
        raise ValueError(path)
    if site in BLOCKED_SITES:
        raise RuntimeError(f'{site} 被拦，本轮已停用')

    def checked_request(url):
        meta, data = http(site, url)
        if blocked_page(data, meta['status']):
            BLOCKED_SITES.add(site)
            raise RuntimeError(f"{site} 被拦 {meta['status']}，本轮停用")
        return meta, data

    if site not in RULES:
        meta, data = checked_request(SITES[site]+'/robots.txt')
        if meta['status'] in (404, 410):
            RULES[site] = []
        elif meta['status'] == 200 and not re.search(br'<html|<!doctype|challenge-platform', data, re.I):
            RULES[site] = groups(data.decode('utf-8-sig'))
        else:
            raise RuntimeError(f"robots.txt 无法读取或被拦 {meta['status']}")
    if not allowed(path, RULES[site]):
        raise RuntimeError(f'AI 不可访问 {path}')
    meta, data = checked_request(SITES[site]+path)
    if site=='Sportsmole' and meta['status'] in (301,308) and meta.get('location'):
        moved = urlsplit(urljoin(meta['url'],meta['location']))
        if (moved.scheme=='https' and moved.netloc==urlsplit(SITES[site]).netloc
                and not moved.query and moved.path.lower()==path.lower()
                and moved.path!=path and allowed(moved.path,RULES[site])):
            meta, data = checked_request(SITES[site]+moved.path)
    if meta['status'] != 200:
        raise RuntimeError(f"未取得公开数据 {meta['status']} {path}")
    return meta, data


def sport(day):
    start, last = FIRST, day - timedelta(days=1)
    while start <= last:
        end = min(start.replace(day=calendar.monthrange(start.year, start.month)[1]), last)
        out = ROOT/'快照/体彩赛果'/str(day)/(start.strftime('%Y-%m')+'.json')
        if not out.exists():
            records, sources, seen = [], [], set()
            number, pages, total = 1, 1, None
            while number <= pages:
                params = dict(matchBeginDate=start, matchEndDate=end, leagueId='', pageSize=100,
                              pageNo=number, isFix=0, matchPage=1, pcOrWap=1)
                path = '/gateway/uniform/football/getUniformMatchResultV1.qry?' + urlencode(params)
                meta, data = fetch('体彩官网', path)
                doc = json.loads(data)
                if doc.get('success') is not True:
                    raise ValueError('体彩业务返回失败')
                v = doc['value']
                if v['pageNo'] != number or (total is not None and v['total'] != total):
                    raise ValueError('体彩分页不一致')
                pages, total = v['pages'], v['total']
                sources.append(meta)
                for r in v['matchResult']:
                    if not str(start) <= r['matchDate'] <= str(end) or r['matchId'] in seen:
                        raise ValueError(f'日期或页间重复异常 {r["matchId"]}')
                    seen.add(r['matchId'])
                    rec = {k:r[k] for k in REQUIRED}
                    rec.update({k:r[k] for k in OPTIONAL if k in r})
                    records.append(dict(rec, sourcePage=number))
                number += 1
            if len(records) != total:
                raise ValueError(f'体彩月总数不符 {len(records)} / {total}')
            snapshot(out, dump(dict(pages=sources, matchResult=records)))
            print(start, len(records), len(sources), flush=True)
        start = end + timedelta(days=1)


def titan(day):
    directory = ROOT/'快照/球探日历'/str(day)
    curr = FIRST
    while curr < day:
        name = curr.strftime('Over_%Y%m%d.htm')
        out = directory/name
        if not out.exists():
            meta, data = fetch('球探', '/football/'+name)
            html = data.decode('gb18030', errors='replace')
            title = re.search(r'<title[^>]*>(.*?)</title>', html, re.S|re.I)
            if not title or curr.strftime('%Y年%m月%d日') not in title[1] or '完场比分' not in title[1]:
                raise ValueError(f'日历内容未通过核实 {curr} {title[1] if title else ""}')
            snapshot(out, data)
            if curr.day in (1, 15):
                print(curr, meta['checked'], len(data), flush=True)
        curr += timedelta(days=1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', choices=['sport','titan'])
    args = parser.parse_args()
    (sport if args.source == 'sport' else titan)(now().date())
