from pathlib import Path
from copy import copy, deepcopy
from collections import Counter
import hashlib
import io
import sys
import zipfile
import openpyxl
from lxml import etree as E

base = Path('/Users/daishuaishuai/足彩')
out = base / 'outputs/01a21085-7751-7dd3-9d27-f736c25b883e'
source = base / '佳佳足彩方案记录.xlsx'
target = out / source.name
hongtu = len(sys.argv)>1 and sys.argv[1]=='hongtu'
hash_file = out / ('hongtu-source.sha256' if hongtu else 'source.sha256')
assert hashlib.sha256(source.read_bytes()).hexdigest() == hash_file.read_text()
original = openpyxl.load_workbook(source)
authored = openpyxl.load_workbook(target)
ns = {'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

# Retain native font charset and scroll/selection metadata lost by XLSX round-trip.
# Values, formulas, notes and the extended table come from Artifact Tool.
with zipfile.ZipFile(source) as src, zipfile.ZipFile(target) as dst:
    replacements = {}
    for name in ['xl/drawings/drawing1.xml','xl/drawings/drawing2.xml']:
        replacements[name]=src.read(name)
        assert b'hidden="1"' in replacements[name]
    styles = E.fromstring(dst.read('xl/styles.xml'))
    fonts = styles.find('s:fonts', ns)
    source_styles = E.fromstring(src.read('xl/styles.xml'))
    source_fonts = source_styles.find('s:fonts', ns)
    def font_key(font):
        normalized = copy(font)
        normalized.charset = None
        return str(normalized)
    font_lookup = {font_key(f):i for i,f in enumerate(original._fonts)}
    for index, font in enumerate(authored._fonts):
        found = font_lookup.get(font_key(font))
        if found is not None:
            fonts.replace(fonts[index], deepcopy(source_fonts[found]))
    replacements['xl/styles.xml'] = E.tostring(styles, xml_declaration=True, encoding='utf-8')
    for index in range(1, len(original.sheetnames)+1):
        name = f'xl/worksheets/sheet{index}.xml'
        root = E.fromstring(dst.read(name))
        old = E.fromstring(src.read(name))
        root.replace(root.find('s:sheetViews',ns),deepcopy(old.find('s:sheetViews',ns)))
        replacements[name] = E.tostring(root, xml_declaration=True, encoding='utf-8')
    memory = io.BytesIO()
    with zipfile.ZipFile(memory,'w',zipfile.ZIP_DEFLATED) as output:
        for item in dst.infolist():
            output.writestr(item,replacements.get(item.filename,dst.read(item.filename)))
    result = memory.getvalue()

updated = openpyxl.load_workbook(io.BytesIO(result))
cached = openpyxl.load_workbook(io.BytesIO(result), data_only=True)
assert original.sheetnames == updated.sheetnames
checked = 0
for sheet in original:
    other = updated[sheet.title]
    assert sheet.freeze_panes == other.freeze_panes
    assert str(sheet.merged_cells) == str(other.merged_cells)
    for row in sheet:
        for cell in row:
            new = other[cell.coordinate]
            assert cell.value == new.value, (sheet.title,cell.coordinate,'value')
            for field in ['font','fill','border','alignment','number_format','protection']:
                assert copy(getattr(cell,field)) == copy(getattr(new,field)), (sheet.title,cell.coordinate,field)
            assert (cell.comment.text if cell.comment else None) == (new.comment.text if new.comment else None)
            checked += 1
    assert [(str(v.sqref),v.type,v.formula1) for v in sheet.data_validations.dataValidation] == [(str(v.sqref),v.type,v.formula1) for v in other.data_validations.dataValidation]
assert updated['鸿运统计'].tables['HongyunRecords'].ref == 'A8:H50'
assert updated['鸿图统计'].tables['HongtuRecords'].ref == ('A8:I14' if hongtu else 'A8:I13')
summary = [c.value for c in cached['鸿图统计' if hongtu else '鸿运统计'][4]][:9 if hongtu else 7]
expected = [6,1,5,1/6,6,12,0.5,0,0] if hongtu else [47,28,19,28/47,3600,5454.7,1854.7]
assert all(abs(a-b)<1e-8 for a,b in zip(summary,expected)), summary
assert str(updated['鸿运统计']['A50'].value) == '2026-11-24 00:00:00'
assert updated['鸿运统计']['G50'].comment and '1,935' in updated['鸿运统计']['G50'].comment.text
if hongtu:
    assert str(updated['鸿图统计']['A14'].value)=='2026-11-24 00:00:00'
    assert updated['鸿图统计']['D14'].value==updated['鸿图统计']['G14'].value=='未中'
    assert updated['鸿图统计']['H14'].value==updated['鸿图统计']['I14'].value==0
    assert 'https://www.glimt.no/' in updated['鸿图统计']['A14'].comment.text
    assert 'https://www.feyenoord.com/' in updated['鸿图统计']['A14'].comment.text
assert sum(cached['鸿运统计'].cell(r,5).value or 0 for r in range(9,51)) == 3600
assert round(sum(cached['鸿运统计'].cell(r,6).value or 0 for r in range(9,51)),2) == 5454.7
for sheet in cached:
    assert not [(c.coordinate,c.value) for row in sheet for c in row if c.data_type=='e']

target.write_bytes(result)
assert hashlib.sha256(source.read_bytes()).hexdigest() == hash_file.read_text()
temporary = base / '.佳佳足彩方案记录.updated.xlsx'
temporary.write_bytes(result)
temporary.replace(source)
print({'saved':str(source),'existing_cells_preserved':checked,'summary':summary,'output_matches_master':target.read_bytes()==source.read_bytes()})
