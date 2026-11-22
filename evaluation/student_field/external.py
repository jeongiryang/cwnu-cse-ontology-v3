"""A separately written set of student situations, sealed after the candidate build."""
import argparse
from hashlib import sha256
from pathlib import Path
from .bank import Bank,HERE,read,save
from .ledgers import ledgers


def main():
    p=argparse.ArgumentParser()
    p.add_argument('revision');p.add_argument('spec',type=Path);args=p.parse_args()
    b=Bank(int.from_bytes(sha256((args.revision+'/student-transfer').encode()).digest()[:8],'big'),'L5',
           exclude=[HERE/(s+'.json') for s in ['first500','blind100','confirmation50']])
    courses={r['course_name']:r for r in b.courses}
    one=lambda kind,field,value:next(r for r in b.by[kind] if r.get(field)==value)
    road=lambda course:one('RoadmapPlacement','course_name',course)
    rec=lambda course:one('Recommendation','course_name',course)
    restrict=lambda course:one('CourseRestriction','course_name',course)
    test=lambda literal:one('Exemption','score_literal',literal)
    track=one('CurriculumTrack','degree_track','단일전공')
    transfer=one('RequirementException','name','교양 영역별 최소학점 예외')
    career=next(r for r in b.by['CareerField'] if '공무원' in r['definition'])
    situations=[
      ('암호처럼 쓴 과목명','선배 메모에 GEA7261이라고만 적혀 있네요. 학과에서 권하는 목록 중 뭘 뜻하고 언제 듣길 권하는 거예요?','컴퓨터프로그래밍, 1학년 2학기 권장.',[rec('컴퓨터프로그래밍')]),
      ('보충 수강 계획','단일전공이고 교양 이수표에 29학점이 찍혔어요. 대학영어 면제를 받아도 최소 교양까지 5학점 더 들어야 한다는 계산 맞아요?','34−29=5학점. 면제로 별도 학점은 부여하지 않는다.',[track,test('700점')]),
      ('전공 전환 준비','전공을 44학점 인정받은 상태에서 컴공 복수전공으로 심사하면 전공 합계 기준에 닿기까지 몇 학점 남아요?','45−44=1학점.',[one('CurriculumTrack','degree_track','복수전공')]),
      ('학기 계획 비교','일반화학실험1이랑 일반화학실험2 중 가을에 복학하면 편성상 들을 수 있는 게 어떤 거예요?','일반화학실험2는 2학기, 일반화학실험1은 1학기.',[courses['일반화학실험1'],courses['일반화학실험2']]),
      ('두 칸 나눠 쓰기','수업계획표에서 웹프로그래밍의 실기를 학점이랑 혼동했어요. 이 두 칸에 들어가는 숫자를 알려주세요.','3학점, 실기 2시수.',[courses['웹프로그래밍']]),
      ('실습 수업의 영어명','해외 학교에 일반화학실험1 수업을 설명해야 해요. 학수번호랑 학교에서 쓰는 영문명을 같이 적어 줄래요?',f"{courses['일반화학실험1']['course_code']}, {courses['일반화학실험1']['english_name']}.",[courses['일반화학실험1']]),
      ('면제 서류의 경계값','지텔프 3급 85점하고 2급 64점 두 성적표가 있어요. 어느 기록을 내야 대학영어 면제 점수를 넘기거나 채우나요?','3급 85점은 충족, 2급 64점은 65점 기준 미달.',[test('Level 3: 85'),test('Level 2: 65')]),
      ('다른 학과 학생의 신청','세무 전공 친구가 현대생활과세금 장바구니에 넣었어요. 수강제한표에서 제한 학과와 실제 남은 자리를 모두 확인할 수 있나요?','제한 학과는 세무. 남은 자리는 실시간 수강신청 시스템에서 확인.',[restrict('현대생활과세금')]),
      ('졸업 후 진로 탐색','전산직 공무원으로 갈 수 있다고 하는데 학과 진로 안내에도 있나요? 다음 공채 일정도 여기서 확인되는지 궁금해요.','전산직 공무원이 진출 분야에 있다. 실제 공채 일정은 모집공고에서 확인.',[career]),
      ('선수 여부와 별표','로드맵 별표가 붙으면 필수교과목이라는 건가요, 무조건 앞 학기 수업을 먼저 들어야 한다는 뜻인가요?','별표는 필수교과목 표시이며 그 기호로 선수 조건을 정하지 않는다.',[one('Requirement','text',next(r['text'] for r in b.by['Requirement'] if r['excerpt_page']==15 and '필수교과목' in r['text']))]),
      ('포트폴리오 분류','프로그래밍언어론이 로드맵에서 어느 학년 몇 학기의 어느 전공능력 열에 있죠? 상담서에 한 줄로 옮기고 싶어요.','2학년 2학기 전공기초능력.',[road('프로그래밍언어론')]),
      ('학점으로 대체 가능한지','심층상담이 0학점이면 그 수업을 빼고 다른 전공 3학점을 더 들어도 필수 수업을 전부 들은 셈이에요?','심층상담은 0학점 전공필수로 1회 이상 필요하고 다른 과목의 학점으로 대체할 수 없다.',[courses['심층상담']]),
      ('교양 영역의 인정 기준','편입한 제 친구도 일반 신입생처럼 균형교양 네 영역에서 한 과목씩 모두 들어야 하나요?','편입생은 교양 영역별 의무 이수에서 제외. 일반 신입생은 네 영역별 각 1과목 이상.',[transfer,track]),
      ('연구실 지원 전 표 확인','자료구조와 웹프로그래밍의 영문명을 지원서 수강목록에 둘 다 써야 해요. 공식 명칭이 뭐죠?','Data Structure, Web Programming.',[courses['자료구조'],courses['웹프로그래밍']]),
      ('최소와 최대 구분','교양을 딱 42학점 들은 컴공 학생은 일반 교양 인정 상한을 넘긴 학점이 있어요?','컴공 일반 상한은 42학점이므로 초과 0학점.',b.by['CreditRecognitionCap'][:1]),
      ('예전 학번의 권장 과목','2023학년도 교육과정을 적용받고 있어요. 학과지정 과목 세 개 중 하나를 빼면 그 지정 때문에 졸업이 막혀요?','2021~2024 적용자는 학과지정 교과목 이수 의무 해제.',[one('TransitionClause','name','학과지정 교과목 이수 해제')])]
    for op,question,gold,refs in situations:
        b.add('별도 학생 상담',op,question,gold,refs,facts=['credits','course_code','english_name','practical_hours','offering_terms'])
    specs=ledgers(b,4,include_questions=False)
    for i,record in enumerate(read(HERE/'sheets/L5-cases.json')):
        status=record['expected']
        fields=[
          ('인정 구분 교차 확인','근로장학 신청 전이라 첨부한 내 성적표에서 전공 합계와 교양 인정학점을 각각 보고 싶어요. 최종 졸업 판정은 어떤지도 써주세요.','전공 78, 교양 34, 충족.'),
          ('낙제와 졸업 부족분','이 엑셀에서 낙제 과목 때문에 부족한 전공필수 학점과 전체 인정 총학점을 심사용으로 적어야 해요. 몇 학점씩인가요?','전공필수 3학점 부족, 전체 인정 127학점.'),
          ('총량과 빠진 영역','제 이수표의 총학점은 기준에 닿았을까요? 균형교양에서 빠진 영역 이름이 있으면 그 이름과 제 전체 판정을 같이 보여주세요.',record['title']),
          ('필수 누락과 합계','제 성적표는 총 130인 것으로 보여요. 그래도 졸업 가능한지, 안 된다면 빠진 전공필수 과목명을 알려주세요.',record['title'])]
        op,question,gold=fields[i]
        b.add('가상 엑셀 별도 상담',op,question,gold,[track],fixture=record['id'],source='개별 학생 합성 이수표와 독립 산출표',context=[i])
    b.finish(HERE/'external20.json',20)
    save(args.spec,specs)


if __name__=='__main__':main()
