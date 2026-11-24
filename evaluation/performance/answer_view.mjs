/* Exercise the real page with delayed SSE chunks and archived, unmodified response bodies. */
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import {chromium} from "playwright";

const [root, output, corpus] = process.argv.slice(2);
const html = await fs.readFile(path.join(root,"web","index.html"));
const view = await fs.readFile(path.join(root,"web","answer-view.js"));
const raw = "# 이수 결과\n\n**교양**은 34학점입니다.\n\n- 컴퓨터개론\n- 3 < 5 비교\n\n| 구분 | 학점 |\n| --- | --- |\n| 전공 | 78 |\n\n<em>원문 기호</em>";
let mode="normal";
let allowFinish;
const server = http.createServer(async (req,res) => {
  if (req.url==="/") {res.writeHead(200,{"Content-Type":"text/html; charset=UTF-8"});res.end(html);return;}
  if (req.url==="/answer-view.js") {res.writeHead(200,{"Content-Type":"text/javascript"});res.end(view);return;}
  if (req.url==="/api/departments") {res.writeHead(200,{"Content-Type":"application/json"});res.end("[]");return;}
  if (req.url!=="/api/chat") {res.writeHead(404);res.end();return;}
  res.writeHead(200,{"Content-Type":"text/event-stream; charset=UTF-8"});
  const emit=(event,data)=>res.write("event: "+event+"\ndata: "+JSON.stringify(data)+"\n\n");
  emit("status",{stage:"근거 조회"});
  if (mode==="waiting") return;
  emit("delta",{text:raw.slice(0,16)});
  if (mode==="partial") return;
  await new Promise(resolve=>{allowFinish=resolve;});
  emit("delta",{text:raw.slice(16)});
  emit("done",{timings:{},trace:{}});res.end();
});
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_BROWSER_EXECUTABLE,headless:true});
const stats={};
try {
  const base="http://127.0.0.1:"+server.address().port;
  const pg=await browser.newPage({viewport:{width:920,height:780}});
  await pg.goto(base);
  const ask=async page=>{await page.locator("#q").fill("졸업요건을 알려주세요.");await page.locator("#send").click();};
  await ask(pg);
  await pg.locator(".answer").filter({hasText:"**교양**"}).waitFor();
  assert.equal(await pg.locator(".answer strong").count(),0);
  assert.equal(await pg.locator(".answer").textContent(),raw.slice(0,16));
  allowFinish();
  await pg.locator(".answer.formatted").waitFor();
  assert.equal(await pg.locator(".answer strong").textContent(),"교양");
  assert.equal(await pg.locator(".answer li").count(),2);
  assert.equal(await pg.locator(".answer tbody td").last().textContent(),"78");
  assert.equal(await pg.locator(".answer em").count(),0);
  assert.ok((await pg.locator(".answer").textContent()).includes("<em>원문 기호</em>"));
  if (output) await pg.locator(".turn").screenshot({path:output});
  const answers=(await fs.readFile(corpus,"utf8")).trim().split(/\r?\n/).map(s=>JSON.parse(s).answer);
  const check=await pg.evaluate(values=>{
    const lost=[];
    // Compare all letters and numbers, independent of visual punctuation. List numbering and code block language are presentation syntax.
    const content=s=>s.replace(/^\s*\d{1,3}[.)]\s+/gm,"").replace(/^\s*\x60{3}[^\n]*$/gm,"").replace(/[^\p{L}\p{N}]/gu,"");
    for(let i=0;i<values.length;i++){
      const el=document.createElement("div");el.textContent=values[i];window.renderCompletedAnswer(el);
      if (content(values[i])!==content(el.textContent)) lost.push(i);
    }
    return {rows:values.length,lost};
  },answers);
  stats.archived=check.rows;stats.changedContentCount=check.lost.length;
  assert.deepEqual(check.lost,[]);
  await pg.close();
  for (const test of ["waiting","partial"]){
    mode=test;
    const p=await browser.newPage();
    await p.addInitScript(()=>{
      const original=window.setTimeout.bind(window);
      window.setTimeout=(fn,ms,...rest)=>original(fn,ms===24000?150:ms===40000?500:ms,...rest);
    });
    await p.goto(base);await ask(p);await p.locator(".turn-notice").waitFor();
    assert.equal(await p.locator(".answer.formatted").count(),0);
    assert.ok(await p.locator("#send").isEnabled());
    stats[test]=await p.locator(".turn-notice").textContent();
    await p.close();
  }
  console.log(JSON.stringify(stats));
}finally{await browser.close();server.closeAllConnections();server.close();}
