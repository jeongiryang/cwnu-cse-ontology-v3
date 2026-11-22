"""Write a versioned, linked summary from completed adjudications and raw browser telemetry."""
import argparse
from collections import Counter,defaultdict
from .teacher import OUT,ROOT,HERE,read,save
from .assess import loadrun
from .report import latency,seconds
from evaluation.distillation.assess import records


def overview(prefix):
    legacy=ROOT/'reports/common-retest'
    verified=read(legacy/'verified-judgments.json');old=read(legacy/'manifest.json')
    lines=['# 학생 질문과 성적표 판정 평가','','화면에 처음 나타난 본문 글자와 스트림 완료를 제출 시점부터 측정했습니다. 부분정답은 정확도 분자에서 제외했습니다. 브라우저에서는 동시에 질문 하나만 실행했습니다. 실제 학생 개인정보 대신 가상 이수기록을 사용했습니다.','',
        '| 질문 | 버전 | 완전정답 | 부분 / 오답 / 오류 | 첫 글자 중앙값 / p95 | 완료 중앙값 / p95 |','|---|---|---:|---:|---|---|']
    summary={};more=[];routes={}
    def add(label,version,rs,js,url):
        tm=latency(list(rs.values()));g=Counter(j['grade'] for j in js.values())
        lines.append(f"| [{label}]({url}) | {version} | {g['P']}/{len(js)} ({100*g['P']/len(js):.1f}%) | {g['S']} / {g['F']} / {g['E']} | {seconds(tm['first_median'])} / {seconds(tm['first_p95'])} | {seconds(tm['done_median'])} / {seconds(tm['done_p95'])} |")
        return dict(count=len(js),grades=dict(g),latency=tm)
    for k,title in [('630','기존 630문항'),('common','기존 공통 36문항 + 성적표 4문항')]:
        k='verified-'+k
        summary[k.replace('verified-','historical-')]=add(title,'이전 27B',records(legacy/(k+'.jsonl')),verified[k],'../common-retest/README.md')
    banks={'500':('first500','새 학생 질문 500'),'100':('blind100','다음 독립 질문 100'),'50':('confirmation50','별도 독립 질문 50'),
        'noise':('ambiguity48','모호한·구어체 입력 48'),'bounds':('boundaries24','범위·사용자 신분·정상 질문 24'),
        'terms':('department-terms12','학과지정·권장 표현 12'),'repeat':('repetition24','같은 질문 세 번씩 24'),
        '630':('legacy630','기존 630문항'),'common':('common40','기존 공통 36문항 + 성적표 4문항'),'20':('external20','추가 독립 질문 20'),'8':('unseen8','새 질문 8'),'6':('challenge6','마지막 새 상담 6')}
    versions=[('frozen','고정본 최초'),('trial','1차 개선'),('release','2차 개선'),('final','3차 개선'),('verified','4차 개선')]
    if prefix not in {v[0] for v in versions}:versions.append((prefix,'최종 개선'))
    for k,(bank,label) in banks.items():
        for tag,version in versions:
            name=tag+'-'+k
            if not (OUT/(name+'-summary.json')).exists():continue
            qs,rs=loadrun(name,bank);js=read(OUT/(name+'-judgments.json'))
            info=add(label,version,rs,js,name+'-items.md')
            info.update({kk:vv for kk,vv in read(OUT/(name+'-summary.json')).items() if kk.startswith('file_') or kk=='product'})
            summary[name]=info
            if info.get('file_uploads'):
                more.append(f"| {label} · {version} | {info['file_engine_exact']}/{info['file_uploads']} | {info['file_chat_exact']}/{info['file_uploads']} | {seconds(info['file_median_ms'])} |")
            grouped=defaultdict(list)
            for r in rs.values():
                route=(r.get('terminal') or {}).get('trace',{}).get('routes',[])
                group='27B 근거 기반 생성' if 'parameterized' in route else '엑셀 결과' if 'audit' in route else '상담 범위·대화' if 'service' in route else '표·규정 직접 조회'
                grouped[group].append(r)
            routes[name]={g:dict(n=len(v),**latency(v)) for g,v in grouped.items()}
    lines+=['','초기 500문항은 12개 주제, 108가지 의사결정을 조합했습니다. 각각의 과목·상황·정답 근거를 작성한 합성 질문입니다. 처음 500개를 확인해 개선한 뒤 같은 500개를 다시 실행한 열은 회귀 검사입니다. 100문항, 50문항, 20문항, 8문항, 6문항은 각각 그 이전 개선 버전을 고정한 뒤 처음 제출했습니다. 이후 재실행 수치는 회귀 검사로 읽어야 합니다. [데이터 분리와 중복 검사](isolation.json)',
         '', '엑셀 J5-X016 부가 정답표의 전공합계에는 새 전공선택 3학점이 누락돼 있었습니다. 원본 파일에서 전공필수 21학점과 전공선택 60학점을 다시 더해 81학점을 확인했습니다. 최초 자동 비교에 표시된 불일치와 실제 응답은 그대로 보존했습니다.',
         '', '## 실제 XLSX 업로드와 후속 대화','', '| 질문·버전 | 파일 판정 일치 | 후속 대화 완전정답 | 업로드 판정 중앙값 |','|---|---:|---:|---:|',*more,
         '', '## 팀원 비교와 증류','','[공통 36문항 세 버전의 실제 답변과 대기·처리 시간](paired-common36.md) · [같은 24문항의 질문·양쪽 실제 답변·대기와 처리 시간](paired-time24.md) · [모호한 질문 48개 양쪽 결과](paired-noise.md) · [지도 후보 87개 채택·제외 원문](teacher-decisions.md) · [동일 질문 반복 결과](repetition.md)',
         '', '우리 화면은 이 PC에서 로컬 주소로 실행했습니다. LLM 추론은 연구실 RTX A6000에 연결했습니다. 팀원 화면은 인터넷 공개 주소에서 측정했습니다. 시간은 각 배포에서의 사용자 경험이며 네트워크 경로가 다릅니다.',
         '', '## 지식그래프와 처리 경로','','PDF 19쪽의 기존 노드 9,352개·관계 18,777개를 검증했습니다. 학과지정·학과권장 표현은 16쪽 권장 목록과 19쪽 경과조치로, 로드맵의 학년·학기 표현은 15쪽 실제 배치 칸으로, 졸업·균형교양 기준은 1쪽과 16쪽 기준 행으로 연결했습니다. 수강제한의 학점·시수와 제한 학과는 2쪽, 대학영어의 시험명·등급별 점수척도는 1쪽에 연결했습니다. 17~18쪽 전공 43개 과목에는 단일전공 이수구분과 부전공 필수 표시를 각각 연결했습니다. 용어 6개에 별칭 28개, 원문 연결 102개가 있고 모두 실제 PDF 칸과 일치합니다. [그래프 검증](graph-verification-v4.json) · [연결별 PDF 대조](graph-path-audit.json)',
         '', '우리 서비스는 인사·범위, 파일 판정, 표의 정확한 행 및 산술을 확인할 수 있는 요청에 직접 답합니다. 추가 근거 탐색이 필요한 질문에는 27B를 사용합니다. 아래는 최종 500문항의 실제 응답 경로입니다.','',
         '| 경로 | 건수 | 첫 글자 중앙값 / p95 | 완료 중앙값 / p95 |','|---|---:|---|---|']
    for g,v in routes.get(prefix+'-500',routes.get('release-500',{})).items():
        lines.append(f"| {g} | {v['n']} | {seconds(v['first_median'])} / {seconds(v['first_p95'])} | {seconds(v['done_median'])} / {seconds(v['done_p95'])} |")
    lines+=['','## 어디서 틀렸고 무엇을 바꿨는지','',
        '- 고정본에서는 500개 중 171개가 올바른 원문 행을 찾아도 비교·선택·차이 계산을 끝내지 못했습니다. 27개는 학점과 이론·실기 시수처럼 다른 열을 읽었고, 25개는 엑셀에서 계산한 항목을 채팅 답변에 연결하지 못했습니다. 표 속성·연산을 분리하고 파일 판정에서 요청한 항목을 함께 전달했습니다.',
        '- 1차 개선 뒤 남은 500문항의 오답 8개는 정규학기 간격을 묻는 “계산”이 일반 산술로 분류된 경우입니다. 로드맵 어휘와 36개 실제 배치 칸을 연결했습니다. 과목명 변경 문의는 조교의 동일·대체 지정 규정을 우선 조회하도록 했습니다.',
        '- 다음 100문항에서는 취득학점의 합과 최소기준까지의 부족량을 혼동했거나, 올바른 산술 결과가 근거 검증에서 사라졌습니다. 명시한 학생 이력과 교과목 행을 해당 기준 행에 연결해 연산 결과까지 검증합니다.',
        '- 별도 50문항의 최초 답변에서 엑셀 종합 판정과 한 과목의 인정행을 함께 표시하지 못했고, 로드맵에서 질문한 전공능력 열을 같은 학기 여부로 잘못 해석했습니다. 세 과목 비교에서 수강 이력을 단정한 사례도 있었습니다. 개별 이수행과 판정을 함께 전달하고 요청한 열과 실제 수강 이력을 구분하도록 고쳤습니다.',
        '- 수강제한 표의 3/3을 수강 정원으로 읽거나 G-TELP의 등급별 점수를 섞는 문제가 있어 학점·시수, 등급과 최저점을 출처가 있는 그래프 속성으로 분리했습니다. 일반 신입생과 편입생을 비교하는 질문도 각 유형이 실제로 채워야 하는 영역별 조건까지 안내합니다.',
        '- 새 20문항의 첫 시도에서 대학영어 면제의 취지는 맞았지만, 학생이 알려준 교양 29학점과 최소 34학점의 차이인 5학점을 답하지 않았습니다. 인정된 교양 학점과 면제 조건을 함께 읽어 실제 부족분을 계산했습니다. 성적표에서도 고급자료구조가 미이수인데 별개 과목인 자료구조를 설명하는 경우를 찾아 전체 과목명과 실제로 질문한 범위로 조회했습니다.',
        '- 다음 회차에는 모델이 자료구조의 마지막 결론은 맞혔지만 첫 문장에서 부전공 필수가 아니라고 모순되게 답했습니다. 단일전공 이수구분과 부전공 ※ 표시를 43개 전공 과목 각각에 별도 속성으로 연결해 유형별 답변에 사용합니다. 대체·동일교과목 조회와 총취득·인정상한 구분에서 오래 걸린 문항도 확인된 원자료로 바로 답하도록 개선했습니다.',
        '', '각 표의 질문 이름을 열면 부분정답·오답·지연 사례마다 질문, 실제 답변, 원자료, 실패 단계, 소요시간이 나옵니다. 최초·재검사 원문을 모두 찾을 수 있습니다. [전체 질문·실제 답변 이력](../qa-history/README.md)']
    first={'500':'frozen','100':'trial','50':'release','20':'final','8':'verified','6':'promoted'}
    intro=['## 새 문항의 첫 시도와 최종 재검사','',
           '| 학생 질문 | 처음 본 버전의 완전정답 | 이번 버전의 완전정답 |','|---|---:|---:|']
    for suffix,initial in first.items():
        before=summary.get(initial+'-'+suffix);after=summary.get(prefix+'-'+suffix)
        if before and after:
            intro.append(f"| {suffix}개 | [{before['grades'].get('P',0)}/{before['count']}]({initial}-{suffix}-items.md) | [{after['grades'].get('P',0)}/{after['count']}]({prefix}-{suffix}-items.md) |")
    intro+=['','첫 시도는 해당 문항을 학습이나 개선에 쓰기 전에 얻은 성적입니다. 같은 묶음의 재검사는 수정 효과를 보여줍니다. 각 점수를 열면 문항별 실제 답변·원문 근거·시간을 볼 수 있습니다. [문항 중복 대조](isolation.json)','', '## 전체 정확도와 시간','']
    lines[4:4]=intro
    save(OUT/'comparison.json',dict(tests=summary,routes=routes))
    (OUT/'README.md').write_text('\n'.join(lines)+'\n',encoding='utf8',newline='\n')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('prefix');overview(p.parse_args().prefix)
