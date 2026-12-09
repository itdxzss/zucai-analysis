"""装入完整发布的日期批次。缺字段保留 NULL，来源 JSON 保留原网址和北京时间。"""
import json
from 球队名册 import ROOT
from 球队页核验 import apply_reviews

TABLES={
    '赛季赛程':'比赛标识 赛事 赛季 开球日期 开球时间 主队ID 主队 客队ID 客队 状态 全场比分 来源',
    '赛季积分榜':'球队ID 球队 赛事 赛季 分组 场 胜 平 负 进 失 净 积分 积分名次下界 积分名次上界 渠道榜 差异 原因 跨日证据 处分来源 渠道来源 比赛依据',
    '球队资料':'球队ID 中文全名 简称 城市 主场 容量 纬度 经度 资料状态 一线队人数 未具名人数 名单状态 来源 名单来源 主场来源',
    '教练':'球队ID 姓名 国籍 上任日期 前任 离任日期 状态 来源',
    '球员':'球队ID 姓名 球员页 号码 国籍 位置 中文译名 出生日期 名单组 变动 状态 来源',
    '伤停核查':'球队ID 七天场次 逐场核查 伤停条目 状态 依据',
    '伤停':'球队ID 比赛标识 球员 核对状态 情况 原因 开始日期 预计复出 各家记录',
    '球员本季数据':'球队ID 状态',
    '首发':'比赛标识 球队ID 球员 来源',
    '首发覆盖':'赛事 赛季 有效已赛 已有首发场数 覆盖率 状态'
}
NUMBERS=set('场 胜 平 负 进 失 净 积分 积分名次下界 积分名次上界 一线队人数 未具名人数 七天场次 伤停条目 有效已赛 已有首发场数 容量'.split())


def read_batch(file):
    batch=json.loads(file.read_text())
    changes=sorted(file.parent.glob('积分榜更正-*.json'))
    if changes:
        batch['赛季积分榜']=json.loads(changes[-1].read_text())
    apply_reviews(batch, file.parent.name)
    return batch


def load_snapshot(db):
    base=ROOT/'数据/存量'
    for file in sorted(base.glob('????-??-??/整理表.json')):
        batch=read_batch(file)
        if set(batch)!=set(TABLES):raise ValueError(f'{file} 缺表')
        for name,columns in TABLES.items():
            fields=columns.split()
            schema=['日期 TEXT NOT NULL']
            for field in fields:
                kind='INTEGER' if field in NUMBERS else 'REAL' if field in ('经度','纬度','覆盖率') else 'TEXT'
                ref=' REFERENCES 球队(球队ID)' if field in ('球队ID','主队ID','客队ID') else ''
                schema.append(f'"{field}" {kind}{ref}')
            db.execute(f'CREATE TABLE IF NOT EXISTS "{name}" ({",".join(schema)})')
            def values(row):
                if set(row)!=set(fields):raise ValueError(f'{name} 的列不符：{set(row)^set(fields)}')
                return [file.parent.name,*[json.dumps(row[f],ensure_ascii=False) if isinstance(row[f],(list,dict)) else row[f] for f in fields]]
            bind=','.join('?' for _ in schema)
            db.executemany(f'INSERT INTO "{name}" VALUES ({bind})',(values(row) for row in batch[name]))
