import fs from 'node:fs/promises';
import path from 'node:path';

const read = async p => JSON.parse(await fs.readFile(p,'utf8'));
const marketCol = {HAD:'U', HHAD:'V', TTG:'W', HAFU:'X', CRS:'Y'};

function formalFinished(r, live){
  if(String(r.matchResultStatus)!=='2')return false;
  if(r.poolStatus==='Payout')return true;
  return r.poolStatus===''&&live&&['直播结束','已完成'].includes(live.matchStatusName)&&
    !live.cancelStatus&&!live.sectionsExtra&&!live.sectionsPenalty&&String(live.matchNum)===String(r.matchNum)&&
    live.matchDate===r.matchDate&&live.homeTeamAllName===r.allHomeTeam&&live.awayTeamAllName===r.allAwayTeam&&
    live.sectionsNo1===r.sectionsNo1&&live.sectionsNo999===r.sectionsNo999;
}

// 比分回执和逐玩法开奖分开保存。只接受可以按场号、队伍和比赛状态复核的完场数据。
export async function loadFinals(root,matches){
  const dir=path.join(root,'赛果记录','完场比分');
  const files=(await fs.readdir(dir).catch(e=>{if(e.code==='ENOENT')return [];throw e;})).filter(n=>/^\d{4}-\d{2}-\d{2}\.json$/.test(n)).sort();
  const byMid=new Map();
  for(const name of files){
    const d=await read(path.join(dir,name));if(name!==d.date+'.json')throw Error('完场档案销售日不符');
    const sources=new Map();
    for(const [type,s] of Object.entries(d.sources)){
      const file=path.resolve(root,s.evidence);if(!file.startsWith(path.join(root,'赛果记录')+path.sep))throw Error('无效的回执位置');
      const res=await read(file);if(!res.success)throw Error('比分回执未成功');
      const rows=type==='formal'?res.value.matchResult:res.value;
      sources.set(type,new Map(rows.map(rec=>[String(rec.matchId),rec])));
    }
    for(const [id,v] of Object.entries(d.matches)){
      const key=d.date+'\t'+v.number,m=matches.get(key),s=d.sources[v.source],r=sources.get(v.source)?.get(id);
      const formal=v.source==='formal';
      if(!r||!m||String(m.mid)!==id||v.home!==m.home||v.away!==m.away||v.line!==m.line||r.matchDate!==m.kickoff.slice(0,10)||!String(r.matchNum).endsWith(m.number)||
        (formal?r.allHomeTeam:r.homeTeamAllName)!==m.home||(formal?r.allAwayTeam:r.awayTeamAllName)!==m.away||
        (formal?!formalFinished(r,sources.get('live')?.get(id)):!(r.matchPhaseTcName==='比赛结束'&&['直播结束','已完成'].includes(r.matchStatusName)&&!r.cancelStatus&&!r.sectionsExtra&&!r.sectionsPenalty))||
        !/^\d+:\d+$/.test(v.ht)||!/^\d+:\d+$/.test(v.ft)||v.ht!==r.sectionsNo1||v.ft!==r.sectionsNo999)throw Error('无法验证完场记录 '+d.date+' '+id);
      byMid.set(id,{...v,...s,day:d.date});
    }
  }
  const byKey=new Map();
  for(const [key,m] of matches){
    const final=byMid.get(String(m.mid));
    if(final)byKey.set(key,final);
  }
  return byKey;
}

export async function buildFinalReview({root,sh,finals,s,mSheet,l,gSheets,groups,all,mArr,watchSh,sweep,T}){
  const {col,cv,fo,fmt,ref,quoted,merge,init,title,hd,body,tab,C,dt}=T;
  const src=ref(mSheet.name), shRef=ref(sh.name), headerColor=C.darkteal;
  const header=(sheet,row,start,labels,widths,last)=>{
    const h=sheet.getRangeByIndexes(row-1,start-1,1,labels.length);h.values=[labels];h.format.fill=headerColor;h.format.font.color=C.white;h.format.font.bold=true;h.format.horizontalAlignment='center';
    widths.forEach((w,i)=>{const c=col(start+i);sheet.getRange(c+'1:'+c+last).format.columnWidthPx=w;});
  };
  const judge=(opts,missing=false)=>opts.length?'OR('+opts.map(([k,v])=>{
    const cell=src+marketCol[k];if(!marketCol[k])throw Error('未知玩法 '+k);
    return missing?cell+'{row}=""':'('+cell+'{row}&"")='+quoted(String(v).replaceAll('其它','其他'));
  }).join(',')+')':'FALSE';
  const win=(a,b)=>`IF(${a}>${b},"胜",IF(${a}=${b},"平","负"))`;
  const decide=(m,main,cover=[])=>{
    const row=m.r;
    return (`IF(${src}H${row}="无效","无效",IF(${judge(main)},"命中",IF(${judge(main,true)},"待核对",IF(${judge(cover)},"仅防守",IF(${judge(cover,true)},"待核对","未中")))))`).replaceAll('{row}',String(row));
  };
  const settled=(cell,other)=>`IF(OR(${cell}="命中",${cell}="未中",${cell}="仅防守",${cell}="无效"),${cell},${other})`;
  const ranges=(sheet,c,lo,hi)=>ref(sheet.name)+'$'+c+'$'+lo+':$'+c+'$'+hi;
  const st=(cell,provisional)=>`IF(${cell}="无效","无效",IF(OR(${cell}="命中",${cell}="未中",${cell}="仅防守"),"正式已核",IF(OR(${provisional}="命中",${provisional}="未中",${provisional}="仅防守"),"按比分核对","待核对")))`;
  const link=(sheet,cell,where,text)=>fo(sheet,cell,`HYPERLINK(${quoted(where)},${quoted(text)})`);
  const lastM=4+mArr.length;
  header(mSheet,4,18,['半场比分','比分回执','比分核验时间','胜平负（按比分）','让球结果（按比分）','进球档（按比分）','半全场（按比分）','比分档（按比分）','全场主队进球','全场客队进球','半场主队进球','半场客队进球'],[86,154,134,126,146,133,136,123,112,112,112,112],lastM);
  fmt(mSheet,'T5:T'+lastM,'mm-dd hh:mm');
  cv(mSheet,'A2','北京时间，主队在前。H 列为体彩开奖状态。J 至 N 列保留正式玩法结果，R 列起可查看半场比分、回执和按比分核对的结果。');
  mSheet.getRange('H5:H'+lastM).format.columnWidthPx=112;
  for(const m of mArr){
    const n=m.r,o=finals.get(m.day+'\t'+m.number),isVoid=m.result?.state==='无效';
    if(o){
      if(!m.result){cv(mSheet,'H'+n,'完场待开奖');cv(mSheet,'I'+n,o.ft);}
      else if(!isVoid&&!m.result.ft)cv(mSheet,'I'+n,o.ft);
      cv(mSheet,'R'+n,o.ht);link(mSheet,'S'+n,o.evidence,'查看比分回执');cv(mSheet,'T'+n,dt(o.checked));
    }
    for(const [out,score,home] of [['Z','I',true],['AA','I',false],['AB','R',true],['AC','R',false]]){
      const scoreCell=score+n;
      const segment=home?`LEFT(${scoreCell},FIND(":",${scoreCell})-1)`:`MID(${scoreCell},FIND(":",${scoreCell})+1,LEN(${scoreCell}))`;
      fo(mSheet,out+n,`IF(OR(${scoreCell}="",H${n}="无效"),"",VALUE(${segment}))`);
    }
    const a='Z'+n,b='AA'+n,c='AB'+n,d='AC'+n,u='U'+n,g='G'+n;const none=`COUNT(${a},${b})<2`;
    for(const [out,official,computed] of [
      ['U','J',`IF(${none},"",${win(a,b)})`],['V','K',`IF(OR(${none},NOT(ISNUMBER(${g}))),"",${win(a+'+'+g,b)})`],
      ['W','L',`IF(${none},"",IF(${a}+${b}>=7,"7+",(${a}+${b})&""))`],['X','M',`IF(COUNT(${a},${b},${c},${d})<4,"",${win(c,d)}&${u})`],
      ['Y','N',`IF(${none},"",IF(OR(MAX(${a},${b})<=3,AND(MAX(${a},${b})<=5,MIN(${a},${b})<=2)),I${n},${u}&"其他"))`]
    ]){const officialCell=official+n,officialValue=out==='Y'?`SUBSTITUTE(${officialCell},"其它","其他")`:officialCell;fo(mSheet,out+n,`IF(H${n}="无效","",IF(${officialCell}<>"",${officialValue},${computed}))`);}
  }

  const lastLeg=Math.max(...all.map(p=>p.b));
  header(l,4,12,['完场判定','核对进度'],[102,124],lastLeg);
  cv(l,'J4','正式逐场判定');
  for(const p of all){
    for(const [i,leg] of p.legs.entries()){const n=p.a+i;fo(l,'L'+n,settled('J'+n,decide(leg.m,leg.main,leg.cover)));fo(l,'M'+n,st('J'+n,'L'+n));}
  }

  const start=7,end=start+groups.size-1,total=end+1;
  init(sh,[158,98,91,94,80,82,86,115,120,94,125],total+4);tab(sh,C.teal);
  const dates=[...new Set(mArr.map(m=>m.day))].sort();const period=dates.length===1?dates[0]:dates[0]+' 至 '+dates.at(-1);
  title(sh,11,'各家完场复核','销售日 '+period+'。串关须各场均中，只有防守选项命中单列，迟到单不进入主选命中率。');
  merge(sh,3,1,11,null);fo(sh,'A3',`"赛程内共 "&COUNTA(${src}$B$5:$B$${lastM})&" 场，体彩正式开奖 "&COUNTIF(${src}$H$5:$H$${lastM},"已开奖")&" 场，完场待开奖 "&COUNTIF(${src}$H$5:$H$${lastM},"完场待开奖")&" 场。未公布玩法的比赛按常规时间比分核对。"`);
  sh.getRange('A3:K3').format.fill=C.amber;
  merge(sh,4,1,3,null);link(sh,'A4',"#'赛程赛果'!A1",'查看比分和体彩回执');merge(sh,4,4,7,null);link(sh,'D4',"#'逐场判定'!A1",'查看每一场的预测与比分');merge(sh,4,8,11,null);link(sh,'H4',"#'各家总览'!A1",'返回各家总览');
  merge(sh,5,1,11,null);fo(sh,'A5',`"赛前 "&B${total}&" 单，主选命中 "&C${total}&" 单，仅防守 "&D${total}&" 单，未中 "&E${total}&" 单。"`);sh.getRange('A5:K5').format.fill=C.pale;sh.getRange('A5:K5').format.font.bold=true;
  hd(sh,6,['来源','赛前方案','主选命中','仅防守','未中','待核对','无效','主选命中率','其中正式已核','迟到单','赛前表现']);body(sh,start,end,'K');sh.freezePanes.freezeRows(6);
  let row=start;
  for(const [group,arr] of groups){
    const fsheet=gSheets.get(group),max=4+arr.length,n=row++;
    header(fsheet,4,17,['完场整单判定','核对进度'],[121,118],max);cv(fsheet,'G4','正式整单赛果');
    merge(fsheet,1,11,15,null);link(fsheet,'K1',"#'完场复核'!A"+n,'查看各家完场成绩');
    merge(fsheet,2,11,15,null);link(fsheet,'K2',"#'"+group.replaceAll("'","''")+"'!Q4",'查看本家每单的完场判定');
    for(const p of arr){const r=p.r,rr=ranges(l,'L',p.a,p.b);let v='"命中"';
      for(const label of ['仅防守','未中','待核对','无效'])v=`IF(COUNTIF(${rr},${quoted(label)})>0,${quoted(label)},${v})`;
      fo(fsheet,'Q'+r,settled('G'+r,v));fo(fsheet,'R'+r,st('G'+r,'Q'+r));
    }
    link(sh,'A'+n,"#'"+group.replaceAll("'","''")+"'!Q4",group);
    const sample=ranges(fsheet,'F',5,max),obs=ranges(fsheet,'Q',5,max),off=ranges(fsheet,'R',5,max);
    fo(sh,'B'+n,`COUNTIF(${sample},"赛前")`);fo(sh,'J'+n,`COUNTIF(${sample},"迟到")`);
    for(const [c,v] of [['C','命中'],['D','仅防守'],['E','未中'],['G','无效']])fo(sh,c+n,`COUNTIFS(${sample},"赛前",${obs},"${v}")`);
    fo(sh,'F'+n,`B${n}-SUM(C${n}:E${n})-G${n}`);fo(sh,'H'+n,`IF(SUM(C${n}:E${n})=0,"",C${n}/SUM(C${n}:E${n}))`);fo(sh,'I'+n,`COUNTIFS(${sample},"赛前",${off},"正式已核")`);
    fo(sh,'K'+n,`IF(B${n}=0,"无赛前单",IF(F${n}>0,"尚有待核",IF(G${n}=B${n},"无有效单",IF(C${n}=B${n}-G${n},"主选全中",IF(E${n}=B${n}-G${n},"全部未中",IF(D${n}=B${n}-G${n},"仅防守","有中有失"))))))`);
  }
  cv(sh,'A'+total,'全部来源');for(const c of ['B','C','D','E','F','G','I','J'])fo(sh,c+total,`SUM(${c}${start}:${c}${end})`);
  fo(sh,'H'+total,`IF(SUM(C${total}:E${total})=0,"",C${total}/SUM(C${total}:E${total}))`);fmt(sh,'H'+start+':H'+total,'0.0%');const tb=sh.getRange('A'+total+':K'+total);tb.format.fill=C.pale;tb.format.font.bold=true;
  const classRange=sh.getRange('K'+start+':K'+end);
  for(const [label,fill,color] of [['主选全中',C.pale,C.darkteal],['全部未中',C.pink,C.red],['无赛前单',C.amber,C.amberInk]])classRange.conditionalFormats.add('expression',{formula:'$K'+start+'='+quoted(label),format:{fill,font:{color}}});
  merge(sh,total+2,1,11,'按比分核对也包含未开售玩法的预测方向。正式统计及模拟金额仍以对应玩法开奖为准。点来源名可查看每单。');
  fo(s,'A6',`HYPERLINK("#'完场复核'!A1","查看完场复核　赛前主选 "&${shRef}C${total}&" 中 / "&${shRef}B${total}&" 单，仅防守 "&${shRef}D${total}&" 单，未中 "&${shRef}E${total}&" 单")`);
  // 首页先给出各家的完场结论。正式已核仍按每单所涉玩法独立计数。
  const homeTotal=total+1;
  header(s,7,24,['正式主选中','正式仅防守','正式未中','正式主选率'],[104,104,95,110],homeTotal);
  for(let n=start;n<=end;n++){
    const r=n+1;
    for(const [from,to,fc] of [['F','X','C'],['G','Y','D'],['H','Z','E']]){
      const original=s.getRange(from+r).formulas[0][0];s.getRange(to+r).formulas=[[original]];
      fo(s,from+r,shRef+fc+n);
    }
    fo(s,'E'+r,'SUM(X'+r+':Z'+r+')');
    fo(s,'AA'+r,'IF(E'+r+'=0,"",X'+r+'/E'+r+')');
    fo(s,'I'+r,'IF(SUM(F'+r+':H'+r+')=0,"",F'+r+'/SUM(F'+r+':H'+r+'))');
    if((n-start)%2===1)s.getRange('X'+r+':AA'+r).format.fill=C.line;
  }
  for(const c of ['X','Y','Z'])fo(s,c+homeTotal,'SUM('+c+(start+1)+':'+c+(end+1)+')');
  fo(s,'AA'+homeTotal,'IF(E'+homeTotal+'=0,"",X'+homeTotal+'/E'+homeTotal+')');
  fo(s,'I'+homeTotal,'IF(SUM(F'+homeTotal+':H'+homeTotal+')=0,"",F'+homeTotal+'/SUM(F'+homeTotal+':H'+homeTotal+'))');
  fmt(s,'AA'+(start+1)+':AA'+homeTotal,'0.0%');
  const formalTotal=s.getRange('X'+homeTotal+':AA'+homeTotal);formalTotal.format.fill=C.pale;formalTotal.format.font.bold=true;
  for(const [c,t,w] of [['E','正式已核',86],['F','完场主选中',100],['G','完场仅防守',100],['H','完场未中',94],['I','完场主选率',110],['J','待正式核',92]]){
    cv(s,c+'7',t);s.getRange(c+'7:'+c+homeTotal).format.columnWidthPx=w;
  }
  cv(s,'G4','完场已核赛前单');fo(s,'G5','SUM(F'+homeTotal+':H'+homeTotal+')');
  cv(s,'J4','其中体彩正式已核');fo(s,'J5','E'+homeTotal);
  cv(s,'A'+(homeTotal+2),'完场主选率 = 主选全中 ÷ 完场已核。正式玩法明细已出的单数见 E 列，其中的胜负明细在 X 至 AA 列。');
  s.getRange('A6:J6').format.font.color=C.blue;
  if(watchSh){merge(watchSh,3,10,14,null);link(watchSh,'J3',"#'完场复核'!A1",'查看各家完场成绩（含待开奖）');}

  // 扫盘中的次选、比分、进球与半全场单独复核，继续以首选计入各家主表。
  if(sweep?.worksheet&&sweep.rows.size){
    const ss=sweep.worksheet,byMatch=new Map(mArr.map(m=>[m.day+'\t'+m.number,m]));
    const seen=new Set();const folder=path.join(root,'扫盘记录');
    const loc={primary:'AI',backup:'AJ',goals:'AK',halves:'AL',scores:'AM'};
    const first=Math.min(...sweep.rows.values()),last=Math.max(...sweep.rows.values());
    header(ss,first-1,35,['主推完场判定','次选完场判定','进球完场判定','半全场完场判定','比分完场判定','完场覆盖判定'],[120,120,120,128,120,120],last);
    for(const file of (await fs.readdir(folder)).filter(n=>n.endsWith('.json')).sort()){
      const pack=await read(path.join(folder,file));for(const p of pack.rows){const key=[p.group,p.date,p.number].join('|'),r=sweep.rows.get(key);if(!r||seen.has(key)||p.date<pack.batch)continue;seen.add(key);const m=byMatch.get(p.date+'\t'+p.number);
        const original={primary:'G',backup:'I',goals:'K',halves:'M',scores:'O'};
        for(const [k,c] of Object.entries(loc))if(p.options[k].length)fo(ss,c+r,settled(original[k]+r,decide(m,p.options[k])));
        const cols=(p.group==='指导员初盘'?['primary','backup']:['primary','goals','halves','scores']).filter(k=>p.options[k].length).map(k=>loc[k]+r);
        const has=x=>'OR('+cols.map(c=>c+'='+quoted(x)).join(',')+')';fo(ss,'AN'+r,`IF(${has('命中')},"命中",IF(${has('无效')},"无效",IF(${has('待核对')},"待核对","未中")))`);
      }
    }
    const z=sh.getRange('A'+(total+4)+':G'+(total+4));z.merge();cv(sh,'A'+(total+4),'两家扫盘的赛前分项');z.format.font.bold=true;z.format.font.color=C.white;z.format.fill=C.deep;z.format.rowHeight=28;
    const labels=[['指导员初盘','首选','AI'],['指导员初盘','次选','AJ'],['指导员初盘','比分','AM'],['指导员初盘','首选或次选','AN'],['辉辉竞足扫盘','胜平负栏','AI'],['辉辉竞足扫盘','总进球','AK'],['辉辉竞足扫盘','半全场','AL'],['辉辉竞足扫盘','比分','AM'],['辉辉竞足扫盘','任一玩法','AN']];
    hd(sh,total+5,['来源','玩法','命中','未中','待核对','无效','命中率']);
    for(const [i,[g,label,c]] of labels.entries()){const r=total+6+i;cv(sh,'A'+r,g);cv(sh,'B'+r,label);for(const [to,value] of [['C','命中'],['D','未中'],['E','待核对'],['F','无效']])fo(sh,to+r,`COUNTIFS(${ranges(ss,'A',first,last)},A${r},${ranges(ss,'E',first,last)},"赛前",${ranges(ss,c,first,last)},"${value}")`);fo(sh,'G'+r,`IF(C${r}+D${r}=0,"",C${r}/(C${r}+D${r}))`);}
    body(sh,total+6,total+5+labels.length,'G');fmt(sh,'G'+(total+6)+':G'+(total+5+labels.length),'0.0%');sh.getRange('A'+(total+6)+':G'+(total+5+labels.length)).format.rowHeight=23;
    link(sh,'H'+(total+4),"#'扫盘分项'!AI"+(first-1),'逐场查看各玩法');
  }
  return {total};
}
