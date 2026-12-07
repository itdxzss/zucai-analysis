"""导出一份自带数据的单文件网页。

    python3 -B 系统/快照.py            # 生成 各家方案观察/方案看板.html

不发服务也能双击打开，适合存档或发给别人看。数据是导出那一刻的，
要最新数据还是用 服务.py。
"""
import json
import sys
from pathlib import Path

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent
sys.path.insert(0, str(SYS))

import 取数                                  # noqa: E402
from 导入 import connect                     # noqa: E402

OUT = ROOT / "方案看板.html"


def main():
    con = connect()
    snap = 取数.bundle(con)          # 页面会请求的每个地址都先算好，跟本地服务是同一份数据
    con.close()
    html = (SYS / "web" / "index.html").read_text()
    blob = json.dumps(snap, ensure_ascii=False, default=str).replace("</", "<\\/")
    html = html.replace("<script>", f"<script>window.__SNAPSHOT__ = {blob};</script>\n<script>", 1)
    OUT.write_text(html)
    print(f"已生成 {OUT}（{OUT.stat().st_size/1024:.0f} KB）")


if __name__ == "__main__":
    main()
