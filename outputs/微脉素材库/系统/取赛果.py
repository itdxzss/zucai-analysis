"""保存中国体育彩票的原始回执。销售日与北京时间开球日分别记录。"""
import argparse
import gzip
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Asia/Shanghai")
BASE = "https://webapi.sporttery.cn/gateway/uniform/"


def atomic(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def download(start, end):
    now = datetime.now(TZ)
    folder = ROOT / "赛果回执" / now.strftime("%Y%m%d-%H%M%S-%f")
    entries = []

    def fetch(label, endpoint, params):
        url = BASE + endpoint + "?" + urlencode(params)
        req = Request(url, headers={"Referer": "https://www.sporttery.cn/", "User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=25) as response:
            data = response.read()
        doc = json.loads(data)
        if doc.get("success") is not True or doc.get("value") is None:
            raise ValueError(f"{label} 未取得成功回执")
        path = folder / (label + ".json")
        atomic(path, data)
        entries.append({"file": path.name, "url": url, "sha256": hashlib.sha256(data).hexdigest()})
        return doc["value"]

    # 周五晚销售的场次可在北京时间周六开球。
    page = 1
    ids = set()
    live_ids = set()
    while True:
        value = fetch(f"赛果-{page:03d}", "football/getUniformMatchResultV1.qry", {
            "matchBeginDate": start, "matchEndDate": end + timedelta(days=1), "leagueId": "",
            "pageSize": 100, "pageNo": page, "isFix": 0, "matchPage": 1, "pcOrWap": 1})
        if int(value["pageNo"]) != page:
            raise ValueError("体彩返回了不同的页码")
        ids.update(m["matchId"] for m in value["matchResult"])
        live_ids.update(m["matchId"] for m in value["matchResult"]
                        if m["matchDate"] >= str(now.date() - timedelta(days=1)))
        if page >= int(value["pages"] or 1):
            break
        page += 1
    schedule = fetch("在售赛程", "football/getMatchCalculatorV1.qry", {
        "channel": "c", "clientCode": "3001", "poolCode": "had,hhad,ttg,crs,hafu"})
    for group in schedule.get("matchInfoList", []):
        for m in group["subMatchList"]:
            if str(start) <= m["businessDate"] <= str(end):
                ids.add(m["matchId"])
                live_ids.add(m["matchId"])
    ordered = sorted(live_ids)
    for i in range(0, len(ordered), 20):
        fetch(f"比赛-{i // 20 + 1:03d}", "fb/getMatchLiveV1.qry", {
            "matchIds": ",".join(map(str, ordered[i:i + 20])),
            "eventTc": "goals,penalty_shootout", "method": "live"})
    manifest = {"start": str(start), "end": str(end), "checked": now.isoformat(), "files": entries}
    atomic(folder / "索引.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode())
    print(f"{start} 至 {end}，{len(ids)} 场，{len(entries)} 份体彩回执已保存。")


def payouts():
    # 每场的固定奖金回执给出各玩法的正式中奖选项。保留压缩原文和比赛 ID。
    ids = set()
    for index in (ROOT / "赛果回执").glob("*/索引.json"):
        for e in json.loads(index.read_text())["files"]:
            if e["file"].startswith("赛果-"):
                raw = (index.parent / e["file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != e["sha256"]:
                    raise ValueError(f"赛果清单校验失败 {index.parent / e['file']}")
                ids.update(m["matchId"] for m in json.loads(raw)["value"]["matchResult"]
                           if str(m["matchResultStatus"]) == "2")
    def one(mid):
        folder = ROOT / "赛果回执" / "逐场开奖"
        path = folder / f"{mid}.json.gz"
        if path.exists():
            return
        url = BASE + "football/getFixedBonusV1.qry?" + urlencode({"matchId": mid, "clientCode": 3001})
        req = Request(url, headers={"Referer": "https://www.sporttery.cn/", "User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=25) as response:
            raw = response.read()
        doc = json.loads(raw)
        v = doc.get("value") or {}
        if doc.get("success") is not True or (v.get("oddsHistory") or {}).get("matchId") != mid:
            raise ValueError(f"逐场回执比赛不符 {mid}")
        if v.get("matchResultList") or str(v.get("isCancel")) == "1" or v.get("sectionsNo999")=="无效场次":
            atomic(path, gzip.compress(raw))
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(one, sorted(ids)))
    print(f"已查询 {len(ids)} 场正式开奖。")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("start", type=date.fromisoformat, nargs="?")
    p.add_argument("end", type=date.fromisoformat, nargs="?")
    p.add_argument("--补开奖", action="store_true", help="用已下载的赛事列表补齐逐场正式开奖")
    a = p.parse_args()
    if a.补开奖:
        payouts()
    elif a.start and a.end and a.start <= a.end:
        download(a.start, a.end)
    else:
        p.error("请指定有效的起止日期，或 --补开奖")
