"""Second separately composed set. Choose the courses only after the application revision is frozen."""
import argparse
import hashlib
from pathlib import Path
from .bank import Bank,HERE,choice,amount,named,name,alternatives,save
from .ledgers import ledgers


def build(b):
    for i in range(5):
        a,c,d=b.pick(b.ordinary,lambda a,c,d:0<a['credits']<c['credits'] and d['credits']>0,3)
        total=sum(r['credits'] for r in (a,c,d))
        b.add('수강 계획','세신규과목장학보고',f"학업장려금 계획서에 {alternatives([a,c,d])}를 한 줄로 합쳐 적으래요. 셋 다 처음 듣는데 이번 학기에 취득하려는 학점이 총 얼마죠?",
              f"세 과목 합계 {total}학점.",[a,c,d],amount(total,'학점'),facts=['credits'])
        a,c=b.pick(b.ordinary,lambda a,c:a['practical_hours']==c['practical_hours']==0 and a['theory_hours']>0 and c['theory_hours']>0)
        b.add('강의 부담','두수업실습없는지',f"{named(a)}와 {named(c)}를 같이 들을 때 실기 수업이 한 시간이라도 있나요? 따로 실습복 준비할지 고민돼요.",
              "두 과목 모두 실기 0시수. 수업 준비물 자체는 강의계획서에서 확인.",[a,c],dict(concepts=[['0시수','0시간','실기없','실기시수가없']]),facts=['practical_hours'])
        a,c,d=b.pick(b.balance,lambda a,c,d:a['area']==c['area']!=d['area'],3)
        b.add('교양 설계','세과목중유일영역',f"신청서 {alternatives(b.r.sample([a,c,d],3))} 중 다른 두 수업과 균형교양 영역이 겹치지 않는 하나에 표시해야 돼요. 어디에 표시하죠?",
              f"{name(d)}의 {d['area']} 영역만 다른 두 과목과 다르다.",[a,c,d],choice(d,[a,c]),facts=['area'])
        a,c=b.pick(b.roads,lambda a,c:a['year']==c['year'] and a['term']==c['term'] and a['major_ability']!=c['major_ability'])
        b.add('로드맵 활용','같은학기다른능력',f"로드맵에서 {named(a)}와 {named(c)}가 같은 학기에 있는데, 진로상담 때 두 과목의 전공능력 열을 각각 어떻게 적으면 되죠?",
              f"{name(a)}는 {a['major_ability']}, {name(c)}는 {c['major_ability']}.",[a,c],dict(concepts=[[a['major_ability']],[c['major_ability']]]))
        a,c=b.pick(b.courses,lambda a,c:a['category']=='전공필수' and a['credits']==3 and c['category']=='전공선택' and c['credits']==3)
        b.add('대체 이수','동일학점필수교환허용',f"전선 {named(c)}도 똑같이 3학점인데 이걸 통과한 걸로 전필 {named(a)} 자리를 갈음해도 졸업 심사를 넘길 수 있어요?",
              f"두 과목이 모두 3학점이어도 지정 필수 {name(a)}를 전선으로 대체할 수 없다.",[a,c],dict(concepts=[[name(a)],['대체','대신','필수']]),facts=['credits','category'],source='조교 인터뷰 지정 전공필수 대체')
        a,c=b.pick(b.ordinary,lambda a,c:a['course_name']!=c['course_name'] and a.get('english_name') and c.get('english_name') and len(c['english_name'])>7)
        b.add('영문 서류','서로다른두과목영문',f"교환 대학에 {named(a)}, {named(c)} 수업을 보낼 건데 번역기 대신 편성표의 두 영문 교과목명을 그대로 옮기고 싶어요. 각각 뭐라고 적혀 있어요?",
              f"{name(a)} = {a['english_name']}, {name(c)} = {c['english_name']}.",[a,c],dict(concepts=[[a['english_name']],[c['english_name']]]),facts=['english_name'])
    for r in b.by['CourseRestriction']:
        dept=r['text'].split(': ',1)[1].split(',',1)[0]
        b.add('수강제한 범위','제한표의범위와자리',f"다른 학과 친구가 {named(r)}의 수강제한을 알려줬어요. 표에 어떤 학과가 제한 대상으로 나오고, 그걸로 제 수강 정원까지 알 수 있나요?",
              f"제한 대상은 {dept}. 실제 잔여 정원은 해당 학기 시스템에서 확인한다.",[r],dict(concepts=[[dept],['정원','인원','수강신청']]))
    cases=[
      ('G-TELP 두 등급','G-TELP 2급 65점도 있고 3급 84점도 있어요. 대학영어 면제 서류로 하나 내면 어느 쪽이 기준을 만족해요?','2급 65점은 충족. 3급은 85점이라 84점으로는 미달.','Exemption',lambda r:r['test']=='G-TELP'),
      ('구·신텝스 구분','성적표에 New TEPS라고 쓰여 있고 264점이에요. 예전 점수 494보다 낮다고 바로 포기해야 하나요?','New TEPS 기준은 264점이므로 해당 점수로 점수 요건을 충족한다.','Exemption',lambda r:r['test']=='TEPS'),
      ('OPIc와 학점','면제원이 OPIc IM1으로 승인되면 대학영어를 들어서 받은 성적처럼 평균 성적표에 자동으로 2학점이 생겨요?','IM1은 면제 기준. 수업 이수가 면제되며 취득학점 2는 부여되지 않는다.','Exemption',lambda r:r['test']=='OPIc'),
      ('진로와 채용','교육과정에 적힌 졸업 후 진출 분야 중 공무원 경로가 궁금해요. PDF만으로 이번 달 공채 접수일도 알 수 있어요?','전산직 공무원이 진출 분야에 있다. 별도 공채 일정은 자료에 없다.','CareerField',lambda r:'공무원' in r['text']),
      ('상담 신청 학기','곧 4학년 1학기인데 심층상담 신청 학년이 지난 건가요? PDF에 실제로 신청 가능하다고 적힌 학년·학기 범위를 알고 싶어요.','전 학년 1·2학기 신청 가능. 4학년 1학기도 포함.','OfferingPolicy',lambda r:'심층상담' in r['name'])]
    for op,question,gold,k,pred in cases:
        rows=[r for r in b.by[k] if pred(r)]
        if not rows:raise ValueError(k)
        b.add('학생 종합 상담',op,question,gold,rows)


def main():
    p=argparse.ArgumentParser();p.add_argument('revision');p.add_argument('xlsx_spec',type=Path);a=p.parse_args()
    seed=int.from_bytes(hashlib.sha256((a.revision+'/independent-round-2').encode()).digest()[:8],'big')
    b=Bank(seed,'K5',exclude=[HERE/'first500.json',HERE/'blind100.json'])
    build(b);spec=ledgers(b,10,mode='holdout')
    used=set()
    for q,book in zip(b.items[-10:],spec):
        # Ask about an individual row as well as the overall file outcome.
        headers=book['headers'];ix=next(i for i,h in enumerate(headers) if h in ('과목명','교과목명'))
        course=next(c for row in book['rows'] for c in b.courses if row[ix]==name(c) and c['course_code'] not in used and c['category']=='전공선택' and c['credits']==3)
        used.add(course['course_code'])
        q.update(operation='성적표개별행과종합판정',question=f"첨부표에서 {named(course)} 한 과목 자체는 몇 학점으로 인정돼요? 그 과목을 포함한 제 전체 졸업 판정도 같이 알려주세요.",
                 gold=f"{name(course)} 인정 3학점, 전체 {q['answer']['audit_status']}.",answer=dict(audit_status=q['answer']['audit_status'],concepts=[[name(course)],['3학점']]))
        q['source_ids'].append(course['id']);q['pages']=sorted(set([*q['pages'],course['excerpt_page']]))
        q['check_fields']=['credits']
    b.finish(HERE/'confirmation50.json',50);save(a.xlsx_spec,spec)

if __name__=='__main__':main()
