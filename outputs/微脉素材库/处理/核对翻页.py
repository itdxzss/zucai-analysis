"""只统计本地 HAR 中计划总汇单日列表，不输出请求头、地址或令牌。"""
import argparse
import base64
from datetime import date, datetime
import json
from pathlib import Path

from 下载 import API, CAPTURES, TZ, collect
from 公共 import check_review, dump


def inspect_pages(har, day):
    pages = []
    ids = set()
    errors = []
    for entry in json.loads(har.read_bytes())["log"]["entries"]:
        if entry["request"]["url"].split("?")[0] != API or entry["response"]["status"] != 200:
            continue
        body = entry["response"]["content"]
        raw = body.get("text", "")
        if body.get("encoding") == "base64":
            raw = base64.b64decode(raw, validate=True)
        posts = json.loads(raw)["data"]["array"]
        if not posts:
            if pages:
                pages.append([])
            continue
        if not any(p["teamName"] == "计划总汇 的素材" and
                   datetime.fromtimestamp(p["createTime"]/1000, TZ).date() == day for p in posts):
            continue
        if any(p["teamName"] != "计划总汇 的素材" or
               datetime.fromtimestamp(p["createTime"]/1000, TZ).date() != day for p in posts):
            errors.append("列表混入其他日期或团队")
            continue
        pid = {int(p["id"]) for p in posts}
        if ids.intersection(pid):
            errors.append("翻页重复，需单独核对")
        ids.update(pid)
        pages.append(posts)
    posts = [p for page in pages for p in page]
    if not posts:
        raise SystemExit("没有该日单日列表")
    if any(len(p) != 10 for p in pages[:-1]) or len(pages[-1]) >= 10:
        errors.append("未见连续整页和最后的短页")
    if any(a["createTime"] < b["createTime"] for a,b in zip(posts,posts[1:])):
        errors.append("时间次序不连续")
    n = sum(len(json.loads(p["imageUrls"] or "[]")) for p in posts)
    print(day, "页大小", [len(p) for p in pages], "帖子", len(ids), "附件", n)
    for label, p in (("首帖", posts[0]), ("尾帖", posts[-1])):
        print(label, datetime.fromtimestamp(p["createTime"]/1000,TZ).strftime("%H:%M"), str(p["detail"]).strip()[:36])
    if errors:
        raise SystemExit("、".join(sorted(set(errors))))
    return ids, n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("date", type=date.fromisoformat)
    parser.add_argument("har", type=Path)
    parser.add_argument("--已核对首尾", action="store_true", help="仅在 App 筛选日期、首尾及页数均已核实时使用")
    args = parser.parse_args()
    check_review()
    ids, total = inspect_pages(args.har, args.date)
    if args.已核对首尾:
        key = args.date.isoformat()
        group = collect()[key]
        if set(group) != ids or sum(len(r[2]) for r in group.values()) != total:
            raise SystemExit("本机列表和已核对的导出件有差异，请核查")
        dump(CAPTURES / (key + ".覆盖.json"), {"到达页尾":True,"帖子数":len(ids),"附件数":total})
