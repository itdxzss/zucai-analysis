import fs from 'node:fs/promises';
import crypto from 'node:crypto';
import {FileBlob, SpreadsheetFile} from '@oai/artifact-tool';

const base = '/Users/daishuaishuai/足彩';
const out = `${base}/outputs/01a21085-7751-7dd3-9d27-f736c25b883e`;
const source = `${base}/佳佳足彩方案记录.xlsx`;
const mode = process.argv[2] || 'inspect';
const digest = data => crypto.createHash('sha256').update(data).digest('hex');
const sourceBytes = await fs.readFile(source);
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(source));
const sheet = workbook.worksheets.getItem('鸿运统计');

if (mode === 'inspect') {
  await fs.writeFile(`${out}/source.sha256`, digest(sourceBytes));
  await fs.writeFile(`${out}/original.xlsx.bak`, sourceBytes);
  console.log((await workbook.inspect({kind:'workbook,sheet,table', maxChars:4500, tableMaxRows:3, tableMaxCols:8})).ndjson);
  console.log(JSON.stringify({summary:sheet.getRange('A3:G4').values,lastRows:sheet.getRange('A48:H49').values, formulas:sheet.getRange('A4:G4').formulas}));
  const preview=await workbook.render({sheetName:'鸿运统计',range:'A44:H49',scale:1,format:'png'});
  await fs.writeFile(`${out}/before.png`,new Uint8Array(await preview.arrayBuffer()));
} else if (mode === 'hongtu') {
  const ht=workbook.worksheets.getItem('鸿图统计');
  if(ht.getRange('A14:I14').values.some(row=>row.some(v=>v!==null&&v!==''))) throw Error('Expected row 14 to be empty');
  await fs.writeFile(`${out}/before-hongtu.xlsx.bak`,sourceBytes);
  await fs.writeFile(`${out}/hongtu-source.sha256`,digest(sourceBytes));
  const record=[new Date('2026-11-24T00:00:00Z'),'005 博德闪耀 −1 胜','博德闪耀 1–0 林茨，让后平','未中','011 费耶诺德 +1 胜','费耶诺德 0–1 波尔图，让后平','未中',0,0];
  ht.tables.items.find(t=>t.name==='HongtuRecords').rows.add(null,[record]);
  ht.getRange('A14:I14').copyFrom(ht.getRange('A13:I13'),'all');
  ht.getRange('A14:I14').values=[record];
  ht.getRange('A14:I14').format.rowHeight=24;
  workbook.notes.add({id:'鸿图统计:A14',target:{cell:{sheetName:ht.name,sheetId:ht.sheetId,address:'A14'}},authorId:'',createdAt:'',body:{plainText:'用户于 2026-11-25 提供并确认是昨天的鸿图方案，发单日期记 2026-11-24。竞彩让球胜平负二串一，票面方案金额1,000元、500倍、最高奖金3,180元，仅作计划记录。用户明确未购买，实付0元、实收0元。\n周二005 博德闪耀主场让1球选胜，赔率1.85，北京时间11-25 01:45开赛。官方完场1–0林茨，主队减1球后0–0为平，所选胜未中。\n周二011 费耶诺德主场受让1球选胜，赔率1.72，北京时间11-25 04:00开赛。官方完场0–1波尔图，主队加1球后1–1为平，所选胜未中。两场均未中，整单未中。\n赛果核验日期：2026-11-25。\n博德闪耀俱乐部官方完场数据：https://www.glimt.no/lag/import/tournament/uefa-champions-league-3986887272195024897/season/fotballsesongen-2026/match/uefa-champions-league-bodo-glimt-x-lask\n费耶诺德俱乐部官方赛后报道：https://www.feyenoord.com/en/news/bitter-pill-to-swallow-for-feyenoord-against-fc-porto-241126'}});
  workbook.recalculate();
  const actual=ht.getRange('A4:I4').values[0];
  const expected=[6,1,5,1/6,6,12,0.5,0,0];
  if(!actual.every((v,i)=>Math.abs(v-expected[i])<1e-8)) throw Error(`Hongtu summary mismatch: ${actual}`);
  console.log(JSON.stringify({summary:actual,newRow:ht.getRange('A14:I14').values, preservedHongyunSummary:sheet.getRange('A4:G4').values}));
  console.log((await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:30}})).ndjson);
  for(const [name,range] of [['hongtu-summary','A2:I4'],['hongtu-record','A12:I14']]) {
    const preview=await workbook.render({sheetName:'鸿图统计',range,scale:1,format:'png'});
    await fs.writeFile(`${out}/${name}.png`,new Uint8Array(await preview.arrayBuffer()));
  }
  const result=await SpreadsheetFile.exportXlsx(workbook);
  await result.save(`${out}/佳佳足彩方案记录.xlsx`);
} else if (mode === 'update') {
  if (digest(sourceBytes)!==(await fs.readFile(`${out}/source.sha256`,'utf8'))) throw Error('Source changed since inspection');
  if (sheet.getRange('A50:H50').values.some(row=>row.some(v=>v!==null&&v!==''))) throw Error('Expected row 50 to be empty');
  const table=sheet.tables.items.find(t=>t.name==='HongyunRecords');
  table.rows.add(null, [[new Date('2026-11-24T00:00:00Z'),3,'3/4球','中',1000,1935,'用户方案及兑奖图','上海海港对布里兰，中奖']]);
  sheet.getRange('A50:H50').copyFrom(sheet.getRange('A49:H49'),'all');
  sheet.getRange('A50:H50').values=[[new Date('2026-11-24T00:00:00Z'),3,'3/4球','中',1000,1935,'用户方案及兑奖图','上海海港对布里兰，中奖']];
  sheet.getRange('A50:H50').format.rowHeight=21;
  workbook.notes.add({id:'鸿运统计:G50',target:{cell:{sheetName:sheet.name,sheetId:sheet.sheetId,address:'G50'}},authorId:'',createdAt:'',body:{plainText:'用户于 2026-11-25 确认这是昨天购买并中奖的鸿运方案。方案图：11-24 20:15，周二003，亚冠精英，上海海港对布里兰，1场单关，金额1,000元。3球赔率3.40、285注，理论返奖1,938元；4球赔率4.50、215注，理论返奖1,935元。兑奖照片显示合计-1,935.00元、兑奖票数5，按兑奖合计记实收1,935元；450元为画面中的单票派发金额。返奖对应4球档，具体比分未另行核验。'}});
  workbook.recalculate();
  console.log((await workbook.inspect({kind:'table',range:'鸿运统计!A3:G4',include:'values,formulas',tableMaxRows:2,tableMaxCols:7,maxChars:5000})).ndjson);
  console.log((await workbook.inspect({kind:'table',range:'鸿运统计!A49:H50',include:'values,formulas',tableMaxRows:2,tableMaxCols:8,maxChars:5000})).ndjson);
  console.log((await workbook.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:30},summary:'formula errors'})).ndjson);
  const summary=sheet.getRange('A4:G4').values[0];
  const expected=[47,28,19,28/47,3600,5454.7,1854.7];
  for(let i=0;i<expected.length;i++) if(Math.abs(summary[i]-expected[i])>1e-8) throw Error(`Summary mismatch column ${i}: ${summary[i]} != ${expected[i]}`);
  for(const [name,range] of [['summary','A2:G4'],['record','A48:H50']]) {
    const preview=await workbook.render({sheetName:'鸿运统计',range,scale:1,format:'png'});
    await fs.writeFile(`${out}/${name}.png`,new Uint8Array(await preview.arrayBuffer()));
  }
  await fs.writeFile(`${out}/result.json`,JSON.stringify({summary,record:sheet.getRange('A50:H50').values},null,2));
  const result=await SpreadsheetFile.exportXlsx(workbook);
  await result.save(`${out}/佳佳足彩方案记录.xlsx`);
}
