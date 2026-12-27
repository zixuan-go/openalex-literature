import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const mods=path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules');
const req=createRequire(import.meta.url);
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(req.resolve('@oai/artifact-tool',{paths:[mods,path.dirname(mods)]})).href);
const dir=path.resolve(process.argv[2],'results');
const load=name=>JSON.parse(fs.readFileSync(path.join(dir,name+'.json'),'utf8').replace(/^\uFEFF/,''));
const s=load('summary'), ps=load('shortlist'), all=load('catalog'), rubric=load('rubric');
const callsFile=path.join(dir,'../calls.jsonl');
const calls=fs.existsSync(callsFile)?fs.readFileSync(callsFile,'utf8').split(/\r?\n/).filter(x=>x.trim()).map(x=>JSON.parse(x)):[];
const scenarios=Object.entries(rubric.scenarios);
const selected=rubric.scenarios[rubric.scenario];
const sections={R:'研究相关性',Q:'学术可信度',V:'科研价值'};
const dimensions=Object.entries(rubric.dimensions).flatMap(([group,entries])=>
    Object.entries(entries).map(([key,[name,w]])=>({group,key,name,w})));
const checks=Object.entries(rubric.checks||{});
const link=p=>p.doi?'https://doi.org/'+p.doi:p.oa?'https://openalex.org/'+p.oa:p.s2?'https://www.semanticscholar.org/paper/'+p.s2:'';
const types={article:'文章','journal-article':'期刊文章','conference-paper':'会议论文','proceedings-article':'会议论文',review:'综述',dissertation:'学位论文','book-chapter':'书籍章节',report:'研究报告',preprint:'预印本','data-paper':'数据论文',unknown:'类型待核实'};
const kind=k=>types[k]||k||types.unknown;
const verified=p=>Boolean(p.local?.length);
const missing=ps.filter(p=>!verified(p));
const note=p=>p.notes?.at(-1)||{};
const notes=all.filter(p=>p.notes?.length);
const flags=all.filter(p=>p.flags?.length||p.media?.length||p.retracted);
const basis=q=>q.basis==='fulltext'?'全文复核':'初筛估计';
const safe=x=>{
  if(x===undefined||x===null)return null;
  if(typeof x==='number'||typeof x==='boolean')return x;
  let v=typeof x==='object'?JSON.stringify(x):String(x);
  v=v.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g,'').replace(/^(\s*[=+@-])/,"'$1");
  if(v.length>32767)throw new Error('Excel cell exceeds 32767 characters. Preserve full record in JSON.');
  return v;
};
const wb=Workbook.create(), previews=[];
const navy='#123450',teal='#126564',pale='#EFF6F7',ink='#173653';
const font=(bold=false,color=ink,size=10)=>({name:'Microsoft YaHei',size,color,bold});
function band(range,fill=navy){
  range.format.fill=fill;range.format.font=font(true,'#FFFFFF');
  range.format.horizontalAlignment='center';range.format.verticalAlignment='center';
  range.format.wrapText=true;range.format.borders={insideVertical:{style:'thin',color:'#FFFFFF'}};
}
function heightFor(row,widths,base){
  const lines=Math.max(...row.map((cell,i)=>{
    if(typeof cell!=='string')return 1;
    const units=cell.replace(/[^\x00-\x7F]/g,'aa').length;
    return Math.ceil(units*7.75/(widths[i]-11))+(cell.match(/\n/g)||[]).length;
  }));
  return Math.min(402,Math.max(base,16*lines+9));
}
function sheet(name,id,cols,rows,preview,{height=43,head=33,freeze=1}={}) {
  const sh=wb.worksheets.add(name);sh.showGridLines=false;
  const n=rows.length+1,m=cols.length,ws=cols.map(x=>x[1]);
  const r=sh.getRangeByIndexes(0,0,n,m);
  r.values=[cols.map(x=>x[0]),...rows].map(row=>row.map(safe));
  r.format.font=font();r.format.verticalAlignment='center';r.format.wrapText=true;
  cols.forEach(([,w,f],i)=>{
    sh.getCell(0,i).format.columnWidthPx=w;
    if(rows.length){
      const body=sh.getRangeByIndexes(1,i,rows.length,1);
      if(f)body.setNumberFormat(f);
      if(w<=140)body.format.horizontalAlignment='center';
    }
  });
  if(rows.length){
    const t=sh.tables.add(r,true,id);
    t.style='TableStyleLight1';t.showFilterButton=true;
    rows.forEach((row,i)=>{
      const line=sh.getRangeByIndexes(i+1,0,1,m);
      line.format.fill=i%2?pale:'#FFFFFF';
      line.format.rowHeight=heightFor(row.map(safe),ws,height);
    });
  }
  const h=sh.getRangeByIndexes(0,0,1,m);
  band(h);h.format.rowHeight=head;
  sh.freezePanes.freezeRows(1);
  if(freeze)sh.freezePanes.freezeColumns(freeze);
  previews.push([name,preview]);
  return sh;
}
function warning(sh,range,text){
  if(!ps.length)return;
  sh.getRange(range).conditionalFormats.add('containsText',{text,format:{fill:'#FDEFD6',font:{color:'#7C420C',bold:true}}});
}
const start=wb.worksheets.add('研究概览');
start.tabColor=navy;start.showGridLines=false;
const last=ps.length+1;
const candidates=sheet('候选文献','Candidates',[
  ['阅读顺位',95,'0'],['编号',72,'0'],['标题',438],['阅读优先分',114,'0.00'],['相关性 R',97,'0.00'],['可信度 Q',97,'0.00'],['科研价值 V',110,'0.00'],['证据等级',100],['评分依据',110],
  ['同行评审',133],['出版类型',136],['本地全文',109],['建议用途',260],['入选原顺位',126,'0'],['年份',82,'0'],['期刊或会议',314],['原文链接',350],['开放地址',375],['主题',300],
  ['初筛主题分',115,'0'],['方法词匹配',115,'0'],['问题重合',109,'0'],['OpenAlex 引用',148,'#,##0'],['Semantic Scholar 引用',185,'#,##0'],['高影响力引用',142,'#,##0'],['年均引用',110,'0.00'],['命中来源',250]
],ps.map((p,i)=>{
  const q=p.rqv;
  return [i+1,p.pid,p.title,q.priority,q.R,q.Q,q.V,q.grade,basis(q),q.peer,kind(q.kind),verified(p)?'已校验':'待获取',q.route,q.discovery_position,p.year,p.journal,link(p),p.open_url,p.tags.join('、'),p.relevance,p.transfer,p.overlap,p.citations,p.s2_citations,p.influential,p.annual,p.sources.join(', ')];
}),'A1:L6',{height:58,freeze:2});
candidates.tabColor=navy;
warning(candidates,'J2:J'+last,'预印本');
warning(candidates,'L2:L'+last,'待获取');
if(ps.length)candidates.getRange('H2:H'+last).conditionalFormats.addCustom('=$H2="D"',{fill:'#FBE5E2',font:{color:'#9F3129',bold:true}});
const positions=sheet('分场景顺位','Priorities',[
  ['编号',78,'0'],['标题',406],...scenarios.map(([,x])=>[x.label+' 顺位',156,'0']),
  ...scenarios.map(([,x])=>[x.label+' 优先分',156,'0.00']),['评分依据',120]
],ps.map(({pid,title,rqv:q})=>[pid,title,...scenarios.map(([k])=>q.positions?.[k]),...scenarios.map(([k])=>q.priorities?.[k]),basis(q)]),'A1:H6',{head:42,height:56});
positions.tabColor=teal;
const evidence=sheet('证据核查','Evidence',[
  ['编号',78,'0'],['标题',374],['同行评审',135],['核查后类型',132],['原始类型',144],['核查说明',426],['核查来源',450],['评估状态',126],['证据等级',110],['原文链接',332],
  ['作者核查来源',368],['补充题录来源',460],
  ...dimensions.map(({group,name})=>[group+' '+name,175,'0.00'])
],ps.map(({pid,title,rqv:q,...p})=>[pid,title,q.peer,kind(q.kind),p.kind||'缺失',q.note,q.source,q.Q==null?'待评估':'已评分',q.grade,link(p),
 q.publication_check?.authors_url,
 [...new Set(q.publication_check?.sources||[])].filter(url=>url&&![q.source,link(p),q.publication_check?.authors_url].includes(url)).join('\n'),
 ...dimensions.map(({group,key})=>q.dimensions?.[group]?.[key])]),'A1:F5',{head:42,height:60});
warning(evidence,'C2:C'+last,'预印本');
const appraisalRows=[];
for(const p of all) {
  const q=p.rqv;
  if(!q?.assessment)continue;
  const a=q.assessment;
  const append=(label,field,value,detail,url=link(p))=>
    appraisalRows.push([p.pid,a.pages,label,field,value,detail,p.title,a.reviewer,url]);
  append('全文评价','可信度 Q，证据等级 '+q.grade,q.Q,a.grade_reason);
  append('全文评价','主要发现',null,a.finding);
  append('全文评价','适用范围与局限',null,a.limitations);
  if(a.critical_issue)append('全文评价','严重问题',null,a.critical_issue);
  append('阅读依据','相关性 R',q.R,a.relevance_reason);
  append('阅读依据','科研价值 V',q.V,a.value_reason);
  for(const [key,[name]] of Object.entries(rubric.dimensions.Q))
    append('可信度分项',name,q.dimensions.Q[key],a.evidence[key],key==='independent'&&a.independent_url||link(p));
  for(const [key,question] of checks)append('专项核查',question,null,a.checks[key]);
}
if(appraisalRows.length){
  const detail=sheet('全文评价','Appraisals',[
    ['编号',75,'0'],['PDF 页码',104],['评价内容',132],['核查项目',255],['评分',87,'0.00'],['评价依据与结论',632],['标题',416],['复核人',273],['来源',362]
  ],appraisalRows,'A1:F'+Math.min(appraisalRows.length+1,17),{height:50});
  detail.tabColor=teal;
  detail.getRange('C2:C'+(appraisalRows.length+1)).conditionalFormats.add('containsText',{text:'专项核查',format:{fill:'#DCEAF9',font:{color:navy,bold:true}}});
}
const status={include:'纳入',exclude:'排除',review:'待复核'};
sheet('阅读记录','ReadingNotes',[
 ['编号',80,'0'],['标题',400],['阅读范围',112],['PDF 页码',111],['筛选决定',110],['笔记评分',112,'0.00'],['研究发现',397],['与课题的关系',389],['原文链接',370]
],notes.map(p=>[p.pid,p.title,note(p).basis==='fulltext'?'全文选页':'摘要',note(p).pages,status[note(p).decision],note(p).review_score,note(p).finding,note(p).comparison,link(p)]),'A1:G5',{height:63});
sheet('待获取全文','AccessQueue',[
 ['编号',78,'0'],['标题',423],['年份',84,'0'],['原文链接',342],['开放地址',141],['候选地址',387]
],missing.map(p=>[p.pid,p.title,p.year,link(p),p.open_url?'有，待复查':'尚未确认',p.open_url]),'A1:F6',{height:58});
sheet('作者与摘要','Abstracts',[
 ['编号',78,'0'],['标题',344],['作者',325],['摘要',1450],['原文链接',358]
],ps.map(p=>[p.pid,p.title,p.authors.join('、'),p.abstract,link(p)]),'A1:D3',{height:73});
sheet('版本复核','VersionChecks',[
 ['编号',78,'0'],['标题',420],['DOI',301],['核查原因',284],['来源',347]
],flags.map(p=>[p.pid,p.title,p.doi,[...p.flags,...p.media,...(p.retracted?['撤稿标记']:[])].map(x=>({'possible version':'疑似同一研究的不同版本','slides-review':'疑似演示文稿，需复核'})[x]||x).join('、'),link(p)]),'A1:E5',{height:52});
sheet('检索与调用','Queries',[
 ['步骤',170],['状态',114],['库内匹配',108,'#,##0'],['返回条数',110,'#,##0'],['检索式或路径',511],['筛选条件',335],['时间（UTC）',217,'yyyy-mm-dd hh:mm:ss']
],calls.map(x=>[x.name,x.status,x.matched,x.returned,x.params?.search||x.params?.query||x.path,x.params?.filter||x.params?.year||'',x.time?Date.parse(x.time)/86400000+25569:null]),'A1:G5',{height:53});

const candidateStats=[
 ['候选文献',ps.length,'参与各场景排序的同一组文献。表中编号对应文献库记录，顺位随用途变化。',"COUNT('候选文献'!B2:B"+last+")"],
 ['已校验全文',ps.length-missing.length,'已核验文档与题录的对应关系。全文入库与完成学术评价分开统计。',"COUNTIFS('候选文献'!L2:L"+last+',"已校验")'],
 ['待获取全文',missing.length,'可在“待获取全文”中查看入口。缺少可下载文件时，访问权限仍需核实。',"COUNTIFS('候选文献'!L2:L"+last+',"待获取")'],
 ['同行评审已确认',ps.filter(p=>p.rqv.peer==='已确认').length,'仅统计有评审证据的记录。开放地址、出版类型、期刊名称和被引量均无法单独证明同行评审。',"COUNTIFS('候选文献'!J2:J"+last+',"已确认")'],
 ['评审状态未核实',ps.filter(p=>p.rqv.peer==='未核实').length,'现有材料不足以确认或排除该版本接受过同行评审。',"COUNTIFS('候选文献'!J2:J"+last+',"未核实")'],
 ['预印本',ps.filter(p=>p.rqv.peer==='预印本').length,'预印本单独列示。引用时需核查后续正式版本及其评审情况。',"COUNTIFS('候选文献'!J2:J"+last+',"预印本")'],
 ['明确未经评审',ps.filter(p=>p.rqv.peer==='未同行评审').length,'仅统计有证据表明该版本未接受同行评审的文献。',"COUNTIFS('候选文献'!J2:J"+last+',"未同行评审")'],
 ['已评估可信度 Q',ps.filter(p=>Number.isFinite(p.rqv.Q)).length,appraisalRows.length?'评价依据、页码及局限见“全文评价”。复核记录与分项评分需结合原文解读。':'Q 需逐项核查理论、实验等证据。已读摘要或已核对个别页码仍可能缺少评分依据。',"COUNT('候选文献'!F2:F"+last+")"],
 ['可信度待评估',ps.filter(p=>p.rqv.Q==null).length,'空白 Q 表示没有可信度评分。初筛按场景中可用的 R 和 V 权重归一化计算阅读优先分。','B5-B12'],
];
const projectStats=[
 ['检索命中记录',s.records,'本次经年份及条数筛选的观测，包含重复命中。每次调用的返回条数见“检索与调用”。'],
 ['本轮独立文献',s.unique_in_run,'依据 DOI 及两库编号合并。疑似不同版本保留待核对。'],
 ['项目累计文献',s.library,'本轮首次入库 '+s.new+' 篇。统计范围以本次导出的项目目录为准。'],
 ['可读摘要',s.abstracts,'缺失摘要的文献保留在库中。'],
 ['有阅读笔记的文献',s.reviewed,'含排除项。“阅读记录”列示各条文献最近的笔记，笔记评分与 Q 分开保存。'],
 ['已校验全文',s.verified,'含候选集以外的文献。另有 '+s.flagged_media+' 条材料需复核。'],
 ['出版信息比对',s.crossref_checked,'通过 Crossref 比对题名与 DOI 的文献数。'],
 ['关系记录',s.relations,'按来源保存引用和相似推荐。同一对论文可能被两库分别记录。']
];
function widths(sh,ws){ws.forEach((v,i)=>{sh.getCell(0,i).format.columnWidthPx=v})}
function block(sh,r,headers,rows){
  const m=headers.length;
  const data=sh.getRangeByIndexes(r-1,0,rows.length+1,m);
  data.values=[headers,...rows].map(row=>row.slice(0,m).map(safe));
  data.format.font=font();data.format.wrapText=true;data.format.verticalAlignment='center';data.format.rowHeight=28;
  for(let i=1;i<rows.length;i+=2)sh.getRangeByIndexes(r+i,0,1,m).format.fill=pale;
  band(sh.getRangeByIndexes(r-1,0,1,m));
}
function title(sh,text,width) {
  sh.getRange('A1').format.rowHeight=10;
  const r=sh.getRangeByIndexes(1,0,1,width);
  r.format.rowHeight=30;r.format.font=font(true,navy,15);
  sh.getRange('A2').values=[[text]];
  r.format.borders={bottom:{style:'thin',color:teal}};
}
widths(start,[245,106,735]);
title(start,'文献筛选与证据复核',3);
start.getRange('C2').values=[[safe(s.project+'    '+s.run+'    '+s.time.slice(0,10)+' UTC')]];
start.getRange('C2').format.font=font(false,teal,11);start.getRange('C2').format.horizontalAlignment='right';
start.getRange('A3').format.rowHeight=9;
block(start,4,['候选集','篇数','阅读场景    '+selected.label],candidateStats);
if(ps.length)start.getRange('B5:B13').formulas=candidateStats.map(row=>['='+row[3]]);
start.getRange('B5:B13').format.font=font(true,teal,12);
start.getRange('B5:B13').setNumberFormat('#,##0');
start.getRange('A5:C13').format.rowHeight=32;
block(start,15,['项目统计','数量','统计范围'],projectStats);
start.getRange('B16:B23').setNumberFormat('#,##0');
const groupRows=Object.entries(s.groups).map(([k,v])=>[k,v]);
if(groupRows.length)block(start,25,['主题','篇数'],groupRows);
start.getRange('C25').values=[['主题命中与阅读顺位']];
band(start.getRange('C25'));
const explanations=[
  '每篇候选文献可命中多个主题，各主题篇数不能相加作为候选总数。',
  '阅读优先分衡量阅读顺序。初筛使用题名和摘要估计 R、V，各项取值范围为 0 至 100。',
  '同一主题命中题名记 100 分，仅命中摘要记 76 分。未命中记 0 分。分项取所含主题的平均值。',
  '完整复核后，按场景对 R、Q、V 加权。分项权重、证据等级及排序规则见“评分规则”。',
  '系统综述、理论依据、对比方法和正式引用先按证据分组，再在组内按优先分排序。',
  '初次探索和创新性查重按优先分排序。D 级文献不进入候选集，保留在项目目录中供核查。',
  '引用次数按来源分列。年均引用为引用次数除以自发表年份起的年数，包含发表当年。'
];
const lastRow=25+Math.max(explanations.length,groupRows.length);
start.getRange('C26:C'+(25+explanations.length)).values=explanations.map(v=>[v]);
start.getRange('C26:C'+lastRow).format.font=font();
start.getRange('C26:C'+lastRow).format.verticalAlignment='center';
start.getRange('C26:C'+lastRow).format.wrapText=true;
start.getRange('C26:C'+lastRow).format.rowHeight=32;
for(let i=27;i<=lastRow;i+=2)start.getRange('C'+i).format.fill=pale;
start.getRange('B5:B'+lastRow).format.horizontalAlignment='center';
previews.unshift(['研究概览','A1:C'+lastRow]);

const rules=wb.worksheets.add('评分规则');rules.showGridLines=false;rules.tabColor='#607A8E';
widths(rules,[248,182,132,139,458]);
title(rules,'阅读优先级与证据等级',5);
block(rules,4,['研究用途','相关性 R','可信度 Q','科研价值 V','阅读顺位的确定方式'],
 scenarios.map(([k,v])=>[v.label,...v.weights.map(w=>w/100), (k===rubric.scenario?'当前场景。':'')+(['explore','novelty'].includes(k)?'按阅读优先分排序。':'先按证据分组，各组内按优先分排序。')]));
rules.getRange('B5:D'+(4+scenarios.length)).setNumberFormat('0%');
let row=6+scenarios.length;
const aliases={'@accuracy':'误差与区间指标','@comparison':'验证与比较','@theory':'理论与模型'};
block(rules,row,['评价维度','分项','权重','分值范围','初筛词组或复核依据'],
 dimensions.map(({group,key,name,w})=>[group+'  '+sections[group],name,w/100,'0 至 100',group==='Q'?'核查全文、出版状态和外部证据':rubric.signals?.[key]?.map(k=>aliases[k]||k).join('、')||'未设置词组，初筛时按其他有效分项归一化']));
rules.getRange('C'+(row+1)+':C'+(row+dimensions.length)).setNumberFormat('0%');
rules.getRange('B'+(row+1)+':B'+(row+dimensions.length)).format.rowHeight=35;
row+=dimensions.length+2;
const gradeRows=[
 ['待评估','补充核查','未完成','依出版记录','尚未完成全文评价。按评审证据与版本区分阅读顺位。'],
 ['S','核对适用条件','已完成','已确认','发表载体、理论及实验依据充分，有独立验证。'],
 ['A','重点精读','已完成','已确认','方法严谨，验证充分。'],
 ['B','限定条件','已完成','已确认','正式发表，验证存在局限。'],
 ['C','保留线索','已完成','依出版记录','预印本、报告或评审状态待核实，主要用于查新和方法参考。'],
 ['D','批判性分析','按证据判断','依出版记录','存在严重方法或证据问题，或有撤稿记录。']
];
block(rules,row,['证据等级','使用建议','全文评价','同行评审','主要依据'],gradeRows);
rules.getRange('C'+(row+1)+':C'+(row+gradeRows.length)).format.rowHeight=39;
rules.getRange('B5:D10').format.horizontalAlignment='center';
rules.getRange('C13:D'+(row+gradeRows.length)).format.horizontalAlignment='center';
previews.push(['评分规则','A1:E'+(row+gradeRows.length)]);
wb.recalculate();
const counts=start.getRange('B5:B13').values.flat();
if(counts.some((n,i)=>n!==candidateStats[i][1])||ps.length!==s.shortlisted||new Set(ps.map(p=>p.pid)).size!==ps.length)throw new Error('Shortlist totals disagree with the catalog: '+JSON.stringify(counts));
const reviewDir=process.env.LITERATURE_XLSX_PREVIEW;
if(reviewDir) {
  fs.mkdirSync(reviewDir,{recursive:true});
  const inspection=await wb.inspect({kind:'table',range:'研究概览!A4:C13',include:'values,formulas',tableMaxRows:10,tableMaxCols:3});
  const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:40}});
  fs.writeFileSync(path.join(reviewDir,'inspection.ndjson'),inspection.ndjson+'\n'+errors.ndjson);
  for(const [sheetName,range] of previews) {
    const image=await wb.render({sheetName,range,format:'png',scale:1});
    fs.writeFileSync(path.join(reviewDir,sheetName+'.png'),new Uint8Array(await image.arrayBuffer()));
  }
}
const output=await SpreadsheetFile.exportXlsx(wb);
await output.save(path.join(dir,'Literature.xlsx'));
