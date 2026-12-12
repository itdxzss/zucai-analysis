"""每天登记完新图之后跑这一个就行。

    python3 -B 系统/每日更新.py              # 核对赛果、入库、对账，更新看板和两本 Excel
    python3 -B 系统/每日更新.py --不联网      # 只用已保存的原件，仍更新库、看板和两本表
    python3 -B 系统/每日更新.py --不刷新表格  # 无表格运行库时，只更新方案库和看板
    python3 -B 系统/每日更新.py --看板        # 最后再起本地看板

查赛果要连体彩接口（国内网络）。接口不通只会提示，不影响后面几步。
对账没通过会停下，不导出快照——这时先别信页面。
"""
import argparse
import subprocess
import sys
from pathlib import Path

SYS = Path(__file__).resolve().parent
ROOT = SYS.parent


def run(title, args, must=True, runner=None):
    print(f"\n== {title}", flush=True)
    r = subprocess.run([*(runner or [sys.executable, "-B"]), *map(str, args)], cwd=ROOT)
    if r.returncode and must:
        raise SystemExit(f"{title} 没通过，停在这里。")
    if r.returncode:
        print(f"（{title} 没完全成功，继续往下）")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--不联网", action="store_true")
    ap.add_argument("--不刷新表格", action="store_true")
    ap.add_argument("--看板", action="store_true")
    a = ap.parse_args()
    if not a.不联网:
        run("核对体彩逐玩法开奖", [ROOT / "维护" / "核对赛果.py"], must=False)
    run("入库", [SYS / "导入.py"])
    run("对账", [SYS / "对账.py"])
    run("导出快照", [SYS / "快照.py"])
    if not a.不刷新表格 and any((ROOT / "历史资料").glob("*_往期转录.json")):
        run("刷新历史参考表", [ROOT / "维护" / "刷新历史参考表.sh"], runner=["bash"])
    if not a.不刷新表格 and any((ROOT / "收单记录").glob("????-??-??.json")):
        run("刷新并复核日常观察表", [ROOT / "维护" / "刷新工作簿.sh"], runner=["bash"])
    if a.看板:
        run("起看板", [SYS / "服务.py"])


if __name__ == "__main__":
    main()
