import { readFile, writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { createHash } from "node:crypto";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const directory = path.resolve(process.argv[2]);
const preview = process.argv[3];
const fixturePrefix = process.argv[4] ?? "evaluation/audit_split/fixtures";
const specs = JSON.parse(await readFile(path.join(directory, "sheet-specs.json"), "utf8"));
const output = path.join(directory, "fixtures");
await mkdir(output, {recursive: true});
const sheets = {};
for (const [id, spec] of Object.entries(specs)) {
  const wb = Workbook.create();
  const sheet = wb.worksheets.add(spec.form.mode === "list" ? "이수목록" : "이수내역");
  const end = String.fromCharCode(64 + spec.rows[0].length);
  sheet.getRange(`A1:${end}${spec.rows.length}`).values = spec.rows;
  const head = sheet.getRange(`A1:${end}1`);
  head.format.fill = "#24465b";
  head.format.font.color = "#ffffff";
  head.format.font.bold = true;
  head.format.rowHeight = 23;
  sheet.getRange("A:A").format.columnWidth = 15;
  sheet.getRange("B:B").format.columnWidth = 44;
  if (end !== "B") sheet.getRange(`C:${end}`).format.columnWidth = 18;
  const file = path.join(output, id+".xlsx");
  await (await SpreadsheetFile.exportXlsx(wb)).save(file);
  if (preview && id === Object.keys(specs)[0]) {
    const image = await wb.render({sheetName: sheet.name,range:"A1:F9",scale:1.25,format:"png"});
    await writeFile(preview,new Uint8Array(await image.arrayBuffer()));
  }
  sheets[id] = {id, file:`${fixturePrefix}/${id}.xlsx`,
    sha256:createHash("sha256").update(await readFile(file)).digest("hex"),
    form:spec.form, expected:spec.expected, rules:spec.rules,
    coursework_status:spec.expected_coursework, certification_status:spec.expected_certification};
}
await writeFile(path.join(directory,"sheets.json"),JSON.stringify(sheets,null,2)+"\n");
console.log(Object.keys(sheets).length+" independently specified CSE records");
