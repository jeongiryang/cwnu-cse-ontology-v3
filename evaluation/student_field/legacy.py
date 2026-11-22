"""Reuse past semantic readings only for the same question and equivalent visible reply."""
from evaluation.common_retest import review
from evaluation.distillation.assess import records
from .conclusions import equivalents
from .teacher import read


def historical(qs,rows,name):
    kind='630' if name=='legacy630' else 'common'
    archive=read(review.OUT/'verified-judgments.json')
    forms={}
    for run,marks in archive.items():
        if not run.endswith('-'+kind):continue
        for k,r in records(review.OUT/(run+'.jsonl')).items():
            if r['outcome']=='done' and r.get('wire_matches_ui') and not r.get('audit',{}).get('differences'):
                forms[k,equivalents(r['text'])]=marks[k]
    computed,_=review.all_marks({'field-'+kind:rows})
    results={}
    for q in qs:
        k=q['id'];r=rows[k]
        j=forms.get((k,equivalents(r.get('text','')))) or computed['field-'+kind].get(k)
        if j:
            results[k]=dict(grade=j['grade'],reason=j['reason'],stage=j.get('stage') or j.get('method') or '동일 답변 원문 대조')
    return results
