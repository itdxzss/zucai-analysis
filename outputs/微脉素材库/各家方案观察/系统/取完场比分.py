"""抓体彩完场比分。逐玩法正式开奖往往要等很久，完场比分先拿来判。

    python3 -B 系统/取完场比分.py                  # 所有还有场次没正式开奖的销售日
    python3 -B 系统/取完场比分.py 2026-12-06       # 指定销售日
    python3 -B 系统/取完场比分.py 2026-12-06 --回执 赛果记录/完场回执/2026-12-06/体彩赛果列表-xxx.json 赛果记录/完场回执/2026-12-06/体彩完场比分-xxx.json
                                                   # 不联网，用已保存的两份回执重建清单

体彩接口要在国内网络下访问（海外会返回 567）。
原始回执存到 赛果记录/完场回执/销售日/，清单写到 赛果记录/完场比分/销售日.json，
清单的格式与校验跟 导入.py 的 load_finals() 一致：只收比赛结束、主客队和场号都对得上的。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Asia/Shanghai")
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.sporttery.cn/"}
FORMAL = ("https://webapi.sporttery.cn/gateway/uniform/football/getUniformMatchResultV1.qry?"
          "matchBeginDate={b}&matchEndDate={e}&leagueId=&pageSize=100&pageNo={p}&isFix=0&matchPage=1&pcOrWap=1")
LIVE = ("https://webapi.sporttery.cn/gateway/uniform/fb/getMatchLiveV1.qry?"
        "matchIds={ids}&eventTc=goals%2Cpenalty_shootout&method=live")
SCORE = re.compile(r"\d+:\d+")


def formal_finished(f, live):
    """赛果列表已完场。若没有派彩状态，须由比分直播交叉确认。"""
    if str(f.get("matchResultStatus")) != "2":
        return False
    if f.get("poolStatus") == "Payout":
        return True
    return bool(f.get("poolStatus") == "" and live
                and live.get("matchStatusName") in ("直播结束", "已完成")
                and not any(live.get(k) for k in ("cancelStatus", "sectionsExtra", "sectionsPenalty"))
                and str(live.get("matchNum")) == str(f.get("matchNum"))
                and live.get("matchDate") == f.get("matchDate")
                and live.get("homeTeamAllName") == f.get("allHomeTeam")
                and live.get("awayTeamAllName") == f.get("allAwayTeam")
                and live.get("sectionsNo1") == f.get("sectionsNo1")
                and live.get("sectionsNo999") == f.get("sectionsNo999"))


def get(url):
    with urlopen(Request(url, headers=HEAD), timeout=15) as r:
        return r.read()


def save(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def pending_dates():
    out = []
    for p in sorted((ROOT / "收单记录").glob("????-??-??.json")):
        day = json.loads(p.read_text())
        res = ROOT / "赛果记录" / p.name
        done = json.loads(res.read_text()).get("results", {}) if res.exists() else {}
        if any(str(m["mid"]) not in done or done[str(m["mid"])].get("state") not in ("已开奖", "无效")
               for m in day.get("matches", [])):
            out.append(p.stem)
    return out


def build(day, formal_doc, live_doc, formal_ev, live_ev, checked, urls):
    """按两份回执给这一天的每场比赛挑一个可用的完场比分。返回清单和没采用的原因。"""
    F = {str(r["matchId"]): r for r in (formal_doc.get("value") or {}).get("matchResult", [])} \
        if formal_doc and formal_doc.get("success") else {}
    L = {str(r["matchId"]): r for r in (live_doc.get("value") or [])} \
        if live_doc and live_doc.get("success") else {}
    matches, notes = {}, []
    for m in day["matches"]:
        mid = str(m["mid"])
        base = {"number": m["number"], "home": m["home"], "away": m["away"], "line": m.get("line")}
        f, l = F.get(mid), L.get(mid)
        if (f and formal_finished(f, l)
                and f.get("allHomeTeam") == m["home"] and f.get("allAwayTeam") == m["away"]
                and str(f.get("matchNum", "")).endswith(m["number"])
                and SCORE.fullmatch(f.get("sectionsNo1") or "") and SCORE.fullmatch(f.get("sectionsNo999") or "")):
            matches[mid] = {**base, "ht": f["sectionsNo1"], "ft": f["sectionsNo999"], "source": "formal"}
        elif (l and l.get("matchPhaseTcName") == "比赛结束" and l.get("matchStatusName") in ("直播结束", "已完成")
                and not l.get("cancelStatus") and not l.get("sectionsExtra") and not l.get("sectionsPenalty")
                and l.get("homeTeamAllName") == m["home"] and l.get("awayTeamAllName") == m["away"]
                and str(l.get("matchNum", "")).endswith(m["number"])
                and SCORE.fullmatch(l.get("sectionsNo1") or "") and SCORE.fullmatch(l.get("sectionsNo999") or "")):
            matches[mid] = {**base, "ht": l["sectionsNo1"], "ft": l["sectionsNo999"], "source": "live"}
        else:
            notes.append(f"{m['number']} {m['home']} v {m['away']}：还没完场或回执对不上")
    doc = {"date": day["date"], "sources": {}, "matches": matches}
    if formal_ev:
        doc["sources"]["formal"] = {"evidence": formal_ev, "checked": checked, "url": urls.get("formal")}
    if live_ev:
        doc["sources"]["live"] = {"evidence": live_ev, "checked": checked, "url": urls.get("live")}
    return doc, notes


def fetch(day):
    d = dt.date.fromisoformat(day["date"])
    now = dt.datetime.now(TZ)
    stamp, checked = now.strftime("%Y%m%d-%H%M%S"), now.strftime("%Y-%m-%d %H:%M")
    folder = ROOT / "赛果记录" / "完场回执" / day["date"]
    urls, docs, evs = {}, {}, {}
    end = max([d + dt.timedelta(days=1)] +
              [dt.date.fromisoformat(m["kickoff"][:10]) for m in day["matches"] if m.get("kickoff")])
    # 正式赛果列表：可能分页，逐页保存原件，再合成一份供清单引用
    rows, page, raws = [], 1, []
    while True:
        u = FORMAL.format(b=d, e=end, p=page)
        raw = get(u)
        doc = json.loads(raw)
        if doc.get("success") is not True:
            raise RuntimeError("赛果列表接口没有返回成功")
        raws.append(raw)
        rows += doc["value"]["matchResult"]
        urls.setdefault("formal", u)
        if page >= int(doc["value"].get("pages") or 1):
            break
        page += 1
    if len(raws) == 1:
        p = folder / f"体彩赛果列表-{stamp}.json"
        save(p, raws[0])
        docs["formal"] = json.loads(raws[0])
    else:
        for i, raw in enumerate(raws, 1):
            save(folder / f"体彩赛果列表-{stamp}-第{i}页.json", raw)
        merged = json.loads(raws[0])
        merged["value"]["matchResult"] = rows
        p = folder / f"体彩赛果列表-{stamp}-合并{len(raws)}页.json"
        save(p, json.dumps(merged, ensure_ascii=False).encode())
        docs["formal"] = merged
    evs["formal"] = str(p.relative_to(ROOT))
    # 比分直播：一次查当天全部场次
    ids = ",".join(str(m["mid"]) for m in day["matches"])
    u = LIVE.format(ids=ids.replace(",", "%2C"))
    raw = get(u)
    p = folder / f"体彩完场比分-{stamp}.json"
    save(p, raw)
    docs["live"], evs["live"], urls["live"] = json.loads(raw), str(p.relative_to(ROOT)), u
    return build(day, docs["formal"], docs["live"], evs["formal"], evs["live"], checked, urls)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dates", nargs="*")
    ap.add_argument("--回执", nargs=2, metavar=("赛果列表", "完场比分"), help="不联网，用已保存的两份回执")
    a = ap.parse_args()
    dates = a.dates or pending_dates()
    if not dates:
        print("完场比分：没有需要查的销售日。")
        return
    failed = False
    for d in dates:
        day = json.loads((ROOT / "收单记录" / f"{d}.json").read_text())
        try:
            if a.回执:
                fe, le = a.回执
                fd, ld = json.loads((ROOT / fe).read_text()), json.loads((ROOT / le).read_text())
                checked = json.loads((ROOT / "赛果记录" / "完场比分" / f"{d}.json").read_text())["sources"]["formal"]["checked"] \
                    if (ROOT / "赛果记录" / "完场比分" / f"{d}.json").exists() else None
                doc, notes = build(day, fd, ld, fe, le, checked, {})
            else:
                doc, notes = fetch(day)
        except Exception as e:                       # 接口不通时不影响后面入库
            failed = True
            print(f"完场比分 {d}：没取到（{type(e).__name__}: {e}）。体彩接口要在国内网络下访问。")
            continue
        out = ROOT / "赛果记录" / "完场比分" / f"{d}.json"
        save(out, (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode())
        print(f"完场比分 {d}：{len(doc['matches'])}/{len(day['matches'])} 场" +
              (f"，未采用 {len(notes)} 场" if notes else ""))
        for n in notes[:8]:
            print("   ", n)
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
