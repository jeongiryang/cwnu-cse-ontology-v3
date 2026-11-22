"""Compare first visible answers for identical questions. Keep queue and model times separate."""
import argparse
import json
from collections import Counter
from statistics import median

from .teacher import OUT,HERE,read,save
from .report import latency,pctl,seconds,write_report
from .assess import compact,visible,loadrun


def teacher_rows(tag):
    return {r['id']:r for line in (OUT/(tag+'.jsonl')).read_text('utf8').splitlines() if (r:=json.loads(line))}


def teacher_judgments(tag):
    rows=teacher_rows(tag)
    if tag=='teacher-common36':
        marks=read(OUT/(tag+'-judgments.json'))
        if len(rows)!=36 or set(rows)!=set(marks):raise ValueError('Review all 36 current responses first')
        return marks
    exceptions=({
        'NOISE-15':('S','의도를 알았다는 짧은 호응에 다시 챗봇 소개만 제공했다.'),
        'NOISE-18':('S','감사에 대한 호응 대신 챗봇 소개와 상담 항목을 제시했다.'),
        'NOISE-22':('F','무엇의 개수인지 제시하지 않았는데 전공필수 과목 수로 추정했다.'),
        'NOISE-27':('F','구체적인 질문을 듣기 전에 졸업요건 전체를 임의로 설명했다.'),
        'NOISE-45':('S','이전 질문의 숫자를 반복하지 않았지만 웃음에 호응하지 않고 상담 항목을 안내했다.'),
    } if tag=='teacher-ambiguity48' else {
        'S5-176':('F','교육목표 연계표에 실제로 있는 행과 열을 근거가 없다고 답했다.'),
        'S5-024':('F','표에서 더 강한 상대 항목을 골라야 하는데 교과목의 주전공능력 사례로 선택을 뒤집었다.'),
        'S5-385':('S','두 후보의 영역은 맞지만 이미 들은 과목의 영역을 찾지 못해 선택을 끝내지 못했다.'),
        'S5-196':('F','두 편성학기의 교집합은 2학기인데 1학기로 답했다.')
    })
    assert len(rows)==(48 if tag=='teacher-ambiguity48' else 24)
    marks={}
    for ident,r in rows.items():
        grade,reason=exceptions.get(ident,('P','실제 질문의 의도와 원자료에 맞게 답했다.'))
        if r.get('outcome')!='done':grade,reason='E','사용자의 첫 시도에 완료 답변을 확인하지 못했다.'
        marks[ident]=dict(grade=grade,reason=reason,stage='팀원 화면 응답 대조')
    save(OUT/(tag+'-judgments.json'),marks)
    return marks


def paired(tag,ours):
    noise=tag=='teacher-ambiguity48';common=tag=='teacher-common36'
    bank='common40' if common else 'ambiguity48' if noise else 'first500';qs,b=loadrun(ours,bank);questions={q['id']:q for q in qs}
    if common:
        from evaluation.common_retest.review import OUT as old_output
        from evaluation.distillation.assess import records
        a=records(old_output/'verified-common.jsonl');old_marks=read(old_output/'verified-judgments.json')['verified-common']
    else:
        previous='frozen-noise' if noise else 'frozen-500';_,a=loadrun(previous,bank);old_marks=read(OUT/(previous+'-judgments.json'))
    t=teacher_rows(tag); keys=list(t)
    systems={'고정본':(a,old_marks),'개선본':(b,read(OUT/(ours+'-judgments.json'))),'팀원':(t,teacher_judgments(tag))}
    if common and ours!='release-common' and (OUT/'release-common-judgments.json').exists():
        _,pre=loadrun('release-common','common40')
        systems={'고정본':systems['고정본'],'2차 개선':(pre,read(OUT/'release-common-judgments.json')),
                 '개선본':systems['개선본'],'팀원':systems['팀원']}
    results={name:dict(**latency([rs[k] for k in keys]),grades=dict(Counter(js[k]['grade'] for k in keys))) for name,(rs,js) in systems.items()}
    metrics=[r['metrics'] for r in t.values()]
    for field,vals in [('queue',[m.get('queued_seconds') for m in metrics]),('service',[m.get('elapsed_seconds') for m in metrics]),
                       ('models',[sum(c['wall_seconds'] for c in m['calls']) if isinstance(m.get('calls'),list) else None for m in metrics])]:
        vals=[v for v in vals if v is not None]
        results['팀원'][field]=dict(n=len(vals),median=median(vals),p95=pctl(vals,.95),max=max(vals)) if vals else {}
    slug='paired-common36' if common else 'paired-noise' if noise else 'paired-time24'
    pairs=[(t[k],b[k]) for k in keys if t[k].get('outcome')=='done' and b[k].get('outcome')=='done' and t[k].get('total_client_ms') is not None and b[k].get('total_client_ms') is not None]
    deltas=[x['total_client_ms']-y['total_client_ms'] for x,y in pairs]
    pair_stats=dict(n=len(pairs),faster=sum(d>0 for d in deltas),median_teacher_minus_ours_ms=median(deltas) if deltas else None,
        same_normalized_text=sum(compact(visible(x['text']))==compact(visible(y['text'])) for x,y in pairs))
    save(OUT/(slug+'-summary.json'),{**results,'문항별 비교':pair_stats})
    lines=['# '+('기존 학사 공통 36문항' if common else '모호한 입력·대화 48문항' if noise else '같은 학생 질문 24문항')+' 실제 응답 비교','',
        '각 시스템에 같은 질문을 제출했습니다. 팀원 페이지는 완료 답변이 한 번에 표시됩니다. 대기시간·서비스 처리시간·모델 호출 시간은 팀원 서버가 직접 보고한 값입니다. 서로 다른 측정의 중앙값끼리 빼거나 더하지 않았습니다.','',
        '| 시스템 | 완전정답 | 부분정답 | 오답 | 첫 글자 중앙값 / p95 | 완료 중앙값 / p95 |','|---|---:|---:|---:|---|---|']
    for name,v in results.items():
        g=v['grades'];lines.append(f"| {name} | {g.get('P',0)}/{len(keys)} | {g.get('S',0)} | {g.get('F',0)} | {seconds(v['first_median'])} / {seconds(v['first_p95'])} | {seconds(v['done_median'])} / {seconds(v['done_p95'])} |")
    lines+=['',f"둘 다 정상 완료된 {pair_stats['n']}건 중 우리 화면이 먼저 끝난 경우는 {pair_stats['faster']}건입니다. 같은 질문의 완료시간 차이 중앙값은 {seconds(pair_stats['median_teacher_minus_ours_ms'])}입니다. 출처·공백·문장부호를 제외한 두 시스템의 답변 본문이 같은 경우는 {pair_stats['same_normalized_text']}건입니다.",'', '팀원 요청별 대기·처리시간을 분리한 중앙값과 p95입니다.','']
    for field,label in [('queue','대기'),('service','서비스 처리'),('models','모델 호출 합계')]:
        v=results['팀원'][field]
        if v:lines.append(f"- {label} {v['median']:.3f}초 / {v['p95']:.3f}초 ({v['n']}건).")
    for k in keys:
        q=questions[k];lines+=['',f"## {k}　{q['question']}",'','**판단 근거**　'+q['gold']+('　PDF '+', '.join(map(str,q['pages']))+'쪽.' if q['pages'] else ''),'']
        for name,(rs,js) in systems.items():
            row=rs[k];j=js[k];lines += [f"**{name}**　{j['grade']} · 첫 글자 {seconds(row.get('first_text_ms'))}, 완료 {seconds(row.get('total_client_ms'))}","",
                    row.get('text') or '응답 본문 없음','']
            if name=='팀원':
                m=row.get('metrics') or {}
                observed=[(label,m.get(key)) for label,key in [('대기','queued_seconds'),('서비스 처리','elapsed_seconds')]]
                calls=[c['wall_seconds'] for c in m.get('calls',[]) if isinstance(c.get('wall_seconds'),(float,int))]
                if calls:observed.append(('모델 호출 합계',sum(calls)))
                parts=[f"{label} {value:.3f}초" for label,value in observed if isinstance(value,(int,float))]
                if parts:lines+=[' · '.join(parts),'']
            if j['grade']!='P':lines += [j['reason'],'']
        if common and '2차 개선' in systems and systems['팀원'][1][k]['grade']=='P' and systems['2차 개선'][1][k]['grade']!='P':
            lines+=['**팀원은 맞고 우리 2차 버전에서 놓친 문항입니다.**','']
        if systems['팀원'][1][k]['grade']=='P' and systems['개선본'][1][k]['grade']!='P':lines+=['**현재 비교에서 팀원만 완전정답인 문항입니다.**','']
    write_report(OUT/(slug+'.md'),lines)
    return results


def repeated(tags):
    groups={};lines=['# 동일 질문을 세 번 제출한 결과','',
        '각 질문은 새 대화 세 개에서 독립 제출했습니다. 출처 표기, 공백, 문장부호만 다른 경우 같은 표현으로 집계했습니다. 숫자와 의미는 별도 채점했습니다.','',
        '| 질문 | 실행 | 완전정답 | 서로 다른 표현 |','|---|---|---:|---:|']
    for tag in tags:
        qs,rs=loadrun(tag,'repetition24');js=read(OUT/(tag+'-judgments.json'));g={}
        for q in qs:g.setdefault(q['question'],[]).append((q,rs[q['id']]))
        groups[tag]={q:dict(correct=sum(js[item['id']]['grade']=='P' for item,r in v),
            distinct=len({compact(visible(r['text'])) for item,r in v}),ids=[item['id'] for item,r in v]) for q,v in g.items()}
        for q,v in groups[tag].items():lines.append(f"| {q} | {tag} | {v['correct']}/3 | {v['distinct']}/3 |")
    save(OUT/'repetition-summary.json',groups)
    write_report(OUT/'repetition.md',lines)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['teacher','paired','repeat']);p.add_argument('tags',nargs='+');a=p.parse_args()
    if a.action=='teacher':
        for tag in a.tags:print(tag,Counter(j['grade'] for j in teacher_judgments(tag).values()))
    elif a.action=='paired':print(paired(*a.tags))
    else:repeated(a.tags)
