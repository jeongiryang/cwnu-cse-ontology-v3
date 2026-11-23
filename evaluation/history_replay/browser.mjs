import fs from 'node:fs/promises';
import path from 'node:path';
import { chromium } from 'playwright';

const [base, directory, root, revision] = process.argv.slice(2);
const read = async name => JSON.parse(await fs.readFile(path.join(directory, name), 'utf8'));
const cases = await read('cases.json');
const sheets = await read('sheets.json');
const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_BROWSER_EXECUTABLE });
const outputs = {};
try {
  for (const name of ['responses', 'workbooks']) {
    outputs[name] = await fs.open(path.join(directory, name + '.jsonl'), 'wx');
  }
  for (const item of cases) {
    if (item.primer) throw Error('This public checkpoint expects standalone prompts.');
    const session = await browser.newContext();
    try {
      const page = await session.newPage();
      await page.goto(base, { waitUntil: 'domcontentloaded' });
      await page.locator('#q').waitFor({ timeout: 20000 });
      const health = await page.evaluate(async () => (await fetch('/api/health', { cache: 'no-store' })).json());
      if (health.build !== revision || !health.distilled_planner.adapter) throw Error('Public release mismatch.');
      if (item.fixture) {
        const sheet = sheets[item.fixture];
        const file = path.resolve(root, sheet.file);
        await page.locator('#auditPanel summary').click();
        const form = sheet.form;
        await page.locator('[name=year]').fill(String(form.year));
        for (const name of ['track','admission','mode']) await page.locator('[name='+name+']').selectOption(form[name]);
        for (const name of ['complete','english_exempt','international']) await page.locator('[name='+name+']').setChecked(String(form[name])==='true');
        await page.locator('input[name=workbook]').setInputFiles(file);
        const pending = page.waitForResponse(r => new URL(r.url()).pathname==='/api/audit');
        const start = performance.now();
        await page.locator('#runAudit').click();
        const response = await pending;
        if (!response.ok()) throw Error('Public workbook request failed.');
        const actual = await response.json();
        delete actual.audit_id;
        await page.locator('#auditResult h3').waitFor();
        const presented = await page.locator('#auditResult h3').innerText();
        if (!presented.includes(actual.status) || actual.status!==sheet.expected) throw Error('Unexpected public workbook result.');
        await outputs.workbooks.write(JSON.stringify({id:item.fixture,build:revision,form,sha256:sheet.sha256,expected:sheet.expected,
          actual,elapsed_s:(performance.now()-start)/1000,rendered_status:presented})+'\n');
      }
      await page.locator('#q').fill(item.question);
      await page.evaluate(() => {
        // Chrome can evict a no-store SSE body from its network debugger. Observe the
        // same response in the page while the application consumes its original stream.
        const fetchFromPage = window.fetch.bind(window);
        window.fetch = async (...args) => {
          const response = await fetchFromPage(...args);
          if (new URL(response.url, location.href).pathname === '/api/chat') {
            window.replayWire = response.clone().text();
          }
          return response;
        };
        window.replayClock = { first: null, end:null, changes:0, displayedLength:0 };
        document.querySelector('#chat').addEventListener('submit',() => {
          const clock = window.replayClock;
          const start = performance.now();
          const observer = new MutationObserver(() => {
            const text = document.querySelector('.turn .answer')?.textContent?.trim();
            if (text && text.length!==clock.displayedLength) {
              clock.displayedLength=text.length;
              clock.changes+=1;
              if (clock.first===null) clock.first=(performance.now()-start)/1000;
            }
            if (text && !document.querySelector('#send').disabled) {
              clock.end=(performance.now()-start)/1000;observer.disconnect();
            }
          });
          observer.observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});
        },{capture:true,once:true});
      });
      const pending = page.waitForResponse(r => new URL(r.url()).pathname==='/api/chat');
      await page.locator('#send').click();
      const response=await pending;
      if (!response.ok()) throw Error('Public chat request failed.');
      await page.waitForFunction(() => !!window.replayWire, null, {timeout:90000});
      const wire=await page.evaluate(() => window.replayWire);
      await page.waitForFunction(() => window.replayClock.end!==null,null,{timeout:90000});
      const clock=await page.evaluate(() => window.replayClock);
      const events=wire.trim().split(/\r?\n\r?\n/).map(frame => {
        const lines=frame.split(/\r?\n/);
        return [lines.find(l=>l.startsWith('event: '))?.slice(7),JSON.parse(lines.find(l=>l.startsWith('data: ')).slice(6))];
      });
      const answer=events.filter(([type])=>type==='delta').map(([,p])=>p.text).join('');
      const rendered=await page.locator('.turn .answer').textContent();
      const done=events.find(([type])=>type==='done')?.[1];
      if (!done || events.some(([type])=>type==='error') || rendered.trim()!==answer.trim()) throw Error('Public stream and displayed answer differ.');
      const trace=done.trace;
      if (process.env.V3_VERIFY_BROWSER_WRITER) {
        const pieces=events.filter(([type,val])=>type==='delta' && val.text).length;
        if (trace.writer?.source!=='model_stream' || !pieces || trace.writer.chunks!==pieces) throw Error('Missing model stream provenance.');
      }
      const record={key:item.key,id:item.id,question:item.question,fixture:item.fixture,primer:item.primer,build:revision,
        answer,done:true,error:null,source_pages:events.find(([type])=>type==='sources')?.[1].pages??[],fields:trace.fields??[],
        routes:trace.routes??[],evidence_ids:(trace.evidence??[]).map(row=>row.id),interview_refs:trace.interview_refs??[],
        first_s:clock.first,done_s:clock.end,visible_changes:clock.changes,writer:trace.writer??null,
        wire_matches_ui:true,timings:done.timings};
      await outputs.responses.write(JSON.stringify(record)+'\n');
    } finally {
      await session.close();
    }
  }
} finally {
  for (const handle of Object.values(outputs)) await handle.close();
  await browser.close();
}
