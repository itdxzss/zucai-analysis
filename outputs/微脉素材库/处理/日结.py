"""按天验收并发布。使用独立 Git 索引，保留当前工作区和暂存区。"""
import argparse, csv
from datetime import date
import os
from pathlib import Path
import subprocess
import tempfile

from 公共 import ROOT, OBS, check_review, read
from 识图 import DAY, REVIEW, checksum, material, run

REPO = ROOT.parents[1]


def git(*args, env=None):
    return subprocess.check_output(["git", *args], cwd=REPO, env=env).decode().strip()


def sync_review():
    check_review()
    git("fetch", "--no-tags", "origin", "main")
    head = git("rev-parse", "origin/main")
    review = ROOT / "监督意见.md"
    key = str(review.relative_to(REPO))
    if git("ls-tree", "--name-only", "-z", head, "--", key):
        data = subprocess.check_output(["git", "show", head+":"+key], cwd=REPO)
        if not review.exists() or review.read_bytes() != data:
            raise SystemExit("远端监督意见有变化，请先核对并落实")
    return head


def verify(day):
    _, images, folder = material(day)
    receipt = OBS / "收单记录" / (day+".json")
    summary = folder / "每日小结.md"
    if not summary.exists() or not receipt.exists():
        raise SystemExit("该日尚未完成识图和对账，保留进度")
    files = [folder / n for n in ("清单.csv", "识图复核.csv", "逐单核对.csv", "重发核对.csv", "待人工.csv", "每日小结.md")]
    files.append(receipt)
    if day > DAY:files.append(folder/'前日逐单核对.csv')
    extra=("已跳过.csv","汇总逐项查重.csv","扫盘分场.csv","实票查重.csv","原待核逐图处理.csv","篮球核对.csv")
    files.extend(folder/n for n in extra)
    ball=OBS/"篮球记录"/(day+".json")
    if ball.exists():files.append(ball)
    for path in (REVIEW/(day+'.json'),REVIEW/(day+'.回报.json')):
        if path.exists():files.append(path)
    pending=set()
    source_ids={Path(r["图片文件名"]).stem for r in images}
    if {p.stem for p in (folder/"识图结果").glob("*.json")}!=source_ids:
        raise ValueError("识图文件不齐")

    samples = sorted(images,key=lambda r:(r["SHA-256"],r["图片文件名"]))[:10]
    accepted = []
    basketball = []
    for row in samples:
        sample = folder / "抽查图" / row["图片文件名"]
        if checksum(sample) != row["SHA-256"]:
            raise ValueError("抽查图哈希不符")
        files.append(sample)
    for row in images:
        name = Path(row["图片文件名"]).stem
        path = folder / "识图结果" / (name+".json")
        record = read(path)
        if record["image"]["sha256"] != row["SHA-256"] or "accepted" not in record:
            raise ValueError(f"图片与识图结果不匹配 {name}")
        if record.get('engine')!='macOS Vision' or not record.get('status'):
            raise ValueError('缺少本机识别结果 '+name)
        if record['status']=='待人工':
            if not record['issues']:raise ValueError('待核事项缺少原因')
            pending.add(name)
        if isinstance(record.get('reference'),str) and record['reference'] not in source_ids:
            raise ValueError('重复图未找到原件')
        accepted.extend(record["accepted"])
        if record.get("basketball"):basketball.append(record["basketball"])
        files.append(path)
    if basketball or ball.exists():
        if not ball.exists() or sorted(read(ball)["rows"],key=lambda p:p["id"])!=sorted(basketball,key=lambda p:p["id"]):
            raise ValueError("篮球记录与逐图核对不符")
    doc = read(receipt)
    with (folder/'待人工.csv').open(encoding='utf-8-sig') as f:
        if pending!={r['原图编号'] for r in csv.DictReader(f)}:raise ValueError('待人工清单不完整')
    if doc["date"]!=day or sorted(doc['plans'],key=lambda p:p['id'])!=sorted(accepted,key=lambda p:p['id']) or len(doc["images"])!=len(images):
        raise ValueError("收单记录与识图结果不一致")
    for file in files:
        if not file.is_file() or file.is_symlink() or file.stat().st_size == 0:
            raise ValueError(f"文件缺失或类型异常 {file.name}")
    return files


def program_files():
    paths = [ROOT / ".gitignore", ROOT / "处理/requirements.txt", ROOT / "处理/说明.md"]
    paths.extend((ROOT / "处理").glob("*.py"))
    paths.extend((ROOT / "处理").glob("*.swift"))
    paths.append(ROOT/"系统/取赛果.py")
    for folder in (OBS / "系统", OBS / "维护"):
        for file in folder.rglob("*"):
            if file.is_file() and file.suffix in {".py", ".sql", ".mjs", ".sh", ".md", ".html", ".json"}:
                paths.append(file)
    return paths


def publish(day, files, head, reviewed_head=None):
    check_review()
    with tempfile.TemporaryDirectory() as work:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(work)/"index"))
        git("read-tree",head,env=env)
        keys = [str(p.relative_to(REPO)) for p in files]
        git("add","--",*keys,env=env)
        tree = git("write-tree",env=env)
        changes = set(git("diff-tree","--no-commit-id","--name-only","-z","-r",head,tree,env=env).strip("\0").split("\0"))
        if changes == {""}:
            print("远端已有相同日结")
            return
        if changes - set(keys):
            raise RuntimeError("Git 待发布内容超出核准清单")
        previous = set(git("ls-tree", "-r", "-z", "--name-only", head, "--", str(ROOT.relative_to(REPO)), env=env).split("\0"))
        for path in files:
            rel = str(path.relative_to(REPO))
            if path.is_symlink() or path.suffix==".har" or not path.resolve().is_relative_to(ROOT):
                raise ValueError("禁止发布外部文件或 HAR")
            if rel in changes and rel in previous and any(x in rel for x in ("/日报/","/收单记录/","/篮球记录/")):
                if reviewed_head!=head or day not in rel or "/抽查图/" in rel or rel.endswith("/清单.csv"):
                    raise RuntimeError("同日已有其他版本，需核对后指定复核基线。清单和抽查图固定。")
        commit = git("commit-tree",tree,"-p",head,"-m",f"佳佳微脉 {day} 收单、复核和抽查图",env=env)
        git("push","origin",commit+":refs/heads/main",env=env)
        if git("ls-remote","origin","refs/heads/main").split()[0] != commit:
            raise RuntimeError("推送后远端已变化，需核对")
        print("已核验远端提交",commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date",type=lambda s:date.fromisoformat(s).isoformat(),default=DAY)
    parser.add_argument("--执行",action="store_true",help="按指定日期断点识图并在对账后推送")
    parser.add_argument("--复核基线",help="仅对已核过的远端提交修订同一天，使用完整提交号")
    args = parser.parse_args()
    check_review()
    if args.执行:
        import fcntl
        from 公共 import LOCAL
        LOCAL.mkdir(exist_ok=True)
        with (LOCAL/"识图锁").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sync_review()
            run(args.date)
            head = sync_review()
            files = verify(args.date)
            files.extend(program_files())
            publish(args.date,files,head,args.复核基线)
    else:
        print("通过核对的日结文件数",len(verify(args.date)))
