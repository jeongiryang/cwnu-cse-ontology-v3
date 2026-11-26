import fs from 'node:fs/promises';
import { chromium } from 'playwright';
const [base, bank, output] = process.argv.slice(2);
const cases=JSON.parse(await fs.readFile(bank, 'utf8'));
const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_BROWSER_EXECUTABLE});
try {
  const context=await browser.newContext();
  const page=await context.newPage();
  const f=await fs.open(output,'wx');
  try {
    await page.goto(base,{waitUntil:'domcontentloaded'});
    let warning=false;
    if (!await page.locator('#q').count()) {
      const enter=page.getByRole('button',{name:/Visit Site|사이트 방문/i});
      if (await enter.count()) { await enter.click();warning=true; }
    }
    await page.locator('#q').waitFor({timeout:20000});
    const build=await page.evaluate(async ()=>(await (await (typeof studentApi === 'function'
      ? studentApi('/api/health') : fetch('/api/health'))).json()).build);
    for(const q of cases) {
      await page.reload({waitUntil:'domcontentloaded'});
      await page.locator('#q').fill(q.question);
      await page.evaluate(()=>{
        window.clockDemo={first:null,done:null,changes:0,last:''};
        document.querySelector('#chat').addEventListener('submit',()=>{
          const c=window.clockDemo;c.start=performance.now();
          const watch=new MutationObserver(()=>{
            const v=document.querySelector('.turn .answer')?.textContent?.trim()||'';
            if(v && v!==c.last){c.changes++;c.last=v;if(c.first===null)c.first=(performance.now()-c.start)/1000}
            if(!document.querySelector('#send').disabled && v) {c.done=(performance.now()-c.start)/1000;watch.disconnect()}
          });
          watch.observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});
        },{capture:true,once:true});
      });
      await page.locator('#send').click();
      await page.waitForFunction(()=>window.clockDemo.done!==null,null,{timeout:120000});
      const result=await page.evaluate(()=>({answer:window.clockDemo.last,first_s:window.clockDemo.first,done_s:window.clockDemo.done,
        changes:window.clockDemo.changes,status:document.querySelector('#cs').textContent,pages:[...document.querySelectorAll('.turn .refs a')].map(a=>a.textContent)}));
      await f.write(JSON.stringify({...q,...result,build,first_visit_notice:warning})+'\n');
    }
  }finally{await f.close()}
}finally{await browser.close()}
