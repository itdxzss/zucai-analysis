"""校验对照表内的核定名和别名均只能指向一支球队。"""
import csv
from 球队名册 import ROOT


def check(rows):
    owners = {}
    for row in rows:
        team = row['体彩teamId']
        for field in ('中文全名', '简称', '球探名字', '球探别名', 'football-data名字',
                      'football-data别名', 'Sportsmole名字', 'API-Football名字'):
            for name in filter(None, row[field].split('；')):
                key = name.strip().casefold()
                if owners.setdefault(key, team) != team:
                    raise ValueError(f'{name} 同时指向 {owners[key]}、{team}')
    return owners


if __name__ == '__main__':
    with (ROOT/'数据/球队对照表.csv').open(newline='') as f:
        print(f'{len(check(csv.DictReader(f)))} 个不同名字，归属唯一。')
