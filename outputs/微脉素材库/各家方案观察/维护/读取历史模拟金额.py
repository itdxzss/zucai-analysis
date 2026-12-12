"""取上次在 Excel 保存的每期模拟本金，首次建表用 1000。只读。"""
import math
import posixpath
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

file = Path(sys.argv[1])
value = 1000
if file.exists():
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(file) as book:
        sheets = ET.fromstring(book.read("xl/workbook.xml"))
        tab = sheets.find("m:sheets/m:sheet[@name='历史汇总']", ns)
        if tab is not None:
            rid = tab.get("{" + relationships + "}id")
            rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
            target = next(rel.get("Target") for rel in rels if rel.get("Id") == rid)
            part = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            sheet = ET.fromstring(book.read(part))
            amount = sheet.find(".//m:c[@r='B4']", ns)
            if amount is None or amount.get("t") not in (None, "n"):
                raise ValueError("历史汇总 B4 需要一个正数，原工作簿保持不变")
            value = float(amount.findtext("m:v", default="", namespaces=ns))
if not math.isfinite(value) or value <= 0:
    raise ValueError("历史汇总 B4 需要一个正数，原工作簿保持不变")
print(value)
