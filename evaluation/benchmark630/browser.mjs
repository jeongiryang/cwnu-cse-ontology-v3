/** Run frozen cases through the browser UI, preserving the first attempt. */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import {fileURLToPath} from "node:url";
import {createRequire} from "node:module";
import {execFileSync} from "node:child_process";

const dir=path.dirname(fileURLToPath(import.meta.url));
const require=createRequire(process.env.BENCH_PLAYWRIGHT_ROOT ? path.resolve(process.env.BENCH_PLAYWRIGHT_ROOT,"package.json") : import.meta.url);
const {chromium}=require("playwright");
const [model,base,out,mode="single"]=process.argv.slice(2);
const q27="qwen3.8:27b-q4_K_M", q4="Qwen/Qwen3.5-4B";
const expectedModels={
  control:{intent:q27,cypher:q27,answer:q27},
  hybrid:{intent:q27,cypher:q27,answer:q4},
  roles:{intent:q4,cypher:"neo4j/text-to-cypher-Gemma-3-4B-Instruct-2025.04.0",answer:q4}
};
if(!Object.hasOwn(expectedModels,model)||!base||!out||!["single","panel","probe","load"].includes(mode))throw Error("Unknown model, endpoint or benchmark mode");
const raw=fs.readFileSync(process.env.BENCH_CASES || path.join(dir,"cases.json"));
const cases=JSON.parse(raw), idMap=new Map(cases.map(x=>[x.id,x]));
const fixturePath=process.env.BENCH_FIXTURES || path.join(dir,"sheets","cases.json");
const sheets=Object.fromEntries(JSON.parse(fs.readFileSync(fixturePath)).map(x=>[x.id,x]));
const params=process.env.BENCH_CASES?{order:cases.map(x=>x.id),panel:[]}:JSON.parse(fs.readFileSync(path.join(dir,"protocol.json")));
const hash=crypto.createHash("sha256").update(raw).digest("hex");
const modelIds=(await (await fetch(base+"/api/health")).json()).models;
if(Object.entries(expectedModels[model]).some(([role,id])=>modelIds[role]!==id))throw Error("Unexpected model endpoint");
const browser=await chromium.launch({headless:true,...(process.env.BENCH_BROWSER?{executablePath:process.env.BENCH_BROWSER}:{}),args:["--disable-background-timer-throttling","--disable-renderer-backgrounding","--disable-backgrounding-occluded-windows"]});
fs.mkdirSync(path.dirname(out),{recursive:true});
const history=fs.existsSync(out)?fs.readFileSync(out,"utf8").trim().split("\n").filter(Boolean).map(JSON.parse):[];
if(history.length&&(history[0].sha256!==hash||history[0].model!==model||history[0].mode!==mode))throw Error("Output belongs to another run");
const append=x=>fs.appendFileSync(out,JSON.stringify(x)+"\n","utf8");
if(!history.length)append({model,mode,models:modelIds,sha256:hash,commit:execFileSync("git",["rev-parse","HEAD"],{cwd:dir,encoding:"utf8"}).trim(),browser:browser.version(),start:new Date().toISOString()});
const finished=new Set(history.filter(x=>x.event==="result").map(x=>x.key));
for(const x of history.filter(x=>x.event==="start"&&!finished.has(x.key))){
  append({event:"result",key:x.key,id:x.id,outcome:"interrupted",started_at:x.t,text:"",note:"Original attempt interrupted; retained without resubmission."});finished.add(x.key);
}

function observe() {
  window.bench={};
  const time=()=>performance.now();
  document.addEventListener("submit",e=>{
    if(e.target.id==="chat"){
      const b=window.bench;b.chatStart=time();b.first=null;b.done=null;b.wire=null;
      b.turn=document.querySelectorAll(".turn .answer").length;
    }
    if(e.target.id==="upload")window.bench.uploadStart=time();
  },true);
  const obs=new MutationObserver(()=>{
    const b=window.bench;
    if(b.chatStart!=null){
      const answer=document.querySelectorAll(".turn .answer")[b.turn]?.textContent?.trim();
      if(answer&&b.first==null)b.first=time()-b.chatStart;
      if(document.querySelector("#send")?.disabled===false&&b.done==null)b.done=time()-b.chatStart;
    }
    if(b.uploadStart!=null&&document.querySelector("#us")?.textContent==="판정 완료"&&b.uploadDone==null)b.uploadDone=time()-b.uploadStart;
  });
  obs.observe(document,{subtree:true,childList:true,characterData:true,attributes:true});
  const real=window.fetch.bind(window);
  window.fetch=async (...args)=>{
    const res=await real(...args);
    if(String(args[0]).endsWith("/api/chat"))window.bench.wire=res.clone().text();
    if(String(args[0]).endsWith("/api/audit"))window.bench.audit=res.clone().json();
    return res;
  };
}
function decode(wire){
  let ev="",terminal=null,outcome="incomplete",chunks=0,pages=[],body="";
  for(const line of wire.split(/\r?\n/)){
    if(line.startsWith("event:"))ev=line.slice(6).trim();
    if(!line.startsWith("data:"))continue;
    const data=JSON.parse(line.slice(5));
    if(ev==="delta"){body+=data.text;chunks++;}
    if(ev==="sources")pages=data.pages;
    if(ev==="error"||ev==="done"){terminal=data;outcome=ev;}
  }
  return {terminal,outcome,chunks,pages,wire_matches_ui:false,body};
}

function assessAudit(actual,f){
  const diffs=[];
  if(actual?.status!==f.expected)diffs.push({field:"status",expected:f.expected,actual:actual?.status});
  for(const [key,fields] of Object.entries(f.rules)){
    const row=actual?.rules?.find(r=>r.key===key);
    for(const [field,expected] of Object.entries(fields)){
      const comparable=x=>Array.isArray(x)?JSON.stringify([...x].sort()):JSON.stringify(x);
      if(comparable(row?.[field])!==comparable(expected))diffs.push({field:key+"."+field,expected,actual:row?.[field]});
    }
  }
  if(f.issue&&!actual?.issues?.some(i=>i.reason.includes(f.issue)))diffs.push({field:"issue",expected:f.issue});
  return diffs;
}
async function attempt(item,key,ready=null) {
  if(finished.has(key))return;
  if(process.env.BENCH_RESIDENT_URL) {
    const pausedAt=Date.now();
    let waits=0;
    for(;;){
      try {
        const ps=await (await fetch(process.env.BENCH_RESIDENT_URL,{signal:AbortSignal.timeout(5000)})).json();
        if(ps.models?.some(m=>m.digest===process.env.BENCH_RESIDENT_DIGEST&&m.context_length===65536))break;
      }catch{}
      if(++waits===1)append({event:"availability_wait",key,t:new Date().toISOString()});
      if(Date.now()-pausedAt>1800000)throw Error("Model unavailable for 30 minutes before submission");
      await new Promise(resolve=>setTimeout(resolve,10000));
    }
    if(waits)append({event:"availability_resumed",key,wait_ms:Date.now()-pausedAt});
  }
  const ctx=await browser.newContext({viewport:{width:1000,height:850}});
  let started=false;
  try{
    const page=await ctx.newPage();
    page.setDefaultTimeout(20000);
    await page.addInitScript(observe);
    await page.goto(base,{waitUntil:"domcontentloaded"});
    append({event:"start",key,id:item.id,question:item.question,fixture:item.fixture,t:new Date().toISOString()});started=true;
    let audit=null;
    if(item.fixture){
      const f=sheets[item.fixture];
      await page.locator("#auditPanel summary").click();
      for(const [k,v] of Object.entries(f.form)){
        const input=page.locator('[name="'+k+'"]');
        if(["english_exempt","international","complete"].includes(k))await input.setChecked(v==="true");
        else if(k==="year")await input.fill(v); else await input.selectOption(v);
      }
      await page.locator("input[type=file]").setInputFiles(path.resolve(path.dirname(fixturePath),f.file));
      await page.locator("#runAudit").click();
      await page.waitForFunction(()=>!document.querySelector("#runAudit").disabled);
      const response=await page.evaluate(async()=>({actual:await window.bench.audit,ms:window.bench.uploadDone,visible:document.querySelector("#auditResult").innerText}));
      if(response.actual)delete response.actual.audit_id;
      audit={...response,fixture:f.id,differences:assessAudit(response.actual,f)};
    }
    let prior=null;
    if(item.primer){
      await page.locator("#q").fill(item.primer);
      await page.locator("#send").click();
      await page.waitForFunction(()=>!document.querySelector("#send").disabled,null,{timeout:240000});
      prior={question:item.primer,text:await page.locator(".turn .answer").last().textContent()};
    }
    await page.locator("#q").fill(item.question);
    let submittedAt=null;
    if(ready){
      const deadline=await ready();
      submittedAt=await page.evaluate(async at=>{
        await new Promise(resolve=>setTimeout(resolve,Math.max(0,at-Date.now())));
        document.querySelector("#chat").requestSubmit(document.querySelector("#send"));
        return performance.timeOrigin+window.bench.chatStart;
      },deadline);
    } else await page.locator("#send").click();
    await page.waitForFunction(()=>!document.querySelector("#send").disabled,null,{timeout:240000});
    const ui=await page.evaluate(async()=>({text:document.querySelectorAll(".turn .answer")[window.bench.turn].textContent,ui_status:document.querySelector("#cs").textContent,
      first_text_ms:window.bench.first??null,total_client_ms:window.bench.done??null,wire:await window.bench.wire||""}));
    const server=decode(ui.wire);delete ui.wire;
    server.wire_matches_ui=server.body===ui.text;delete server.body;
    append({event:"result",key,id:item.id,question:item.question,...ui,...server,...(submittedAt===null?{}:{submit_epoch_ms:submittedAt}),...(audit?{audit}:{}),...(prior?{prior}:{})});
  }catch(error){
    if(!started)throw error;
    append({event:"result",key,id:item.id,outcome:"client_error",text:"",error:String(error).slice(0,550)});
  }finally{await ctx.close();}
}

try{
  if(mode==="single"){for(const id of params.order)await attempt(idMap.get(id),id);}
  if(mode==="probe")await attempt({id:"probe",question:"이 서비스에서 어떤 질문을 할 수 있나요?"},"probe");
  if(mode==="load"){
    const panel=JSON.parse(fs.readFileSync(process.env.BENCH_PANEL || path.join(dir,"../performance/panel.json")));
    if(panel.cases.some(id=>!idMap.has(id)))throw Error("Unknown load panel question");
    for(let rep=1;rep<=panel.repetitions;rep++){
      for(const load of panel.loads){
        for(let i=0;i<panel.cases.length;i+=load){
          const ids=panel.cases.slice(i,i+load);
          const key=id=>[rep,load,id].join("/");
          if(ids.every(id=>finished.has(key(id))))continue;
          if(ids.some(id=>finished.has(key(id))))throw Error("Incomplete past batch cannot be resubmitted");
          let arrived=0,release,timer;
          const waiting=new Promise((resolve,reject)=>{
            release=resolve;
            timer=setTimeout(()=>reject(Error("Browser session synchronization timed out")),25000);
          });
          waiting.catch(()=>{});
          const ready=()=>{if(++arrived===ids.length)release(Date.now()+300);return waiting;};
          try{await Promise.all(ids.map(id=>attempt(idMap.get(id),key(id),ready)));}
          finally{clearTimeout(timer);}
        }
      }
    }
  }
  if(mode==="panel"){
    for(let rep=1;rep<=3;rep++){
      for(const concurrency of [1,4]){
        for(let i=0;i<params.panel.length;i+=concurrency)
          await Promise.all(params.panel.slice(i,i+concurrency).map(id=>attempt(idMap.get(id),[rep,concurrency,id].join("/"))));
      }
    }
  }
}finally{await browser.close();}
