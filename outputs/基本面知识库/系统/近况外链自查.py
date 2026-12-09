"""提交近况页之前运行。只用本机流水、当时的 robots 规则和原始正文核对引用。"""
import argparse
import hashlib
import html
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from 阶段一取数 import ROOT, allowed, blocked_page, forbidden_domain, groups


def urlkey(url):
    return urldefrag(html.unescape(url))[0].replace('%28', '(').replace('%29', ')')


def links(page):
    # 支持 Markdown 链接、自动链接、脚注定义和行内裸链接。
    return {urlkey(u.rstrip('.,;，。；')) for u in
            re.findall(r'https?://[^\s<>\]\)"\u3000-\u303f]+', page.read_text())}


def read_json(path):
    return json.loads(path.read_text())


def visit_index(wanted):
    rules = defaultdict(list)
    bodies = defaultdict(list)
    visits = set()
    for path in (ROOT/'本机/访问流水').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            visits.add((row['url'], row['checked'], row.get('status')))
    for path in (ROOT/'实施/证据/阶段0').glob('*/本轮实测.jsonl'):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if not row.get('url') or not row.get('checked'):
                continue
            url = row['url']
            visits.add((url, row['checked'], row.get('status')))
            if not url.endswith('/robots.txt') and urlkey(url) not in wanted:
                continue
            folder = ROOT/'原始'/row['checked'][:10]/path.parent.name
            raw = list(folder.glob('*-' + row['label'])) if folder.exists() else []
            if len(raw) != 1:
                continue
            if url.endswith('/robots.txt'):
                rules[urlsplit(url).netloc].append((row, raw[0], None))
            else:
                bodies[urlkey(url)].append((row, raw[0]))
    for path in (ROOT/'快照').rglob('*.json'):
        daily_robots = path.is_relative_to(ROOT/'快照/每日') and path.name.endswith('-robots.json')
        if path.parent.name != '新闻' and not path.name.endswith('.meta.json') and not daily_robots:
            continue
        if path.name.endswith('-robots.json'):
            rec = read_json(path)
            row = rec.get('meta', {})
            if row.get('url'):
                rules[urlsplit(row['url']).netloc].append((row, path, rec))
            continue
        row = read_json(path)
        if not row.get('url') or urlkey(row['url']) not in wanted:
            continue
        raw = path.with_name(path.name.removesuffix('.meta.json')+'.html') if path.name.endswith('.meta.json') else path.with_suffix('.html')
        if path.is_relative_to(ROOT/'快照/每日') and row.get('快照'):
            raw = ROOT/row['快照']
        if raw.is_file():
            bodies[urlkey(row['url'])].append((row,raw))
    def logged(row):
        return (row['url'], row.get('checked'), row.get('status')) in visits
    result = {}
    for url in sorted(wanted):
        p = urlsplit(url)
        if forbidden_domain(url):
            continue
        for row, raw in bodies[url]:
            if row.get('status') != 200 or not logged(row):
                continue
            prior = [item for item in rules[p.netloc] if logged(item[0]) and
                     item[0]['checked'] <= row['start'] and item[0]['url'] == f'{p.scheme}://{p.netloc}/robots.txt']
            if not prior:
                continue
            rob, path, rec = max(prior, key=lambda item: item[0]['checked'])
            status = rob.get('status')
            if not isinstance(status, int) or (status != 200 and not 400 <= status < 500):
                continue
            if rec is not None and not rec.get('valid'):
                continue
            raw_rules = rec['rules'].encode() if rec is not None else path.read_bytes()
            if blocked_page(raw_rules,status) or status == 200 and re.search(br'<html|<!doctype',raw_rules,re.I):
                continue
            policy = groups(raw_rules.decode('utf-8-sig', errors='replace')) if status==200 else []
            if not allowed(p.path + ('?' + p.query if p.query else ''),policy):
                continue
            body = raw.read_bytes()
            if not body.strip() or (not body.startswith(b'%PDF-') and blocked_page(body,200)):
                continue
            result[url] = {'结论':'robots 允许、已读','robots核读':rob['checked'],'正文核读':row['checked'],
                           '正文SHA256':hashlib.sha256(body).hexdigest()}
            break
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--记录',type=Path,help='保存本机逐链接索引')
    parser.add_argument('--发布目录',type=Path,help='按网址散列分组保存逐链接核读凭据')
    args = parser.parse_args()
    pages = {p:links(p) for p in (ROOT/'数据/球队近况').glob('*.md')}
    used = set().union(*pages.values())
    verified = visit_index(used)
    if args.记录:
        args.记录.write_text(json.dumps(verified, ensure_ascii=False,indent=1)+'\n')
    if args.发布目录 and used == verified.keys():
        args.发布目录.mkdir(exist_ok=True, parents=True)
        shards = defaultdict(list)
        for url, record in sorted(verified.items()):
            group = hashlib.sha256(url.encode()).hexdigest()[0]
            shards[group].append(json.dumps({'网址':url, **record}, ensure_ascii=False))
        for group in '0123456789abcdef':
            (args.发布目录 / f'{group}.jsonl').write_text(''.join(line+'\n' for line in shards[group]))
    for path, urls in pages.items():
        for url in sorted(urls - verified.keys()):
            print(f'{path.name}\t{url}')
    print(f'{len(pages)} 页，{len(used)} 个不同外链，{len(verified)} 个有 robots 允许、已读的访问记录')
    return 0 if used == verified.keys() else 1


if __name__ == '__main__':
    raise SystemExit(main())
