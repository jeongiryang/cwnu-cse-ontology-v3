import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

const [site, api, build, exam, output] = process.argv.slice(2);
const cases = JSON.parse(await fs.readFile(path.join(exam, "cases.json"), "utf8"));
const sheets = JSON.parse(await fs.readFile(path.join(exam, "sheets.json"), "utf8"));
const browser = await chromium.launch({headless: true, executablePath: process.env.PLAYWRIGHT_BROWSER_EXECUTABLE});
try {
  const page = await browser.newPage();
  const records = [];
  const posts = [];
  page.on("request", r => { if (r.method() === "POST") posts.push(new URL(r.url()).origin); });
  await page.goto(site, {waitUntil: "domcontentloaded"});
  await page.evaluate(() => {
    const format = window.renderCompletedAnswer;
    window.renderCompletedAnswer = element => {
      window.observedStudentAnswer = element.textContent;
      return format(element);
    };
  });
  const seen = await page.locator('meta[name="cwnu-build"]').getAttribute("content");
  if (seen !== build) throw Error("Unexpected browser build");
  await page.locator("#auditPanel summary").first().click();
  for (const fixture of ["CSE-J001", "CSE-J002"]) {
    const spec = sheets[fixture], question = cases.find(q => q.fixture === fixture);
    const file = path.join(exam, spec.file);
    if (createHash("sha256").update(await fs.readFile(file)).digest("hex") !== spec.sha256) throw Error("Workbook differs");
    for (const [name, value] of Object.entries(spec.form)) {
      const field = page.locator(`#upload [name="${name}"]`);
      const kind = await field.evaluate(e => e.tagName === "SELECT" ? "select" : e.type);
      if (kind === "select") await field.selectOption(value);
      else if (kind === "checkbox") await field.setChecked(value === "true");
      else await field.fill(value);
    }
    await page.locator('input[name="workbook"]').setInputFiles(file);
    const upload = page.waitForResponse(r => r.url() === api + "/api/audit" && r.request().method() === "POST");
    await page.locator("#runAudit").click();
    const result = await upload;
    const audit = await result.json();
    await page.locator("#us").filter({hasText: "판정 완료"}).waitFor();
    const shown = await page.locator("#auditResult h3").allTextContents();
    if (!result.ok() || audit.coursework_status !== spec.coursework_status ||
        audit.graduation_certification.status !== spec.certification_status ||
        !shown.includes("학점·과목 이수요건 · " + spec.coursework_status) ||
        !shown.includes("졸업인증 · " + spec.certification_status)) throw Error("Workbook decision differs in the browser");
    await page.locator("#q").fill(question.question);
    const reply = page.waitForResponse(r => r.url() === api + "/api/chat" && r.request().method() === "POST");
    await page.locator("#send").click();
    const response = await reply;
    await page.locator("#cs").filter({hasText: "답변 완료"}).waitFor();
    const answer = await page.evaluate(() => window.observedStudentAnswer);
    if (!response.ok() || !answer?.trim()) throw Error("The attached answer did not finish");
    records.push({id: question.id, question: question.question, fixture, workbook_sha256: spec.sha256,
      coursework: audit.coursework_status, certification: audit.graduation_certification.status,
      audit_request: await result.headerValue("x-cwnu-request-id"), chat_request: await response.headerValue("x-cwnu-request-id"),
      actual_answer: answer, posted_to: api});
    await page.locator("#newRoom").click();
  }
  if (posts.length !== 4 || posts.some(host => host !== new URL(api).origin)) throw Error("Unexpected student data destination");
  await fs.writeFile(output, JSON.stringify({site, api, build, records, posts}, null, 2) + "\n", {flag: "wx"});
} finally {
  await browser.close();
}
