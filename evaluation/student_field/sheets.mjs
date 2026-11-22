import fs from 'node:fs/promises';
import path from 'node:path';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';
const [spec,dir,preview]=process.argv.slice(2);
const items=JSON.parse(await fs.readFile(spec,'utf8'));
for(const [i,item] of items.entries()){
  const wb=Workbook.create();
  const sh=wb.worksheets.add('이수내역');
  const end=String.fromCharCode(64+item.headers.length);
  const area=sh.getRange('A1:'+end+(item.rows.length+1));area.values=[item.headers,...item.rows];
  sh.getRange('A1:'+end+'1').format={fill:'#204563',font:{bold:true,color:'#FFFFFF'},rowHeight:23};
  for(const [col,h] of item.headers.entries()){
    const label=String.fromCharCode(65+col);
    sh.getRange(label+'1:'+label+(item.rows.length+1)).format.columnWidth=/과목명|교과목명/.test(h)?53:/구분/.test(h)?20:15;
  }
  sh.freezePanes.freezeRows(1);
  if(i===0 && preview){
    const image=await wb.render({sheetName:'이수내역',range:'A1:'+end+'9',scale:1,format:'png'});
    await fs.writeFile(preview,new Uint8Array(await image.arrayBuffer()));
  }
  const file=await SpreadsheetFile.exportXlsx(wb);
  await file.save(path.join(dir,item.id+'.xlsx'));
}
console.log('exported',items.length);
