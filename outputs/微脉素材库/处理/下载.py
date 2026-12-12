"""从本机 Proxyman HAR 读取计划总汇的帖子，仅向图片域名发送限速 GET。"""

import argparse
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from 公共 import LOCAL, check_review, dump
import base64
import csv
from datetime import datetime
import fcntl
import collections
import hashlib
import json
from pathlib import Path
import os
import subprocess
import tempfile
import time
import zlib
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


MATERIALS = Path(__file__).resolve().parents[1]
CASE = MATERIALS.parents[1] / "work/weimai-cache-20261212"
CAPTURES = CASE / "抓包"
HOST = "pic-material-tencos.lingtuo.cn"
MAX_REQUESTS_PER_MINUTE = 130  # 所有下载线程和重试共享滑动窗口
REQUEST_INTERVAL = 0.41  # 允许少量调度延迟，仍受 60 秒滑动窗口限制
IN_FLIGHT = 5
API = "https://app.eweipu.com/weipu/app/group/material/queryList.do"
TZ = ZoneInfo("Asia/Shanghai")
FIELDS = ["帖子编号", "发布时间（北京时间）", "标题", "帖内序号", "图片文件名", "字节数", "SHA-256"]


def read_posts(har):
    posts = {}
    for entry in json.loads(har.read_bytes())["log"]["entries"]:
        if entry["request"]["url"].split("?")[0] not in (API, API.replace("/queryList.", "/querySubscribeList.")) or entry["response"]["status"] != 200:
            continue
        content = entry["response"]["content"]
        raw = content["text"]
        if content.get("encoding") == "base64":
            raw = base64.b64decode(raw, validate=True)
        for post in json.loads(raw)["data"]["array"]:
            published = datetime.fromtimestamp(post["createTime"] / 1000, TZ)
            if post["teamName"] != "计划总汇 的素材":
                continue
            record = (published, post["detail"].strip(), json.loads(post["imageUrls"] or "[]"))
            post_id = int(post["id"])
            if post_id in posts and posts[post_id] != record:
                raise ValueError(f"同一帖子出现不同的版本 {post_id}")
            posts[post_id] = record
    return posts


def save_manifest(path, rows, fields=FIELDS):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False) as temp:
        writer = csv.writer(temp)
        writer.writerow(fields)
        writer.writerows(rows)
    Path(temp.name).replace(path)


class Downloader:
    def __init__(self):
        self.last = time.monotonic()
        self.starts = collections.deque(maxlen=MAX_REQUESTS_PER_MINUTE)
        self.lock = threading.Lock()
        self.stop = threading.Event()

    def fetch(self, key, expected, dest):
        url = "https://" + key
        parts = urlsplit(url)
        if parts.netloc != HOST or not parts.path.startswith("/eweipu/") or parts.fragment:
            raise ValueError("附件不属于已核对的微脉图片地址")
        for attempt in range(3):
            with self.lock:
                earliest = self.last + REQUEST_INTERVAL
                if len(self.starts) == self.starts.maxlen:
                    earliest = max(earliest, self.starts[0] + 60)
                delay = max(0, earliest - time.monotonic())
                if self.stop.wait(delay):
                    raise RuntimeError("同批请求已暂停")
                check_review()
                self.last = time.monotonic()
                self.starts.append(self.last)
            # 禁用 curl 配置、跳转和内置重试，所有请求共用同一节流计时。
            r = subprocess.run(["curl", "-q", "--proto", "=https", "--noproxy", "*",
                                "--silent", "--connect-timeout", "12", "--max-time", "55",
                                "--output", str(dest), "--write-out", "%{http_code}", url],
                               capture_output=True, text=True)
            status = r.stdout.strip()
            if r.returncode == 0 and status == "200":
                ext = image_format(dest)
                if expected and dest.stat().st_size != expected:
                    raise ValueError(f"图片字节数与接口记录不同 {dest.stat().st_size}/{expected}")
                return ext
            if status in {"401", "403", "404", "429"} or attempt == 2:
                self.stop.set()
                raise RuntimeError(f"图片请求返回 HTTP {status}，curl 退出码 {r.returncode}")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def image_format(path):
    with path.open("rb") as f:
        head = f.read(16)
        f.seek(-12, 2)
        tail = f.read()
    if head.startswith(b"\xff\xd8"):
        if not tail.endswith(b"\xff\xd9"):
            # 有些 JPEG 在图像结束标记后另附数据。严格解码可区分这类文件与截断文件。
            decoded = subprocess.run(["/opt/homebrew/bin/djpeg", "-strict", "-outfile", os.devnull, str(path)], capture_output=True)
            if decoded.returncode:
                raise ValueError("JPEG 正文无法完整解码")
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        # 从块边界找 IEND。保留结束块之后的原始附加字节，不重编码。
        from PIL import Image
        data = path.read_bytes()
        pos = 8
        while True:
            size = int.from_bytes(data[pos:pos+4], "big")
            tag = data[pos+4:pos+8]
            end = pos + 12 + size
            if end > len(data):
                raise ValueError("PNG 块截断或缺少结束块")
            if zlib.crc32(data[pos+4:end-4]) != int.from_bytes(data[end-4:end], "big"):
                raise ValueError("PNG 块 CRC 校验失败")
            if tag == b"IEND":
                if size:
                    raise ValueError("PNG 结束块异常")
                break
            pos = end
        with Image.open(path) as img:
            img.load()
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a") and tail.endswith(b";"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and int.from_bytes(head[4:8], "little") + 8 == path.stat().st_size:
        return ".webp"
    raise ValueError(f"响应文件头或结束标识无法识别，前 12 字节 {head[:12].hex()}")


def add_dimensions(folder, rows, posts):
    paths = [folder / row[4] for row in rows if row[4]]
    sizes = {}
    for start in range(0, len(paths), 100):
        batch = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", *paths[start:start + 100]],
                               check=True, text=True, capture_output=True)
        for line in batch.stdout.splitlines():
            if line.startswith("/"):
                name = Path(line).name
            elif line.strip().startswith("pixelWidth:"):
                width = int(line.split()[-1])
            elif line.strip().startswith("pixelHeight:"):
                sizes[name] = (width, int(line.split()[-1]))
    for row in rows:
        if not row[4]:
            row.extend([""] * 5)
            continue
        meta = posts[row[0]][2][row[3] - 1]
        width, height = sizes[row[4]]
        dx, dy = width - meta["width"], height - meta["height"]
        if dx == dy == 0:
            result = "一致"
        elif max(abs(dx), abs(dy)) <= 1:
            result = "相差 1 像素"
        elif dx <= 0 and dy <= 0:
            result = "文件小于接口标注尺寸"
        else:
            result = "尺寸有差异"
        row.extend([meta["width"], meta["height"], width, height, result])


def download_day(posts, day, client, complete):
    folder = MATERIALS / "原图" / day
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "清单.csv"
    progress = manifest.with_suffix(".进行中.csv")
    prior = {}
    for path in (folder / "雷神样本清单.csv", manifest, progress):
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as f:
                prior.update({(r["帖子编号"], r["帖内序号"]): r for r in csv.DictReader(f)})
    def items():
        for post_id, (published, title, images) in sorted(posts.items(), key=lambda p: (p[1][0], p[0]), reverse=True):
            minute = published.strftime("%Y-%m-%d %H:%M")
            if not images:
                yield post_id, minute, title, "", None
            for n, img in enumerate(images, 1):
                yield post_id, minute, title, n, img

    def resolve(item):
        post_id, minute, title, n, img = item
        if img is None:
            return [post_id, minute, title, "", "", "", ""], False
        stem = f"{post_id}_{n:02d}"
        old = prior.get((str(post_id), str(n)), {})
        suffix = Path(old["图片文件名"]).suffix if old else ".jpg"
        path = folder / (stem + suffix)
        if (path.is_file() and old.get("SHA-256") == digest(path)
                and (not img.get("size") or path.stat().st_size == img["size"])):
            sha = old["SHA-256"]
        else:
            if client is None:
                raise ValueError(f"本地清单与文件不符或缺少文件 {stem}")
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
                part = Path(temp.name)
            try:
                held = LOCAL / f"{day}_{stem}.待核验"
                if held.exists():
                    ext = image_format(held)
                    if img.get("size") and held.stat().st_size != img["size"]:
                        raise ValueError("待核验文件字节数不符")
                    held.replace(part)
                else:
                    try:
                        ext = client.fetch(img["picUrl"], img.get("size", 0), part)
                    except ValueError:
                        part.replace(held)
                        raise
                path = folder / (stem + ext)
                sha = digest(part)
                part.replace(path)
            finally:
                part.unlink(missing_ok=True)
        return [post_id, minute, title, n, path.name, path.stat().st_size, sha], old.get("SHA-256") != sha

    rows = []
    count = 0
    # 同一天内限制在途任务，按附件顺序写清单。
    todo = iter(items())
    pending = collections.deque()
    with ThreadPoolExecutor(max_workers=IN_FLIGHT) as pool:
        try:
            while True:
                while len(pending) < IN_FLIGHT:
                    item = next(todo, None)
                    if item is None:
                        break
                    pending.append(pool.submit(resolve, item))
                if not pending:
                    break
                row, changed = pending.popleft().result()
                rows.append(row)
                if row[4]:
                    count += 1
                    if changed and client is not None:
                        save_manifest(progress, rows)
                    if count % 50 == 0:
                        print(f"{day} 已核对 {count} 个附件位", flush=True)
        except BaseException:
            if isinstance(client, Downloader):
                client.stop.set()
            for job in pending:
                job.cancel()
            raise
    add_dimensions(folder, rows, posts)
    save_manifest(manifest if complete else progress, rows, FIELDS + ["接口宽", "接口高", "文件宽", "文件高", "尺寸核对"])
    if complete:
        progress.unlink(missing_ok=True)
    print(f"{day} 共 {len(posts)} 帖，{sum(bool(r[4]) for r in rows)} 个附件位", flush=True)
    return [folder / r[4] for r in rows if r[4]]


def collect():
    grouped = collections.defaultdict(dict)
    for path in sorted(CAPTURES.glob("*.har")):
        try:
            items = read_posts(path)
        except (json.JSONDecodeError, OSError):
            print(f"暂时无法读取 {path.name}，下次重新检查", flush=True)
            continue
        for pid, record in items.items():
            day = record[0].date().isoformat()
            if pid in grouped[day] and grouped[day][pid] != record:
                raise ValueError(f"同一帖存在冲突版本 {pid}")
            grouped[day][pid] = record
    return grouped


def download_in_order(days, groups, client, prepare=None):
    pending = {day: {"已见帖数": len(groups[day]),
                     "已见附件": sum(len(post[2]) for post in groups[day].values())}
               for day in days}
    for day in days:
        check_review()
        info = pending[day]
        proof = CAPTURES / f"{day}.覆盖.json"
        verified = proof.exists() and json.loads(proof.read_bytes()) == {
            "到达页尾": True, "帖子数": info["已见帖数"], "附件数": info["已见附件"]}
        if groups[day] or verified:
            files = download_day(groups[day], day, client, verified)
            if verified and files and prepare:
                prepare(day)
        if not verified:
            print(f"等待 {day} 补齐列表和页尾核对，后续日期排队中", flush=True)
            break
        del pending[day]
        dump(LOCAL / "待补列表.json", pending)
    dump(LOCAL / "待补列表.json", pending)
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="等待新增的本机 HAR 或逐日覆盖凭证")
    args = parser.parse_args()
    check_review()
    os.umask(0o077)
    CAPTURES.mkdir(mode=0o700, parents=True, exist_ok=True)
    start, end = date(2026, 11, 14), date(2026, 12, 11)
    days = [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]
    with (CAPTURES / ".下载锁").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        client = Downloader()
        from 识图 import material
        previous = None
        while True:
            check_review()
            snapshot = sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                              for p in CAPTURES.iterdir() if p.suffix in {".har", ".json"})
            if snapshot != previous:
                groups = collect()
                try:
                    pending = download_in_order(days, groups, client, prepare=material)
                except Exception as error:
                    if not args.watch:
                        raise
                    print(f"下载暂停，等待核查后重启：{type(error).__name__} {error}", flush=True)
                    while True:
                        time.sleep(60)
                print(f"尚未完成 {len(pending)} 天", flush=True)
                if not args.watch or not pending:
                    return
                # 同一进程中已完成的日期不再重扫。重新启动时仍对清单逐张验哈希。
                days = list(pending)
                previous = snapshot
                continue
            time.sleep(5)


if __name__ == "__main__":
    main()
