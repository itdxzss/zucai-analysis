"""把已保存的历史工作簿各家统计读为观察表的页首快照。不改写工作簿。"""
import json,sys
from pathlib import Path
from openpyxl import load_workbook
root=Path(sys.argv[1]);file=root/'各家历史方案参考.xlsx'
if not file.exists(): print('null');raise SystemExit
wb=load_workbook(file,read_only=True,data_only=True)
sheet=wb['历史汇总']
unit=sheet['B4'].value
out={}
for row in sheet.iter_rows(min_row=10,values_only=True):
 group=row[0]
 if not group or group not in wb.sheetnames:continue
 out[group]=dict(rate=row[1],oddsLo=row[2],netLo=row[3],netHi=row[4],priced=row[7],judged=row[8],
                 wins=row[9],losses=row[10],quotes=row[14],oddsHi=row[15])
wb.close()
print(json.dumps(dict(unit=unit,families=out),ensure_ascii=False))
