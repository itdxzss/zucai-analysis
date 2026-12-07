from pathlib import Path
from copy import copy
import io
import zipfile
import openpyxl
from lxml import etree as E

base = Path('/Users/daishuaishuai/足彩')
out = base / 'outputs/01a21085-7751-7dd3-9d27-f736c25b883e'
master = base / '佳佳足彩方案记录.xlsx'
backup = out / 'original.xlsx.bak'
current = master.read_bytes()
old = openpyxl.load_workbook(io.BytesIO(backup.read_bytes()))
before = openpyxl.load_workbook(io.BytesIO(current))
ns = {'xdr':'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'}
changed = ['xl/drawings/drawing1.xml','xl/drawings/drawing2.xml']
with zipfile.ZipFile(backup) as original, zipfile.ZipFile(io.BytesIO(current)) as source:
    restored = {name:original.read(name) for name in changed}
    for name,data in restored.items():
        root = E.fromstring(data)
        props = root.findall('.//xdr:cNvPr',ns)
        assert props and all(p.get('hidden')=='1' for p in props)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as target:
        for entry in source.infolist():
            target.writestr(entry,restored.get(entry.filename,source.read(entry.filename)))
    repaired = stream.getvalue()
with zipfile.ZipFile(io.BytesIO(current)) as source, zipfile.ZipFile(io.BytesIO(repaired)) as target:
    actual_changes = [n for n in source.namelist() if source.read(n)!=target.read(n)]
    assert sorted(actual_changes)==sorted(changed), actual_changes
after = openpyxl.load_workbook(io.BytesIO(repaired))
for name in old.sheetnames:
    for row in old[name]:
        for cell in row:
            found = after[name][cell.coordinate]
            assert cell.value==found.value
            for key in ['font','fill','border','alignment','number_format','protection']:
                assert copy(getattr(cell,key))==copy(getattr(found,key))
            assert (cell.comment.text if cell.comment else None)==(found.comment.text if found.comment else None)
assert after['鸿运统计']['D50'].value=='中'
assert after['鸿运统计']['E50'].value==1000
assert after['鸿运统计']['F50'].value==1935
assert after['鸿运统计'].tables['HongyunRecords'].ref=='A8:H50'
assert after['鸿图统计'].tables['HongtuRecords'].ref=='A8:I13'
(out/'before-display-repair.xlsx.bak').write_bytes(current)
assert master.read_bytes()==current
temp=base/'.佳佳足彩方案记录.repaired.xlsx'
temp.write_bytes(repaired)
temp.replace(master)
(out/master.name).write_bytes(repaired)
print({'changed_parts':actual_changes,'old_hongyun_rows':41,'old_hongtu_rows':5,'new_hongyun_rows':42,'old_cells_and_styles_preserved':True,'saved':str(master)})
