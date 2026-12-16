"""API存量导入.py 的自检：完整性、配对率、五大联赛比分、抽样对原始 JSON、与导入前备份逐表 EXCEPT、各表行数。
用法：python3 系统/API存量自检.py --db 知识库.db --备份 备份.db [--统计 api-stat.json] [--行数输出 counts.json]
"""
import argparse
import collections
import json
import random
import sqlite3
import sys
from pathlib import Path

SYS = Path(__file__).resolve().parent
sys.path.insert(0, str(SYS))
ROOT = SYS.parent
RAW = ROOT / '本机/api-football/原始/存量-20261215'


def q(db, sql, *a):
    return db.execute(sql, a).fetchall()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=str(ROOT / '知识库.db'))
    ap.add_argument('--备份')
    ap.add_argument('--统计')
    ap.add_argument('--行数输出')
    ap.add_argument('--种子', type=int, default=20261216)
    a = ap.parse_args()
    db = sqlite3.connect(a.db)
    out = []
    P = out.append
    P('## 一、完整性')
    P(f'- integrity_check: {q(db, "PRAGMA integrity_check")[0][0]}')
    db.execute('PRAGMA foreign_keys=ON')
    P(f'- foreign_key_check: {q(db, "PRAGMA foreign_key_check")[:5] or "空"}')

    P('\n## 二、配对率（每个赛事×API 赛季；已完赛＝API 有全场比分）')
    P('| 赛事 | API赛季 | API清单 | API已完赛 | 配上库里已有 | 新增 | 对不上 | 未完赛 |')
    P('|---|---|---|---|---|---|---|---|')
    names = dict(q(db, 'SELECT leagueId,中文名 FROM 赛事'))
    tot = collections.Counter()
    for lg, se, n, done, ex, new, bad, nd in q(db, '''SELECT 赛事,API赛季,COUNT(*),SUM(全场比分 IS NOT NULL),
            SUM(全场比分 IS NOT NULL AND 对上方式='已有比赛'),SUM(对上方式='新增比赛'),SUM(对上方式='未对上'),
            SUM(全场比分 IS NULL) FROM API比赛对照 GROUP BY 赛事,API赛季 ORDER BY 赛事,API赛季'''):
        P(f'| {names[lg]} | {se} | {n} | {done} | {ex} | {new} | {bad} | {nd} |')
        tot.update(dict(n=n, done=done, ex=ex, new=new, bad=bad, nd=nd))
    P(f'| 合计 | | {tot["n"]} | {tot["done"]} | {tot["ex"]} | {tot["new"]} | {tot["bad"]} | {tot["nd"]} |')
    P(f'\n配上已有 /（已完赛）= {tot["ex"]}/{tot["done"]} = {tot["ex"] / tot["done"]:.1%}；已有＋新增覆盖 {(tot["ex"] + tot["new"]) / tot["done"]:.1%}')
    P(f'\n其中"宽松配对"（库里开球时间和 API 差超 2 小时，同队同赛事同比分、±36 小时、唯一）：{q(db, "SELECT COUNT(*) FROM API比赛对照 WHERE 备注 LIKE \'宽松%\'")[0][0]} 场')
    P('\n新增比赛按 赛事/库里赛季写法 的场数：')
    P('；'.join(f'{names[r[0]]} {r[1]}：{r[2]}' for r in q(db, "SELECT 赛事,赛季,COUNT(*) FROM 比赛 WHERE 比赛ID IN (SELECT 键 FROM API导入追踪 WHERE 类型='新建比赛') GROUP BY 1,2 ORDER BY 1,2")))
    P('\n对不上的已完赛场次（全部列出）：')
    for r in q(db, '''SELECT API比赛编号,赛事,API赛季,substr(开球,1,16),主队API名,客队API名,全场比分,备注 FROM API比赛对照 WHERE 对上方式='未对上' ORDER BY 赛事,开球'''):
        P(f'- {r[0]} {names[r[1]]} {r[2]} {r[3]} {r[4]} - {r[5]} {r[6]}：{r[7]}')
    if a.统计:
        mat = json.loads(Path(a.统计).read_text(encoding='utf-8'))['材料']
        miss = mat['库里有而API没有']
        P(f'\n库里有、API 配不上的比赛（只算 23 个赛事）：{len(miss)} 场；按原因：')
        for k, v in collections.Counter(m['原因'] for m in miss).items():
            P(f'- {k}：{v}')
        by = collections.Counter(m['赛事'] for m in miss)
        P(f'- 按赛事：{dict(by)}')
        P('- 样例：' + '；'.join(f'{m["赛事"]} {m["日期"]} {m["比赛ID"]}' for m in miss[:8]))
        P(f'\n库里和 API 都对上队但比分不一致：{len(mat["比分不一致"])} 场')
        for m in mat['比分不一致']:
            P(f'- {m["赛事"]} {m["日期"]} 库 {m["比赛ID"]} 库比分 {m["库"]} / API {m["api比赛"]} 比分 {m["API"]}')

    P('\n## 三、2025-26 五大联赛：库里比分 vs API 比分（逐场）')
    big = {'英超': 25, '西甲': 62, '意甲': 40, '德甲': 37, '法甲': 32}
    P('| 赛事 | 库里有比分的场数 | 配上API的场数 | 比分一致 | 比分不一致 | 没配上 |')
    P('|---|---|---|---|---|---|')
    for nm_, lid in big.items():
        rows = q(db, '''SELECT b.比赛ID,b.全场比分,a.全场比分,a.API比赛编号 FROM 比赛 b LEFT JOIN API比赛对照 a ON a.比赛ID=b.比赛ID
                        WHERE b.赛事=? AND b.赛季='2025-26' AND b.全场比分 IS NOT NULL''', lid)
        m = [r for r in rows if r[3] is not None]
        eq = sum(1 for r in m if r[1] == r[2])
        P(f'| {nm_} | {len(rows)} | {len(m)} | {eq} | {len(m) - eq} | {len(rows) - len(m)} |')
        for r in m:
            if r[1] != r[2]:
                P(f'  - 不一致 {r[0]} 库 {r[1]} API {r[2]}（{r[3]}）')
        for r in rows:
            if r[3] is None:
                P(f'  - 没配上 {r[0]} 库 {r[1]}')

    P('\n## 四、抽样 5 场对原始 JSON')
    random.seed(a.种子)
    leagues = [r[0] for r in q(db, "SELECT DISTINCT 赛事 FROM API覆盖 WHERE 有API首发场数>0 AND 有API球员逐场场数>0")]
    random.shuffle(leagues)
    picked = []
    for lg in leagues:
        rows = q(db, '''SELECT a.API比赛编号,a.比赛ID FROM API比赛对照 a JOIN 比赛统计 s ON s.比赛ID=a.比赛ID AND s.渠道='API-Football'
                        JOIN 比赛阵型 z ON z.比赛ID=a.比赛ID AND z.首发人数=11 WHERE a.赛事=? AND a.来源ID IS NOT NULL''', lg)
        if rows:
            picked.append(random.choice(rows) + (lg,))
        if len(picked) == 5:
            break
    idx = {}
    import csv
    with open(RAW / '清单.csv', encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            p = json.loads(r['参数'])
            if r['端点'] == '/fixtures' and 'ids' in p:
                for i in p['ids'].split('-'):
                    idx[int(i)] = r['文件名']
    bad = 0
    for fid, mid, lg in picked:
        j = json.loads((RAW / idx[fid]).read_text(encoding='utf-8'))
        it = next(x for x in j['响应']['response'] if x['fixture']['id'] == fid)
        home, away = it['teams']['home']['id'], it['teams']['away']['id']
        g = q(db, 'SELECT 赛季,开球日期,全场比分,半场比分 FROM 比赛 WHERE 比赛ID=?', mid)[0]
        P(f'\n### {names[lg]} {g[1]} {it["teams"]["home"]["name"]} {it["goals"]["home"]}:{it["goals"]["away"]} {it["teams"]["away"]["name"]}（API {fid}，库 {mid}）')
        sv = {t['team']['id']: {s['type']: s['value'] for s in t['statistics']} for t in it['statistics']}
        row = q(db, '''SELECT 主射门,客射门,主射正,客射正,主xG,客xG,主角球,客角球,主黄牌,客黄牌,主红牌,客红牌,主犯规,客犯规 FROM 比赛统计 WHERE 比赛ID=? AND 渠道='API-Football' ''', mid)[0]
        exp = []
        for k in ('Total Shots', 'Shots on Goal', 'expected_goals', 'Corner Kicks', 'Yellow Cards', 'Red Cards', 'Fouls'):
            for t in (home, away):
                v = sv.get(t, {}).get(k)
                exp.append(None if v is None else (float(v) if k == 'expected_goals' else int(v)))
        ok = list(row) == exp
        bad += not ok
        P(f'- 比赛统计：库 {list(row)}；原始 {exp} -> {"一致" if ok else "不一致"}')
        for t in (home, away):
            l = next(x for x in it['lineups'] if x['team']['id'] == t)
            raw_ids = [p['player']['id'] for p in l['startXI']]
            raw_sub = [p['player']['id'] for p in l['substitutes']]
            db_ids = [r[0] for r in q(db, "SELECT API球员编号 FROM 比赛首发 WHERE 比赛ID=? AND 身份='首发' AND 球队ID=(SELECT 球队ID FROM 比赛阵型 WHERE 比赛ID=? AND 主客=?) ORDER BY 序号", mid, mid, '主' if t == home else '客')]
            db_sub = [r[0] for r in q(db, "SELECT API球员编号 FROM 比赛首发 WHERE 比赛ID=? AND 身份='替补' AND 球队ID=(SELECT 球队ID FROM 比赛阵型 WHERE 比赛ID=? AND 主客=?) ORDER BY 序号", mid, mid, '主' if t == home else '客')]
            z = q(db, "SELECT 阵型,教练,首发人数,替补人数 FROM 比赛阵型 WHERE 比赛ID=? AND 主客=?", mid, '主' if t == home else '客')[0]
            ok = raw_ids == db_ids and raw_sub == db_sub and z[0] == l['formation'] and z[1] == (l['coach'] or {}).get('name')
            bad += not ok
            nm_ = [r[0] for r in q(db, "SELECT 球员 FROM 比赛首发 WHERE 比赛ID=? AND 身份='首发' AND 球队ID=(SELECT 球队ID FROM 比赛阵型 WHERE 比赛ID=? AND 主客=?) ORDER BY 序号", mid, mid, '主' if t == home else '客')]
            P(f'- 首发（{"主" if t == home else "客"}）阵型 {z[0]} 教练 {z[1]} 首发 {z[2]} 替补 {z[3]}：{"、".join(nm_[:11])} -> {"一致" if ok else "不一致"}')
        # 球员逐场：挑上场分钟最多且有射门的
        best = None
        for t in it['players']:
            for p in t['players']:
                s = p['statistics'][0]
                if (s['games'].get('minutes') or 0) > 0 and (best is None or (s['passes'].get('total') or 0) > (best[1]['passes'].get('total') or 0)):
                    best = (p['player'], s)
        pl, s = best
        r = q(db, '''SELECT 分钟,评分,射门,射正,进球,助攻,传球,关键传球,抢断,拦截,对抗,对抗赢,过人尝试,过人成功,犯规,黄牌,红牌 FROM 球员逐场数据 WHERE 比赛ID=? AND API球员编号=?''', mid, pl['id'])[0]
        rt = lambda v: None if v is None else float(v)  # noqa: E731
        exp = [s['games']['minutes'], rt(s['games']['rating']), s['shots']['total'], s['shots']['on'], s['goals']['total'], s['goals']['assists'],
               s['passes']['total'], s['passes']['key'], s['tackles']['total'], s['tackles']['interceptions'], s['duels']['total'], s['duels']['won'],
               s['dribbles']['attempts'], s['dribbles']['success'], s['fouls']['committed'], s['cards']['yellow'], s['cards']['red']]
        ok = list(r) == exp
        bad += not ok
        P(f'- 球员逐场 {pl["name"]}（{pl["id"]}）：库 {list(r)}；原始 {exp} -> {"一致" if ok else "不一致"}')
    P(f'\n抽样不一致项数：{bad}')

    if a.备份:
        P('\n## 五、与导入前备份逐表 EXCEPT（导入前就有的行一行没改）')
        db.execute('ATTACH ? AS old', (a.备份,))
        P('| 表 | 导入前行数 | 现在行数 | 备份里有、现在没有（被改/删） | 现在新增 |')
        P('|---|---|---|---|---|')
        tabs = [r[0] for r in q(db, "SELECT name FROM old.sqlite_master WHERE type='table' ORDER BY name")]
        for t in tabs:
            cols = [r[1] for r in q(db, f'PRAGMA old.table_info("{t}")')]
            if t == '球队':
                keep = [c for c in cols if c != 'API-Football编号']
                sel = ','.join(f'"{c}"' for c in keep)
                gone = q(db, f'SELECT COUNT(*) FROM (SELECT {sel} FROM old."{t}" EXCEPT SELECT {sel} FROM main."{t}")')[0][0]
                filled = q(db, 'SELECT COUNT(*) FROM old.球队 o JOIN main.球队 n ON n.球队ID=o.球队ID WHERE o."API-Football编号" IS NOT NULL AND o."API-Football编号" IS NOT n."API-Football编号"')[0][0]
                gone += filled
            else:
                gone = q(db, f'SELECT COUNT(*) FROM (SELECT * FROM old."{t}" EXCEPT SELECT * FROM main."{t}")')[0][0]
            n0 = q(db, f'SELECT COUNT(*) FROM old."{t}"')[0][0]
            n1 = q(db, f'SELECT COUNT(*) FROM main."{t}"')[0][0]
            P(f'| {t} | {n0} | {n1} | {gone} | {n1 - n0} |')
        P(f'\n球队表：只允许 "API-Football编号" 空值被填；现有 API-Football编号 非空 {q(db, "SELECT COUNT(*) FROM main.球队 WHERE \"API-Football编号\" IS NOT NULL")[0][0]} 行，其中导入前已有值 0。')
    P('\n## 六、全部表行数')
    counts = {}
    for (t,) in q(db, "SELECT name FROM main.sqlite_master WHERE type='table' ORDER BY name"):
        counts[t] = q(db, f'SELECT COUNT(*) FROM main."{t}"')[0][0]
    P(json.dumps(counts, ensure_ascii=False))
    if a.行数输出:
        Path(a.行数输出).write_text(json.dumps(counts, ensure_ascii=False, indent=1), encoding='utf-8')
    print('\n'.join(out))


if __name__ == '__main__':
    main()
