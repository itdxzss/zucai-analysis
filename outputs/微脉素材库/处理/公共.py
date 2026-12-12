from pathlib import Path
import hashlib
import json
import os
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OBS = ROOT / "各家方案观察"
LOCAL = ROOT / "本机进度"


def check_review():
    path = ROOT / "监督意见.md"
    if path.exists():
        content = path.read_bytes()
        stamp = LOCAL / "已落实监督意见.sha256"
        if content.strip() and (not stamp.exists() or stamp.read_text().strip() != hashlib.sha256(content).hexdigest()):
            raise SystemExit("监督意见.md 有待落实的新内容，已暂停")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def dump(path, obj):
    save(path, (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def read(path):
    return json.loads(path.read_bytes())
