/** Compare the public teacher UI on academic questions without a student file. */
import fs from "node:fs";
import path from "node:path";
import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const req=createRequire(process.env.BENCH_PLAYWRIGHT_ROOT?path.join(process.env.BENCH_PLAYWRIGHT_ROOT,"package.json"):import.meta.url);
const {chromium}=req("playwright");
const all=JSON.parse(fs.readFileSync(process.env.PUBLIC_ACADEMIC_CASES || path.join(root,"evaluation/distillation/holdout.json")));
const bank=process.env.PUBLIC_ACADEMIC_CASES ? all.filter(q=>!q.fixture) : all.slice(0,27);
if(bank.some(q=>q.fixture||["서비스","범위"].includes(q.group)))throw Error("Public academic questions only");
const out=process.env.PUBLIC_ACADEMIC_RESULTS || path.join(root,"reports/distillation/teacher-holdout.jsonl");
const done=new Set(fs.existsSync(out)?fs.readFileSync(out,"utf8").trim().split("\n").map(x=>JSON.parse(x).id):[]);
const browser=await chromium.launch({headless:true,executablePath:process.env.BENCH_BROWSER,args:["--disable-background-timer-throttling","--disable-renderer-backgrounding","--disable-backgrounding-occluded-windows"]});
try{
  for(const q of bank){
    if(done.has(q.id))continue;
    const ctx=await browser.newContext({viewport:{width:1000,height:850}});
    const row={id:q.id,question:q.question,utc:new Date().toISOString(),browser:browser.version(),posted:false};
    try{
      const page=await ctx.newPage();
      page.on("request",request=>{
        if(request.method()==="POST"&&new URL(request.url()).pathname==="/api/query")row.posted=true;
      });
      await page.addInitScript(()=>{
        const b=window.measurePublic={};
        document.addEventListener("submit",e=>{
          if(e.target.id==="form"&&document.getElementById("question").value.trim()){
            b.start=performance.now();delete b.first;delete b.done;delete b.text;delete b.metrics;
            b.previous=document.querySelectorAll("article.message.assistant").length;
          }
        },true);
        new MutationObserver(()=>{
          if(b.start===undefined)return;
          const card=document.querySelectorAll("article.message.assistant")[b.previous];
          const answer=card?.querySelector(".answer")?.textContent;
          const payload=card?._archive?.payload;
          const finished=document.getElementById("send")?.disabled===false;
          if(answer&&payload&&(payload.answer_text===answer||finished)){
            if(b.first===undefined)b.first=performance.now()-b.start;
            b.text=answer;
            b.status=payload.answer_status||payload.request_metrics?.status;
            b.technical=!!payload.error&&!payload.answer_text;
            b.metrics=payload.request_metrics||null;
            if(finished&&b.done===undefined)b.done=performance.now()-b.start;
          }
        }).observe(document,{subtree:true,childList:true,characterData:true,attributes:true});
      });
      await page.goto("https://tokyo-discussing-circle-model.trycloudflare.com/",{waitUntil:"domcontentloaded"});
      await page.waitForFunction(()=>document.getElementById("send")?.disabled===false,null,{timeout:45000});
      if(q.primer){
        await page.locator("#question").fill(q.primer);
        await page.locator("#send").click({timeout:45000});
        await page.waitForFunction(()=>window.measurePublic.done!==undefined,null,{timeout:155000});
        row.prior={question:q.primer,text:await page.evaluate(()=>window.measurePublic.text)};
      }
      await page.locator("#question").fill(q.question);
      if(await page.locator("#question").inputValue()!==q.question)throw Error("Question did not remain in the ready composer");
      await page.locator("#send").click({timeout:45000});
      await page.waitForFunction(()=>window.measurePublic.done!==undefined,null,{timeout:155000});
      const data=await page.evaluate(()=>window.measurePublic);
      Object.assign(row,{text:data.text,outcome:data.technical?"error":"done",first_text_ms:data.first,total_client_ms:data.done,status:data.status});
      if(process.env.PUBLIC_QUEUE_METRICS)row.metrics=data.metrics;
    }catch(e){Object.assign(row,{outcome:"error",text:"",error:String(e).slice(0,220)});}
    finally{await ctx.close();}
    fs.appendFileSync(out,JSON.stringify(row)+"\n","utf8");
    await new Promise(resolve=>setTimeout(resolve,400));
  }
}finally{await browser.close();}
