"""建库。每次都从原件整库重建，几秒钟的事，不会留下原件里已经删掉的旧数据。

    python3 -B 系统/导入.py

只读原件，不写原件。原件永远是：
    历史资料/*_往期转录.json        各家战绩图上的往期（自报）
    收单记录/YYYY-MM-DD.json        我们收到的当日方案（实测）
    赛果记录/YYYY-MM-DD.json        体彩逐玩法开奖
    赛果记录/完场比分/*.json        体彩完场比分（仅供比对）
    维护/末栏补判.json              末栏写法不能直接判定时的补判
"""
from 去重 import check_doc
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # 各家方案观察/
SYS = Path(__file__).resolve().parent              # 系统/
DB = SYS / "方案.db"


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


TABLES = ["basketball_records", "comparison_reports", "plan_results", "legs", "plans", "images", "match_finals", "match_results",
          "match_slots", "matches", "history_rows", "image_archives", "series", "sources", "settings"]
OVERRIDES = ROOT / "维护" / "末栏补判.json"


def build_schema(con):
    # 挂载盘不允许删文件，用 DROP 代替删库
    con.execute("PRAGMA foreign_keys = OFF")
    for t in TABLES:
        con.execute(f"DROP TABLE IF EXISTS {t}")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript((SYS / "schema.sql").read_text())


def source_id(con, name):
    con.execute("INSERT OR IGNORE INTO sources(name) VALUES(?)",(name,))
    return con.execute("SELECT id FROM sources WHERE name=?",(name,)).fetchone()[0]


def series_id(con, source, name):
    pair = (source_id(con,source), name)
    con.execute("INSERT OR IGNORE INTO series(source_id,name) VALUES(?,?)",pair)
    return con.execute("SELECT id FROM series WHERE source_id=? AND name=?",pair).fetchone()[0]


# ---------- 往期 ----------

def load_overrides():
    if not OVERRIDES.exists():
        return {}
    doc = json.loads(OVERRIDES.read_text())
    out = {}
    for x in doc.get("rows", []):
        if x.get("verdict") not in ("命中", "未中", "保本", "待判"):
            raise SystemExit(f"末栏补判.json 里 {x.get('id')} 的 verdict 只能是 命中/未中/保本/待判")
        out[x["id"]] = x
    return out


def load_history(con):
    files = sorted((ROOT / "历史资料").glob("*_往期转录.json"))
    if not files:
        return 0, 0
    overrides = load_overrides()
    used = set()
    seen = {}
    added = 0
    for path in files:
        doc = json.loads(path.read_text())
        batch = doc["batch"]
        pics = {s["id"]: s for s in doc["sources"]}
        for s in doc["sources"]:
            con.execute(
                "INSERT OR IGNORE INTO image_archives"
                "(sale_date,seq,batch,source_name,series_name,path,sha256,duplicate_of,note,period_summaries)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    path.name[:10], s["id"], batch, s["group"], s["series"],
                    s.get("path"), s.get("sha256"), s.get("duplicate_file"),
                    " / ".join(s.get("annotations") or []) or None,
                    json.dumps(s["period_summaries"], ensure_ascii=False) if s.get("period_summaries") else None,
                ),
            )
        for r in doc["rows"]:
            key = (r["group"], r["series"], r["date"], r["day_index"],
                   r["plan"] or "", r["kind"])
            if key in seen:          # 补图重复转录：首批为准
                continue
            seen[key] = batch
            sid = series_id(con, r["group"], r["series"])
            ov = overrides.get(r["id"]) or {}
            if ov:
                used.add(r["id"])
            con.execute(
                "INSERT OR REPLACE INTO history_rows"
                "(id,batch,series_id,play_date,day_index,image_row,plan,method,stake,"
                " amount,score,result_printed,kind,quality,note,sweep_grade,"
                " override_verdict,override_n,override_basis)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["id"], batch, sid, r["date"], r.get("day_index"),
                    r.get("image_row"), r.get("plan"), r.get("method"),
                    r.get("stake_printed"), r.get("amount_printed"),
                    r.get("score_printed"), r.get("result_printed"),
                    r.get("kind"), r.get("quality"), r.get("note"),
                    r.get("sweep_grade"),
                    ov.get("verdict"), ov.get("n"), ov.get("basis"),
                ),
            )
            added += 1
    missing = set(overrides) - used
    if missing:
        print(f"注意：末栏补判.json 里有 {len(missing)} 条找不到对应的往期行：{sorted(missing)[:5]}")
    return added, len(files)


# ---------- 当期 ----------

def load_current(con):
    plans = images = 0
    seen=set()
    for path in sorted((ROOT / "收单记录").glob("*.json")):
        doc = json.loads(path.read_text())
        if "plans" not in doc:
            continue                              # 补图对照文件只记图不记单
        check_doc(doc,seen)
        day = doc["date"]
        for im in doc.get("images", []):
            con.execute(
                "INSERT INTO images"
                "(sale_date,seq,source_name,series_name,path,received,published,sha256,duplicate_of)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (day, im["id"], im["group"], im["series"], im.get("path"),
                 im.get("received"), im.get("published"), im.get("sha256"), im.get("duplicate_of")),
            )
            images += 1
        for m in doc.get("matches", []):
            match_day = m.get("sale_date", day)
            con.execute(
                "INSERT OR REPLACE INTO matches"
                "(mid,sale_date,number,league,home,away,kickoff,line,url,schedule_url)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (m["mid"], match_day, m["number"][-3:], m.get("league"), m.get("home"),
                 m.get("away"), m.get("kickoff"), m.get("line"), m.get("url"),
                 m.get("schedule_url") or doc.get("schedule_url")),
            )
            con.execute("INSERT INTO match_slots VALUES(?,?,?)", (day, m["number"], m["mid"]))
        for p in doc["plans"]:
            sid = series_id(con, p["group"], p["series"])
            con.execute(
                "INSERT INTO plans"
                "(id,sale_date,series_id,received,published,evidence,raw,shown_stake,"
                " shown_amount,printed,note,image_ids,minimum_hits,shown_amount_text,shown_odds)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (p["id"], day, sid, p.get("received"), p.get("published"), p.get("received_evidence"),
                 p.get("raw"), p.get("shown_stake"), p.get("shown_amount"),
                 p.get("printed"), p.get("note"),
                 ",".join(p.get("images") or []),p.get("minimum_hits"),
                 p.get("shown_amount_text"),p.get("odds")),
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
        for r in doc.get("comparison_reports", []):
            match = con.execute("""
                SELECT p.sale_date, s.name, i.series_name
                FROM plans p JOIN series s ON s.id=p.series_id
                JOIN sources src ON src.id=s.source_id
                JOIN images i ON i.sale_date=? AND i.seq=? AND i.source_name=src.name WHERE p.id=?
                """, (day, r["image_id"], r["plan_id"])).fetchone()
            multi = {p["series"] for p in doc["plans"] if r["image_id"] in p["images"] and p["group"] == r["group"]}
            reported = next(i for i in doc["images"] if i["id"] == r["image_id"]).get("reported_series", [])
            valid_series = match and (match[2] == r["series"] or r["series"] in reported or
                (match[2] is None and len(multi) >= 2 and r["series"] in multi))
            if (not valid_series or tuple(match)[:2] != (r["date"], r["series"]) or r["date"] >= day):
                raise ValueError(f"回顾记录的原单、日期或原图不匹配 {r['id']}")
            con.execute("INSERT INTO comparison_reports VALUES(?,?,?,?,?,?,?,?,?)",
                        (r["id"], r["plan_id"], day, r["image_id"], r["plan"], r.get("stake"),
                         r.get("amount"), r.get("result_printed"), r.get("sweep_grade")))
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


def load_basketball(con):
    import hashlib
    counts = {"当日收单": 0, "历史自报": 0, "历史原帖":0}
    for f in sorted((ROOT / "篮球记录").glob("????-??-??.json")):
        d = json.loads(f.read_text())
        batch = d["batch"]
        if batch != f.stem or d["sport"] != "篮球":
            raise ValueError(f"篮球批次日期不符 {f.name}")
        if d.get("origin")=="历史原帖":
            matches={m["number"]:m for m in d["matches"]}
            for r in d["rows"]:
                im=r["image_id"]
                team=[matches[l["number"]] for l in r["legs"]]
                ko=min(m["kickoff"] for m in team)
                if (r["kind"]!="历史原帖" or r["date"]!=batch or r["series"]!="篮球"
                    or r["first_kickoff"]!=ko or r["post_elig"]!=("赛前" if r["published"]<ko else "迟到")
                    or r["images"][0]!=im or any(l["mid"]!=m["mid"] for l,m in zip(r["legs"],team))):
                    raise ValueError("篮球日期或场次不符 "+r["id"])
                for seq in r["images"]:
                    image=d["images"][seq]
                    arc=con.execute("SELECT source_name,series_name,path,sha256,published FROM images WHERE sale_date=? AND seq=?",(batch,seq)).fetchone()
                    if (not arc or tuple(arc)[:4]!=(r["group"],r["series"],image["path"],image["sha256"])
                        or (seq==im and arc[4]!=r["published"])):
                        raise ValueError("篮球原图不符 "+seq)
                view=dict(r,matches=team,image_path=d["images"][im]["path"])
                con.execute("INSERT INTO basketball_records VALUES(?,?,?,?,?,?,?)",
                     (r["id"],r["kind"],batch,r["series"],batch,im,json.dumps(view,ensure_ascii=False)))
                counts[r["kind"]]+=1
            continue
        schedule = d["schedule"]
        raw = (ROOT / schedule["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != schedule["sha256"]:
            raise ValueError(f"篮球赛程回执已变化 {f.name}")
        official = {m["matchNumStr"][-3:]: m for g in json.loads(raw)["value"]["matchInfoList"]
                    if g["businessDate"] == batch for m in g["subMatchList"]}
        matches = {m["number"]: m for m in d["matches"]}
        for n, m in matches.items():
            o = official[n]
            if (m["mid"], m["home"], m["away"], m["kickoff"], m["official_spread"], m["official_total"]) != (
                    o["matchId"], o["homeTeamAbbName"], o["awayTeamAbbName"], o["matchDate"]+" "+o["matchTime"][:5],
                    o["hdc"]["goalLine"], o["hilo"]["goalLine"]):
                raise ValueError(f"篮球赛程字段与体彩回执不符 {batch} {n}")
        for r in d["rows"]:
            kind, day, im = r["kind"], r["date"], r["image_id"]
            if "images" in d:
                image = d["images"][im]
                image_path, image_sha256 = image["path"], image["sha256"]
            else:
                image_path, image_sha256 = d["image_path"], d["image_sha256"]
            arc = con.execute("SELECT series_name,path,sha256,received FROM images WHERE sale_date=? AND seq=?",
                              (batch, im)).fetchone()
            if not arc or tuple(arc)[:3] != (r["series"], image_path, image_sha256):
                raise ValueError(f"篮球原图不符 {r['id']}")
            view = {**r, "image_path": image_path}
            if kind == "当日收单":
                team = [matches[l["number"]] for l in r["legs"]]
                ko = min(m["kickoff"] for m in team)
                if day != batch or ko != r["first_kickoff"] or r["received"] != arc[3] or r["elig"] != ("赛前" if r["received"] < ko else "迟到"):
                    raise ValueError(f"篮球收单时效不符 {r['id']}")
                view.update(matches=team, schedule=schedule)
            elif kind != "历史自报" or day >= batch:
                raise ValueError(f"篮球历史日期不符 {r['id']}")
            con.execute("INSERT INTO basketball_records VALUES(?,?,?,?,?,?,?)",
                        (r["id"],kind,day,r["series"],batch,im,json.dumps(view,ensure_ascii=False)))
            counts[kind] += 1
    return counts


SCORE = re.compile(r"\d+:\d+")


def _finals_receipts(doc):
    """读完场比分清单引用的两份体彩回执，按比赛 ID 建索引。"""
    out = {}
    for kind, src in (doc.get("sources") or {}).items():
        path = (ROOT / src["evidence"]).resolve()
        if not str(path).startswith(str((ROOT / "赛果记录").resolve())):
            raise SystemExit(f"完场比分回执位置不对：{src['evidence']}")
        res = json.loads(path.read_text())
        if res.get("success") is not True:
            raise SystemExit(f"完场比分回执不是成功返回：{src['evidence']}")
        rows = res["value"]["matchResult"] if kind == "formal" else res["value"]
        out[kind] = {str(r["matchId"]): r for r in rows}
    return out


def load_finals(con):
    """完场比分只收能跟体彩回执逐项对上的：场号、主客队、比赛结束、半全场比分。"""
    from 取完场比分 import formal_finished

    n = skipped = 0
    for path in sorted((ROOT / "赛果记录" / "完场比分").glob("????-??-??.json")):
        doc = json.loads(path.read_text())
        if doc.get("date") != path.stem:
            raise SystemExit(f"{path.name} 里的销售日对不上文件名")
        rec = _finals_receipts(doc)
        for mid, v in (doc.get("matches") or {}).items():
            m = con.execute("""
                SELECT m.* FROM match_slots sl JOIN matches m ON m.mid=sl.mid
                WHERE sl.sale_date=? AND sl.number=? AND m.mid=?
            """, (doc["date"], v["number"], int(mid))).fetchone()
            r = (rec.get(v.get("source")) or {}).get(mid)
            ok = bool(m and r and str(r.get("matchNum", "")).endswith(v["number"])
                      and m["home"] == v["home"] and m["away"] == v["away"]
                      and SCORE.fullmatch(v.get("ht") or "") and SCORE.fullmatch(v.get("ft") or "")
                      and r.get("sectionsNo1") == v["ht"] and r.get("sectionsNo999") == v["ft"])
            if ok and v["source"] == "formal":
                ok = formal_finished(r, (rec.get("live") or {}).get(mid))
            elif ok:
                ok = (r.get("matchPhaseTcName") == "比赛结束" and r.get("matchStatusName") in ("直播结束", "已完成")
                      and not r.get("cancelStatus") and not r.get("sectionsExtra") and not r.get("sectionsPenalty"))
            if not ok:
                skipped += 1
                print(f"注意：完场比分 {doc['date']} {v.get('number')}（{mid}）跟回执对不上，没有采用")
                continue
            src = doc["sources"][v["source"]]
            con.execute(
                "INSERT OR REPLACE INTO match_finals(mid,sale_date,number,ht,ft,line,source,checked,evidence)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (int(mid), doc["date"], v["number"], v["ht"], v["ft"], m["line"],
                 v["source"], src.get("checked"), src.get("evidence")))
            n += 1
    return n, skipped


def settle_current(con):
    """按赛果写当期整单判定，并标出赛前 / 迟到。可反复跑。

    仅使用对应的正式开奖。自报末栏、完场比分独立展示。
    """
    from 口径 import judge_leg, judge_plan, elig_of   # noqa: E402
    import datetime

    n = 0
    rows = con.execute("""
        SELECT p.id, p.received, p.published, p.minimum_hits, l.seq, l.main_json, l.cover_json, l.match_number,
               m.mid, m.kickoff, r.state, r.had, r.hhad, r.ttg, r.hafu, r.crs
          FROM plans p
          JOIN legs l ON l.plan_id = p.id
          LEFT JOIN match_slots sl ON sl.sale_date = p.sale_date AND sl.number = l.match_number
          LEFT JOIN matches m ON m.mid = sl.mid
          LEFT JOIN match_results r ON r.mid = m.mid
         ORDER BY p.id, l.seq
    """).fetchall()
    by_plan = {}
    for row in rows:
        official = {k: row[k.lower()] for k in ("HAD", "HHAD", "TTG", "HAFU", "CRS")
                    if row[k.lower()] not in (None, "")}
        leg = {"main": json.loads(row["main_json"] or "[]"),
               "cover": json.loads(row["cover_json"] or "[]")}
        used = {k for k, _ in leg["main"] + leg["cover"]}
        state = row["state"] or "待开奖"
        markets, basis = dict(official), "官方开奖" if official else ""
        if state == "已开奖" and (not used or not used.issubset(official)):
            state, basis = "缺少玩法", ""
        d = by_plan.setdefault(row["id"], {"vs": [], "basis": set(), "ko": [], "minimum":row["minimum_hits"],
                                           "published": row["published"], "received": row["received"]})
        d["vs"].append("待核对" if state == "缺少玩法" else judge_leg(leg, markets, state))
        if basis and state == "已开奖":
            d["basis"].add(basis)
        d["ko"].append(row["kickoff"])
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    for pid, d in by_plan.items():
        kos = [k for k in d["ko"] if k]
        con.execute(
            "INSERT OR REPLACE INTO plan_results"
            "(plan_id,verdict,leg_verdicts,basis,elig,post_elig,first_kickoff,computed_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (pid, judge_plan(d["vs"],d["minimum"]), ",".join(d["vs"]), "+".join(sorted(d["basis"])) or None,
             "历史原帖" if d["published"] else elig_of(d["received"], d["ko"]),
             elig_of(d["published"], d["ko"]) if d["published"] else None,
             min(kos) if kos and len(kos)==len(d["ko"]) else None, stamp))
        n += 1
    return n


def main():
    con = connect()
    build_schema(con)                    # --重建 已是默认，参数保留只为兼容旧习惯
    h, nf = load_history(con)
    p, i, r = load_current(con)
    b = load_basketball(con)
    fn, fs = load_finals(con)
    con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('unit','1000')")
    s = settle_current(con)
    con.commit()

    print(f"往期：{h} 行（{nf} 个转录批次）")
    print(f"当期足球：{p} 单，收到各项目原图 {i} 张，{r} 条逐玩法开奖，{fn} 场完场比分"
          + (f"（{fs} 场没对上回执）" if fs else "") + f"，已更新 {s} 单的开奖状态")
    print(f"足球来源 {con.execute('SELECT COUNT(*) FROM sources').fetchone()[0]} 家，"
          f"系列 {con.execute('SELECT COUNT(*) FROM series').fetchone()[0]} 个")
    print(f"库文件 {DB}")
    if any(b.values()):
        print(f"篮球分表：当日收单 {b['当日收单']} 单，历史自报 {b['历史自报']} 行，历史原帖 {b['历史原帖']} 条。")


if __name__ == "__main__":
    sys.path.insert(0, str(SYS))
    main()
