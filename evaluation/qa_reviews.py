"""Join score and teaching decisions without overwriting a captured reply."""
from functools import lru_cache
from .qa_history import ROOT,read


@lru_cache(maxsize=128)
def document(path):
    return read(path) if path.exists() else {}


def decision(entry):
    p=ROOT/entry['source'];ident=entry['id'];tag=p.stem;area=p.parent
    if 'history-replay' in p.parts or 'grounded-writer' in p.parts:
        if ident.endswith('/file'):
            return document(area/'workbook-judgments.json').get(ident.removesuffix('/file'),{})
        return document(area/'judgments.json').get(entry.get('attempt_key'),{}) if not ident.endswith('/prior') else {}
    if ident.endswith('/prior') or ident.endswith('/file'):return {}
    if area.name=='student-field' and tag.startswith('teacher'):
        key=(tag.rsplit('-',1)[-1].upper()+'-'+ident) if tag.startswith('teacher-personal') else ident
        rows=document(area/'teacher-review.json')
        r=next((r for r in rows if r['id']==key and r['answer_sha256']==entry.get('raw_answer_sha256')),None) if isinstance(rows,list) else None
        if r:
            training=document(ROOT/'lab/distilled/artifact/training.json')
            split=next((name for name in ('train','dev') if key in training.get(name,[])),None)
            return {'teacher_accepted':r['accept'],'reason':r['reason'],'fit_split':split,'references':r['source_ids']}
    if area.name=='distillation' and tag=='teacher':
        r=document(area/'teacher-review.json').get(ident,{})
        return {'teacher_accepted':r.get('accept'),'reason':r.get('reason')} if r else {}
    if area.name=='student-field':
        return document(area/(tag+'-judgments.json')).get(ident,{})
    if area.name=='performance':
        return document(area/(tag+'-judgments.json')).get(entry.get("attempt_key"),{})
    for name in ['verified-judgments.json','release-judgments.json','final-judgments.json','judgments.json']:
        g=document(area/name)
        if not isinstance(g,dict):continue
        row=g.get(tag,{}).get(ident,{})
        if not row and 'benchmark630' in p.parts and 'single' in tag:row=g.get(ident,{}).get(tag.replace('-single',''),{})
        if row:return row
    return {}
