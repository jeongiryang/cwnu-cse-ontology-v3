"""Build the next student corpus only from fully reviewed independent teacher inputs."""
import argparse
import gzip
import hashlib
import json
import unicodedata
from pathlib import Path
from evaluation.distillation.publish_evidence import surface
from .teacher import ROOT,HERE,OUT,read,save


def norm(s):
    text=unicodedata.normalize('NFKC',s).casefold()
    return ''.join(c for c in text if unicodedata.category(c)[0] not in ('P','Z','C'))


def log(stem):
    return [json.loads(l) for l in (OUT/(stem+".jsonl")).read_text('utf8').splitlines()]


def fingerprint(s):return hashlib.sha256(s.encode()).hexdigest()


def curate(fixture_dir,voice_reviews):
    catalog={n['id']:n['properties'] for n in json.loads(gzip.decompress((ROOT/'data/curriculum.json.gz').read_bytes()))['nodes']}
    baseline=read(ROOT/'reports/distillation/verified.json')
    archived_pairs={x['id']:x for x in baseline}
    accepted={norm(x['question']):x for x in baseline}
    history=[]
    def record(key,r,q,good,reason,refs,kind,fields=(),prompt=None,personal=False):
        text=r.get('answer') or r.get('text') or ''
        sig=fingerprint(text);student_input=prompt if prompt is not None else q
        history.append(dict(id=key,question=q,conditioned_question=student_input if prompt else None,answer=text,answer_sha256=sig,
                            accept=good,reason=reason,source_ids=refs))
        if not good:return
        if not text:raise ValueError("An empty answer cannot supervise a student")
        accepted[norm(student_input)]=dict(id=key,question=student_input,answer=text,kind=kind,fields=list(fields),source_ids=refs,
                  answer_sha256=sig,ephemeral_context=personal)
    wrong={"FIELD-T-014":"PDF의 성인학습자 관련 학과 26학점 특례를 안내하지 않았다.",
           "FIELD-T-041":"원문에 존재하는 과목의 근거가 없다고 답하며 6학점 합계를 제공하지 않았다.",
           "FIELD-T-043":"42학점 상한을 답했지만 47에서 초과한 5학점을 묻는 부분을 빠뜨렸다."}
    original={q['id']:q for q in read(HERE/'teacher-questions.json')}
    for r in log('teacher-current'):
        i=r['id'];q=original[i]
        if r['sha256']!=fingerprint(r['answer']):raise ValueError(i)
        refs=q.get('source_ids') or archived_pairs[q['earlier_id']]['source_ids']
        record(i,r,q['question'],i not in wrong,wrong.get(i,"질문에서 요청한 값과 설명을 원자료에 대조해 일치."),refs,q['kind'],q.get('fields',[]))
    documents={r['id']:r for r in read(fixture_dir/'input.json')}
    used_personal=set()
    for label in ('labeled','table'):
        for r in log('teacher-personal-'+label):
            ident=r['id'];profile=documents[r['case']];sig=fingerprint(r['answer'])
            is_good=ident=='PORT-01-2' and '확정할 수 없' in r['answer'] and r['http_status']==200
            good=is_good and sig not in used_personal
            why=("두 과목만 있는 일부 이력으로 졸업 전체를 확정할 수 없다는 결론이 원본과 일치." if good else
                 "동일하게 검증된 개인 문답의 중복 수집." if is_good else
                 "개인 취득 이력을 적용한 요청 결과가 원본 가상 성적표에 대한 독립 정답과 일치하지 않음. "+r['gold'])
            if good:used_personal.add(sig)
            context="제시된 일부 이수내역: "+", ".join(f"{nm} {cr}학점 {grade}" for _,nm,cr,grade,_ in profile['rows'])+".\n"
            record(label.upper()+"-"+ident,r,r['question'],good,why,[r['case']],"advice",prompt=context+r['question'] if good else None,personal=True)
    v={q['id']:q for q in read(HERE/'ambiguity-teaching.json')}
    approved=read(voice_reviews)
    for r in log('teacher-ambiguity-train'):
        q=v[r['id']];m=approved[r['id']]
        if fingerprint(r.get('text',''))!=m['sha256']:raise ValueError("Review does not match collected answer: "+r['id'])
        record(r['id'],r,q['question'],m['accept'],m['reason'],m['source_ids'],m['kind'],personal=not m['source_ids'])
    if len(approved)!=len(v):raise ValueError("Incomplete review of teacher-only ambiguity questions")
    corpus=list(accepted.values())
    avoid={norm(q['question']) for f in ('first500','ambiguity48','boundaries24','department-terms12') for q in read(HERE/(f+'.json'))}
    overlap=[q['id'] for q in corpus if norm(q['question']) in avoid]
    if overlap:raise ValueError(f"Teaching/test overlap: {overlap}")
    if len({x['id'] for x in corpus})!=len(corpus):raise ValueError("Duplicate example identity")
    save(OUT/'teacher-review.json',history);save(OUT/'verified-teaching.json',corpus)
    return len(corpus)


def publish():
    rows=read(OUT/'verified-teaching.json');training=read(ROOT/'lab/distilled/artifact/training.json')
    if training['teacher_sha256']!=hashlib.sha256((OUT/'verified-teaching.json').read_bytes()).hexdigest():raise ValueError("Weights and examples differ")
    allowed=set(training['train']);interviews={q["id"] for q in read(ROOT/"evaluation/questions.json") if "interview_answer" in q}
    graph={n['id']:n['properties'] for n in json.loads(gzip.decompress((ROOT/'data/curriculum.json.gz').read_bytes()))['nodes']}
    examples=[]
    for ex in rows:
        if ex['id'] not in allowed or ex.get('ephemeral_context'):continue
        item={key:ex[key] for key in ('id','kind','question','answer','source_ids','fields')}
        if ex['kind']=='catalog' and ex['source_ids'] and ex['source_ids'][0] in graph:item['template']=surface(ex,graph[ex['source_ids'][0]])
        item['interview_facts']=[ex['answer']] if ex['kind']=='ta' and any(ref in interviews for ref in ex['source_ids']) else []
        examples.append(item)
    save(ROOT/'data/distilled-evidence.json',examples)
    print('runtime demonstrations',len(examples))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['build','publish']);p.add_argument('--fixtures',type=Path);p.add_argument('--voice',type=Path);a=p.parse_args()
    if a.action=='publish':publish()
    else:print('distinct verified teaching pairs',curate(a.fixtures,a.voice))
