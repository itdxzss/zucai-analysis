"""按日期、球队和来源应用身份核验。原始快照和已发布整理表保持可追溯。"""
import csv
import hashlib
import json
import re
from urllib.parse import urlsplit
from collections import Counter
from 球队名册 import ROOT
from 存量伤停 import injury_record

MISSING = '缺：球队页身份未核实，等 3B'
WRONG = '缺：已按球队身份更正作废，等 3B'


def read_reviews(day):
    reviews = {}
    for path in sorted((ROOT/'数据/球队页核验').glob(f'{day}-*.csv')):
        with path.open() as f:
            for row in csv.DictReader(f):
                key = (row['球队ID'], row['来源网址'], row['获取时间'])
                if row['结论'] not in ('通过', '错队作废', '缺') or not row['依据'].strip():
                    raise ValueError(f'{path}: {key} 缺核验结论或依据')
                if key in reviews:
                    raise ValueError(f'{path}: {key} 有重复核验记录')
                folder = ROOT/'快照/存量'/day/'Sportsmole'
                if row['来源网址'].endswith('/squad.html'):
                    folder = folder/'名单'
                page = folder/(row['球队ID']+'.html')
                if page.exists():
                    meta = json.loads(page.with_suffix('.meta.json').read_text())
                    if (meta['url'], meta['checked']) == key[1:] and hashlib.sha256(page.read_bytes()).hexdigest() != row['SHA256']:
                        raise ValueError(f'{page} 与核验的快照指纹不一致')
                reviews[key] = row
    return reviews


def apply_reviews(batch, day):
    reviews = read_reviews(day)
    def rejection(tid, src):
        if not src or src.get('channel') != 'Sportsmole':
            return None
        url = src['url']
        # 使用球队资料页的记录才受本项更正影响；独立赛前稿和联赛公告另有来源。
        if not re.fullmatch(r'/football/[^/]+/(?:squad\.html)?', urlsplit(url).path):
            return None
        key = (tid, url, src['checked'])
        row = reviews.get(key)
        if row is None:
            return MISSING
        if row['结论'] == '错队作废':
            return WRONG
        if row['结论'] == '缺':
            return MISSING
        return None

    for row in batch['球队资料']:
        tid = row['球队ID']
        gap = rejection(tid, row['名单来源'])
        if gap:
            row.update(一线队人数=None, 未具名人数=None, 名单来源=None, 名单状态=gap)
        if rejection(tid, row['主场来源']):
            row.update(主场=None, 主场来源=None)
    for row in batch['教练']:
        gap = rejection(row['球队ID'], row['来源'])
        if gap:
            row.update(姓名=None, 国籍=None, 上任日期=None, 前任=None, 离任日期=None, 状态=gap, 来源=None)
    batch['球员'] = [r for r in batch['球员'] if not rejection(r['球队ID'], r['来源'])]
    injuries = []
    for row in batch['伤停']:
        tid = row['球队ID']
        kept = [r for r in row['各家记录'] if not rejection(tid, r['来源'])]
        if len(kept) == len(row['各家记录']):
            injuries.append(row)
        elif kept:
            injuries.append(injury_record(tid, row['比赛标识'], kept))
    batch['伤停'] = injuries
    counts = Counter(r['球队ID'] for r in injuries)
    for row in batch['伤停核查']:
        tid = row['球队ID']
        for game in row['逐场核查']:
            game['检查来源'] = [s for s in game['检查来源'] if not rejection(tid, s)]
        if row['伤停条目'] != counts[tid]:
            row.update(伤停条目=counts[tid], 状态='见逐人记录' if counts[tid] else MISSING)
