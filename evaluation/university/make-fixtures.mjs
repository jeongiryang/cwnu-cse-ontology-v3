import fs from "node:fs/promises";
import path from "node:path";
import { createHash } from "node:crypto";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const directory = path.resolve(process.argv[2]);
const specs = JSON.parse(await fs.readFile(path.join(directory, "sheet-specs.json"), "utf8"));
const output = path.join(directory, "fixtures");
await fs.mkdir(output, { recursive: true });
const sheets = {};
for (const [id, spec] of Object.entries(specs)) {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add("이수내역");
  sheet.getRange("A1:E2").values = spec.rows;
  const head = sheet.getRange("A1:E1");
  head.format.fill = "#203F53";
  head.format.font.color = "#FFFFFF";
  head.format.font.bold = true;
  head.format.rowHeight = 23;
  sheet.getRange("A:A").format.columnWidth = 15;
  sheet.getRange("B:B").format.columnWidth = 39;
  sheet.getRange("C:E").format.columnWidth = 16;
  const filename = path.join(output, id + ".xlsx");
  await (await SpreadsheetFile.exportXlsx(workbook)).save(filename);
  if (process.argv[3] && id === Object.keys(specs)[0]) {
    const preview = await workbook.render({sheetName:"이수내역",range:"A1:E2",scale:1.5,format:"png"});
    await fs.writeFile(process.argv[3], new Uint8Array(await preview.arrayBuffer()));
  }
  sheets[id] = {
    id, file:"evaluation/university/fixtures/"+id+".xlsx",
    sha256:createHash("sha256").update(await fs.readFile(filename)).digest("hex"),
    form:{year:"2026",department:spec.department,track:"단일전공",admission:"일반",mode:"transcript",complete:"true"},
    expected:"미충족",rules:{total:{earned:spec.total_earned,required:spec.required_total}}
  };
}
await fs.writeFile(path.join(directory,"sheets.json"),JSON.stringify(sheets,null,2)+"\n");
console.log(Object.keys(sheets).length+" synthetic workbook fixtures");
