"""Append-only index of benchmark questions and actual replies; never reads student traffic."""
import argparse
from collections import Counter,defaultdict
from datetime import datetime, timezone
from heapq import nlargest
import gzip
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile, gettempdir
from contextlib import closing
import sqlite3

ROOT=Path(__file__).resolve().parents[1]
REPORTS=ROOT/"reports"
HISTORY=REPORTS/"qa-history"


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def lines(path):
    with path.open("rb") as f:
        for i,raw in enumerate(f,1):
            if not raw.strip():continue
            try:yield i,json.loads(raw)
            except json.JSONDecodeError:
                if not raw.endswith(b"\n"):break
                raise


def banks():
    byid=defaultdict(dict);byhash={}
    paths=sorted((ROOT/"evaluation").rglob("*.json"))+[REPORTS/"distillation/requests.json"]
    paths+=sorted((REPORTS/"structured27").glob("*transport-cases.json"))
    for path in paths:
        if path.stat().st_size>10_000_000:continue
        rows=read(path)
        if not isinstance(rows,list):continue
        qs={r['id']:r for r in rows if isinstance(r,dict) and r.get('question') and r.get('id')}
        if not qs:continue
        byhash[digest(path.read_bytes())]=qs
        for k,r in qs.items():byid[k][r['question']]=r
    return byid,byhash


def clean_actual(a):
    # The initial workbook-only benchmark returns JSON instead of a chat message.
    return {k:v for k,v in a.items() if k!='audit_id'} if isinstance(a,dict) else a


def public_demo_evidence(file):
    def record(identifier, question, answer, **details):
        content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False, sort_keys=True)
        return dict(id=identifier, input=question, answer=answer, system="우리", purpose="공개 시연 검증",
                    raw_answer_sha256=digest(content.encode()), **details)
    def ms(value):
        return round(value * 1000, 1) if value is not None else None
    source = [(1, read(file))] if file.suffix == ".json" else lines(file)
    for line, row in source:
        product = row.get("build")
        if "same_tab" in row or "prior_build" in row:
            yield line, record(file.stem+"-followup", row["question"], row["answer"], product=product,
                               workbook=row["file"], outcome="done")
            continue
        ident = row["id"]
        if "canonical" in row or row.get("group") == "원본 성적표":
            status = row.get("actual", row.get("answer"))
            result = dict(status=status, rules=row.get("rules"), issues=row.get("issues"))
            yield line, record(ident, row.get("scenario") or row["title"], result,
                               workbook=ident + ".xlsx", product=product, expected=row["expected"],
                               outcome="file_result", http_status=row.get("http"),
                               complete_ms=ms(row.get("elapsed_s", row.get("done_s"))))
            if followup := row.get("followup"):
                yield line, record(ident + "-followup", followup["question"], followup["answer"],
                                   workbook=ident + ".xlsx", product=product, first_ms=ms(followup["first_s"]),
                                   complete_ms=ms(followup["done_s"]), outcome="done" if followup["done"] else "incomplete")
        else:
            workbook = row.get("workbook_result") or {}
            if workbook:
                yield line, record(ident+"-file", workbook["file"], workbook["actual"], product=product,
                                   workbook=workbook["file"], expected=workbook["expected"], outcome="file_result")
            yield line, record(ident, row["question"], row["answer"], product=product, workbook=workbook.get("file"),
                               expected=row.get("reference", row.get("gold")), pages=row.get("source_pages", row.get("pages")),
                               first_ms=ms(row.get("first_s")), complete_ms=ms(row.get("done_s")),
                               outcome="done" if row.get("done", True) else "incomplete", error=row.get("error"))


def history_replay_evidence(file):
    """Preserve transcript context and each streamed reply from the regression suite."""
    meta_file=file.parent/"run-info.json"
    meta=read(meta_file) if meta_file.is_file() else {}
    for line, row in lines(file):
        common=dict(system="우리",product=row["build"],purpose=meta.get("purpose","기존 문항 회귀검증"))
        if meta.get("use_in_scores") is False:
            common.update(use_in_scores=False,planner=meta.get("configured_planner"))
        if "question" not in row:
            actual=row["actual"]
            yield line,dict(common,id=row["id"]+"/file",answer=actual,workbook=row["id"]+".xlsx",
                            expected=row["expected"],complete_ms=round(row["elapsed_s"]*1000,1),
                            upload_differences=row.get("differences"),outcome="file_result")
            continue
        workbook=(row["fixture"]+".xlsx") if row["fixture"] else None
        turns=[(row["id"],row["question"],row)]
        if row.get("prior"):
            turns.insert(0,(row["id"]+"/prior",row["primer"],row["prior"]))
        for ident,question,turn in turns:
            first=turn.get("first_s");end=turn.get("done_s");answer=turn["answer"]
            if turn.get("writer"):common["writer"]=turn["writer"]
            yield line,dict(common,id=ident,attempt_key=row["key"],input=question,answer=answer,workbook=workbook,
                            previous_input=row["primer"] if turn is row else None,
                            raw_answer_sha256=digest(answer.encode()),pages=turn.get("source_pages"),
                            first_ms=round(first*1000,1) if first is not None else None,
                            complete_ms=round(end*1000,1) if end is not None else None,
                            outcome="done" if turn["done"] and not turn.get("error") else "error",error=turn.get("error"))


def evidence(file, byid, byhash):
    if REPORTS / "grounded-writer" in file.parents:
        if file.name in ("responses.jsonl","workbooks.jsonl"):
            yield from history_replay_evidence(file)
        return
    if REPORTS / "history-replay" in file.parents:
        yield from history_replay_evidence(file)
        return
    if file.parent == REPORTS / "public-demo":
        yield from public_demo_evidence(file)
        return
    header={};run={};pending={};catalog={}
    meta=file.with_name(file.stem+'-run.json')
    if meta.exists():run=read(meta)
    manifest=file.parent/'manifest.json'
    if manifest.exists():
        doc=read(manifest)
        if isinstance(doc,dict) and isinstance(doc.get(file.stem),dict):
            run={**doc[file.stem],**run}
    is_teacher=file.name.startswith('teacher') or 'teacher' in file.stem.lower()
    purpose=('증류 후보 수집' if file.stem in ('teacher','teacher-current','teacher-ambiguity-train') or file.stem.startswith('teacher-personal') else
             '증류 수집 전송' if file.stem=='teacher-transport' else '실측·검증')
    purpose=run.get('purpose',purpose)
    if file.name=='rc12-historical-professor.json':
        for i,x in enumerate(read(file),1):
            yield i,dict(id=x['id'],input=x['question'],answer=x['legacy_answer'],system='11월 시연',purpose='저장된 시연 평가',
                 expected=None,first_ms=1000*x['first_seconds'] if x.get('first_seconds') is not None else None,
                 complete_ms=1000*x['total_seconds'] if x.get('total_seconds') is not None else None,outcome=x.get('legacy_rating'))
        return
    for line,row in lines(file):
        if "run" in row and not row.get("id"):header=row["run"];continue
        if not row.get('id') and 'model' in row:
            header=row;catalog=byhash.get(header.get('sha256'),{});continue
        ident=row.get('id')
        if not ident:continue
        key=row.get('key',ident)
        if row.get('event')=='start':pending[key]=row;continue
        if row.get('event') not in (None,"result"):continue
        previous=pending.pop(key,{})
        q=catalog.get(ident,{})
        if not q and len(byid.get(ident,{}))==1:q=next(iter(byid[ident].values()))
        inp=row.get('question') or previous.get('question') or q.get('question')
        if not inp and len(byid.get(ident,{}))>1:
            raise ValueError(f"Ambiguous question {file.name}:{line} {ident}")
        if row.get("prior"):
            yield line,dict(id=ident+"/prior",input=row['prior']['question'],answer=row['prior']['text'],
                      system="팀원" if is_teacher else "우리",purpose="대화 맥락 선행 질문",outcome="captured",product=run.get('product') or header.get('commit'))
        answer=row.get('text',row.get('answer'))
        upload=row.get('audit')
        if upload and 'actual' in upload:
            yield line,dict(id=ident+"/file",input=None,workbook=upload.get('fixture') or q.get('fixture'),answer=clean_actual(upload['actual']),
                       system="우리",purpose="가상 엑셀 업로드 판정",complete_ms=upload.get('ms'),outcome="captured",
                       upload_differences=upload.get('differences'),product=run.get('product') or header.get('commit'))
        fixture=q.get('fixture')
        if answer is None and "actual" in row:
            fixture=ident;answer=clean_actual(row['actual'])
        if answer is None and row.get('status') is not None and not file.stem.endswith('-transport'):continue
        metrics=row.get('metrics') or {};elapsed=metrics.get('elapsed_seconds')
        model_wait=(row.get("terminal") or {}).get("timings",{}).get("model_queue_ms")
        queued=metrics.get("queued_seconds",row.get("queued_seconds")) if model_wait is None else model_wait/1000
        yield line,dict(id=ident,attempt_key=key,input=inp,answer=answer,workbook=fixture,purpose=purpose,
                system='팀원' if is_teacher else '11월 시연' if file.stem.startswith('legacy') else '우리',
                product=run.get('product') or header.get('snapshot') or header.get('commit') or row.get('identity') or row.get('snapshot') or header.get('build'),
                models=header.get('models'),adapter=(run.get('student') or {}).get('adapter'),utc=row.get('utc') or row.get('started_at') or previous.get('t') or header.get('started_at'),
                expected=q.get('gold',q.get('expected',row.get('gold',row.get('expected')))),source_ids=q.get('source_ids'),pages=q.get('pages'),
                first_ms=row.get('first_text_ms'),complete_ms=row.get('total_client_ms'),request_elapsed_ms=row.get('elapsed_ms'),
                queue_s=queued,service_s=elapsed if elapsed is not None else row.get('server_elapsed_seconds'),
                http_status=row.get('http_status',row.get('status')),outcome=row.get('outcome') or row.get('request_status') or row.get('status') or ('file_result' if fixture else None),
                error=row.get('error'),raw_answer_sha256=digest((answer if isinstance(answer,str) else json.dumps(answer,ensure_ascii=False,sort_keys=True)).encode()) if answer is not None else None)


def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(data);tmp=Path(temp.name)
    tmp.replace(path)


def archived(path):
    if path.exists():
        with gzip.open(path,'rt',encoding='utf8') as s:
            yield from (json.loads(l) for l in s)


def build():
    # Multiple browser suites can finish concurrently. SQLite releases this lock on process exit.
    lock=Path(gettempdir())/('cwnu-qa-history-'+digest(str(ROOT.resolve()).encode())[:20]+'.sqlite3')
    with closing(sqlite3.connect(lock,timeout=300)) as conn:
        conn.execute('BEGIN IMMEDIATE')
        return _build()


def _build():
    ids,hashes=banks();HISTORY.mkdir(exist_ok=True)
    files=[*sorted(REPORTS.rglob('*.jsonl')),REPORTS/'rc12-historical-professor.json']
    for capture in ("restart-check.json", "deploy-check.json"):
        recovery = REPORTS / "public-demo" / capture
        if recovery.exists():
            files.append(recovery)
    index=[];counts=Counter();missing=[]
    for file in files:
        if HISTORY in file.parents:continue
        rel=file.relative_to(ROOT).as_posix()
        out=HISTORY/'runs'/file.relative_to(REPORTS).with_suffix('.jsonl.gz')
        old={r['record_key']:r for r in archived(out)}
        new=[]
        for ln,entry in evidence(file,ids,hashes):
            key=f"{ln}/{entry['id']}"
            entry={k:v for k,v in entry.items() if v is not None}
            entry.update(source=rel,line=ln,record_key=key)
            if key in old:
                if any(old[key].get(k)!=entry.get(k) for k in ('input','answer','attempt_key','workbook')):
                    raise ValueError(f"Archived attempt changed {rel}#{key}; keep the previous capture and create a separate run.")
            else:new.append(entry)
        if new:
            body=b''.join((json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode() for row in new)
            previous=out.read_bytes() if out.exists() else b''
            atomic(out,previous+gzip.compress(body,compresslevel=7,mtime=0))
        items=[*old.values(),*new]
        if not items:continue
        ntext=sum(isinstance(r.get('answer'),str) and bool(r['answer']) for r in items)
        for r in items:
            counts[r.get('system','?')]+=1
            if not r.get('input') and not r.get('workbook'):missing.append([rel,r['record_key']])
        index.append(dict(raw=rel,archive=out.relative_to(HISTORY).as_posix(),records=len(items),text_answers=ntext,sha256=digest(out.read_bytes())))
    summary=dict(records=sum(i['records'] for i in index),text_answers=sum(i['text_answers'] for i in index),unresolved_questions=missing,systems=dict(counts),runs=index)
    atomic(HISTORY/'index.json',(json.dumps(summary,ensure_ascii=False,indent=2)+'\n').encode())
    content=['# 테스트 질문·실제 답변 이력','',f"실행 기록 {len(index)}묶음, 보관 행 {summary['records']}개. 실제 답변 본문이 있는 행은 {summary['text_answers']}개입니다. 엑셀 판정과 선행 대화는 각각 별도 행입니다.",
        '',"같은 질문을 다시 실행한 경우 버전·시각별로 보존합니다. 빈 답변과 전송 오류도 남깁니다. 원문, 근거, 파일 판정, 팀원 대기시간 및 알려진 모델 버전은 측정된 경우에만 기록합니다.",
        '',"특정 문항의 질문·실제 답변·판정은 저장소에서 다음 명령으로 최근 실행부터 조회할 수 있습니다.","","~~~sh","python -m evaluation.qa_history find 자료구조 --limit 5","~~~",
        '',"새 테스트의 원본 JSONL을 보관한 뒤 `python -m evaluation.qa_history build`를 실행하면 새 시도를 추가합니다. 기존 시도의 질문 또는 실제 답변이 바뀌면 병합을 멈춥니다.",
        '',"| 원본 실행 | 질문·파일 판정 등 보관 행 | 답변 본문 |","|---|---:|---:|"]
    for i in index:content.append(f"| [{i['raw'][8:]}](../{i['raw'][8:]}) | {i['records']} | {i['text_answers']} |")
    atomic(HISTORY/'README.md',('\n'.join(content)+'\n').encode())
    return summary


def find(query,limit,model=None):
    from .qa_reviews import decision, document
    def matching():
        for f in (HISTORY/'runs').rglob('*.jsonl.gz'):
            for r in archived(f):
                if (not model or r.get('system')==model) and (query in (r.get('input') or "") or query in r['id']):
                    yield r
    def chronology(r):
        try:
            stamp = r.get("utc")
            if not stamp:
                stamp = document((ROOT / r["source"]).with_name("run-info.json")).get("run_completed_utc")
            t=datetime.fromisoformat(str(stamp).replace('Z','+00:00'))
            return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp(),r['line']
        except (KeyError,ValueError):
            return -1,r['line']
    hits=nlargest(limit,matching(),key=chronology)
    for r in hits:
        if r.get('system')=='팀원' and Path(r['source']).parent.name=='student-field' and not r.get('product'):
            source=ROOT/r['source'];sidecar=source.with_name(source.stem+'-run.json')
            meta=read(sidecar) if sidecar.exists() else {}
            if meta.get('product') and meta.get('identity'):
                r={**r,'observed_teacher_snapshot':meta['product'],'observed_teacher_models':meta['identity']}
            elif source.stem in ('teacher-common36','teacher-current','teacher-personal-table','teacher-personal-labeled',
                                  'teacher-ambiguity-train','teacher-ambiguity48','teacher-timing24'):
                identity=read(REPORTS/'student-field/teacher-identity.json')
                r={**r,'observed_teacher_snapshot':identity['snapshot'],'observed_teacher_models':identity['identity']}
        print(json.dumps({**r,'review':decision(r)},ensure_ascii=False))
    if not hits:print('검색 결과가 없습니다.')


if __name__=='__main__':
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='action',required=True);sub.add_parser('build')
    match=sub.add_parser('find');match.add_argument('query');match.add_argument('--limit',type=int,default=10);match.add_argument('--system')
    a=p.parse_args()
    if a.action=='build':
        s=build();print(len(s['runs']),s['records'],s['text_answers'],'unresolved',len(s['unresolved_questions']))
    else:find(a.query,a.limit,a.system)
