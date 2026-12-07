"""建库 / 重建库。

    python3 -B 系统/导入.py            # 建库（已存在则原地更新）
    python3 -B 系统/导入.py --重建     # 删库重来

只读原件，不写原件。原件永远是：
    历史资料/*_往期转录.json
    收单记录/*.json
    赛果记录/*.json
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # 各家方案观察/
SYS = Path(__file__).resolve().parent              # 系统/
# 默认库就在本目录。环境变量 FANGAN_DB 可指到别处（只在库文件所在盘写不了时才需要）。
DB = Path(os.environ.get("FANGAN_DB") or os.environ.get("方案库") or (SYS / "方案.db"))


def connect():
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        con.execute("PRAGMA journal_mode = DELETE")
    except sqlite3.OperationalError:
        # 某些挂载盘不支持 SQLite 的文件锁，只能关日志。此时代价是没有回滚
        # 保护，库随时可由三处原件重建：python3 系统/导入.py --重建
        con.execute("PRAGMA journal_mode = OFF")
        con.execute("PRAGMA synchronous = OFF")
    return con


TABLES = ["plan_results", "legs", "plans", "images", "match_results", "matches",
          "history_rows", "image_archives", "series", "sources", "settings"]


def build_schema(con, rebuild=False):
    if rebuild:                      # 挂载盘不允许删文件，用 DROP 代替删库
        for t in TABLES:
            con.execute(f"DROP TABLE IF EXISTS {t}")
    con.executescript((SYS / "schema.sql").read_text())


def source_id(con, name, cache={}):
    if name in cache:
        return cache[name]
    row = con.execute("SELECT id FROM sources WHERE name=?", (name,)).fetchone()
    if row:
        cache[name] = row["id"]
        return row["id"]
    cur = con.execute("INSERT INTO sources(name) VALUES(?)", (name,))
    cache[name] = cur.lastrowid
    return cache[name]


def series_id(con, source, name, cache={}):
    if name in cache:
        return cache[name]
    row = con.execute("SELECT id FROM series WHERE name=?", (name,)).fetchone()
    if row:
        cache[name] = row["id"]
        return row["id"]
    cur = con.execute(
        "INSERT INTO series(source_id,name) VALUES(?,?)",
        (source_id(con, source), name),
    )
    cache[name] = cur.lastrowid
    return cache[name]


# ---------- 往期 ----------

def load_history(con):
    files = sorted((ROOT / "历史资料").glob("*_往期转录.json"))
    if not files:
        raise SystemExit("找不到 历史资料/*_往期转录.json")
    seen = {}
    added = 0
    for path in files:
        doc = json.loads(path.read_text())
        batch = doc["batch"]
        pics = {s["id"]: s for s in doc["sources"]}
        for s in doc["sources"]:
            con.execute(
                "INSERT OR IGNORE INTO image_archives"
                "(sale_date,seq,batch,source_name,series_name,path,sha256,duplicate_of,note)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    path.name[:10], s["id"], batch, s["group"], s["series"],
                    s.get("path"), s.get("sha256"), s.get("duplicate_file"),
                    " / ".join(s.get("annotations") or []) or None,
                ),
            )
        for r in doc["rows"]:
            key = (r["group"], r["series"], r["date"], r["day_index"],
                   r["plan"] or "", r["kind"])
            if key in seen:          # 补图重复转录：首批为准
                continue
            seen[key] = batch
            sid = series_id(con, r["group"], r["series"])
            con.execute(
                "INSERT OR REPLACE INTO history_rows"
                "(id,batch,series_id,play_date,day_index,image_row,plan,method,stake,"
                " amount,score,result_printed,kind,quality,note,sweep_grade)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["id"], batch, sid, r["date"], r.get("day_index"),
                    r.get("image_row"), r.get("plan"), r.get("method"),
                    r.get("stake_printed"), r.get("amount_printed"),
                    r.get("score_printed"), r.get("result_printed"),
                    r.get("kind"), r.get("quality"), r.get("note"),
                    r.get("sweep_grade"),
                ),
            )
            added += 1
    return added, len(files)


# ---------- 当期 ----------

def load_current(con):
    plans = images = 0
    for path in sorted((ROOT / "收单记录").glob("*.json")):
        doc = json.loads(path.read_text())
        if "plans" not in doc:
            continue                              # 补图对照文件只记图不记单
        day = doc["date"]
        for im in doc.get("images", []):
            con.execute(
                "INSERT OR IGNORE INTO images"
                "(sale_date,seq,source_name,series_name,path,received,sha256,duplicate_of)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (day, im["id"], im["group"], im["series"], im.get("path"),
                 im.get("received"), im.get("sha256"), im.get("duplicate_of")),
            )
            images += 1
        for m in doc.get("matches", []):
            con.execute(
                "INSERT OR REPLACE INTO matches"
                "(mid,sale_date,number,league,home,away,kickoff,line,url,schedule_url)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (m["mid"], day, m["number"], m.get("league"), m.get("home"),
                 m.get("away"), m.get("kickoff"), m.get("line"), m.get("url"),
                 doc.get("schedule_url")),
            )
        for p in doc["plans"]:
            sid = series_id(con, p["group"], p["series"])
            con.execute(
                "INSERT OR REPLACE INTO plans"
                "(id,sale_date,series_id,received,evidence,raw,shown_stake,"
                " shown_amount,printed,note,image_ids)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (p["id"], day, sid, p.get("received"), p.get("received_evidence"),
                 p.get("raw"), p.get("shown_stake"), p.get("shown_amount"),
                 p.get("printed"), p.get("note"),
                 ",".join(p.get("images") or [])),
            )
            con.execute("DELETE FROM legs WHERE plan_id=?", (p["id"],))
            for i, leg in enumerate(p["legs"], 1):
                con.execute(
                    "INSERT INTO legs(plan_id,seq,match_number,selection,main_json,"
                    " cover_json,cover_text) VALUES(?,?,?,?,?,?,?)",
                    (p["id"], i, leg["number"], leg.get("selection"),
                     json.dumps(leg.get("main") or [], ensure_ascii=False),
                     json.dumps(leg.get("cover") or [], ensure_ascii=False),
                     leg.get("cover_text")),
                )
            plans += 1
    results = 0
    for path in sorted((ROOT / "赛果记录").glob("*.json")):
        doc = json.loads(path.read_text())
        for mid, res in (doc.get("results") or {}).items():
            mk = res.get("markets") or {}
            con.execute(
                "INSERT OR REPLACE INTO match_results"
                "(mid,state,ft,ht,had,hhad,ttg,hafu,crs,checked,evidence)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (int(mid), res.get("state"), res.get("ft"), res.get("ht"),
                 mk.get("HAD"), mk.get("HHAD"), mk.get("TTG"), mk.get("HAFU"),
                 mk.get("CRS"), res.get("checked"), res.get("evidence")),
            )
            results += 1
    return plans, images, results


def settle_current(con):
    """按官方赛果写当期整单判定。可反复跑。"""
    from 口径 import judge_leg, judge_plan          # noqa: E402
    import datetime

    n = 0
    rows = con.execute("""
        SELECT p.id, l.seq, l.main_json, l.cover_json, l.match_number,
               m.number AS num, r.state, r.had, r.hhad, r.ttg, r.hafu, r.crs
          FROM plans p
          JOIN legs l ON l.plan_id = p.id
          LEFT JOIN matches m ON m.sale_date = p.sale_date AND m.number = l.match_number
          LEFT JOIN match_results r ON r.mid = m.mid
         ORDER BY p.id, l.seq
    """).fetchall()
    by_plan = {}
    for row in rows:
        markets = {"HAD": row["had"], "HHAD": row["hhad"], "TTG": row["ttg"],
                   "HAFU": row["hafu"], "CRS": row["crs"]}
        leg = {"main": json.loads(row["main_json"] or "[]"),
               "cover": json.loads(row["cover_json"] or "[]")}
        by_plan.setdefault(row["id"], []).append(
            judge_leg(leg, markets, row["state"] or "待开奖"))
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    for pid, vs in by_plan.items():
        con.execute(
            "INSERT OR REPLACE INTO plan_results"
            "(plan_id,verdict,leg_verdicts,basis,computed_at) VALUES(?,?,?,?,?)",
            (pid, judge_plan(vs), ",".join(vs), "官方赛果", stamp))
        n += 1
    return n


def main():
    rebuild = "--重建" in sys.argv
    con = connect()
    build_schema(con, rebuild=rebuild)
    h, nf = load_history(con)
    p, i, r = load_current(con)
    con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('unit','1000')")
    s = settle_current(con)
    con.commit()

    print(f"往期：{h} 行（{nf} 个转录批次）")
    print(f"当期：{p} 单，{i} 张原图，{r} 条官方赛果，{s} 单已判")
    print(f"来源 {con.execute('SELECT COUNT(*) FROM sources').fetchone()[0]} 家，"
          f"系列 {con.execute('SELECT COUNT(*) FROM series').fetchone()[0]} 个")
    print(f"库文件 {DB}")


if __name__ == "__main__":
    sys.path.insert(0, str(SYS))
    main()
