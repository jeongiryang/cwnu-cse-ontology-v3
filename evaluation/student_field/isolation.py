"""Record evidence boundaries and exact normalized overlap using all recoverable past test prompts."""
from hashlib import sha256
from collections import defaultdict
import argparse
from .teacher import ROOT,HERE,OUT,read,save
from .bank import norm
from evaluation.qa_history import HISTORY,archived


def inspect(banks):
    historical=set()
    for p in (HISTORY/'runs').rglob('*.jsonl.gz'):
        if 'student-field' not in p.parts:
            historical.update(norm(r['input']) for r in archived(p) if r.get('input'))
    demonstrations=read(ROOT/'data/distilled-evidence.json')
    combined=read(OUT/'teacher-review.json')
    train=read(ROOT/'lab/distilled/artifact/training.json');fitted=set(train['train'])|set(train['dev'])
    pairs={norm(r.get('conditioned_question') or r['question']) for r in combined if r['accept'] and r['id'] in fitted}
    pairs.update(norm(r['question']) for r in demonstrations if r.get('question'))
    old={r['id']:r for r in read(ROOT/'reports/distillation/requests.json')}
    reviewed={r['id']:r for r in combined if r['accept']}
    for key in fitted:
        r=reviewed.get(key) or old[key]
        pairs.add(norm(r.get('conditioned_question') or r['question']))
    previous=set();res={}
    for bank in banks:
        f=HERE/(bank+'.json');qs=read(f)
        overlap=defaultdict(list)
        for q in qs:
            k=norm(q['question'])
            for key,source in [('past_runs',historical),('teacher',pairs),('previous_round',previous)]:
                if k in source:overlap[key].append(q['id'])
        res[bank]=dict(count=len(qs),distinct_text=len({norm(q['question']) for q in qs}),
            operations=len({q['operation'] for q in qs}),groups=len({q['group'] for q in qs}),fixtures=sum(bool(q.get('fixture')) for q in qs),
            sha256=sha256(f.read_bytes()).hexdigest(),exact_normalized_overlaps=dict(overlap))
        previous.update(norm(q['question']) for q in qs)
    result=dict(previous_archived_questions=len(historical),known_teaching_questions=len(pairs),banks=res,
        method="NFKC·공백·구두점 정규화. 다른 결정을 요구하는지 생성 절차와 정답을 별도 검토했다. 무작위 재료·수치가 다른 동일 유형도 포함하며 운영 학생의 자연 질문 표본은 아니다.")
    save(OUT/'isolation.json',result);return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('banks',nargs='+');print(inspect(p.parse_args().banks))
