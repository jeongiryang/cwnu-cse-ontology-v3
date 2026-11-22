"""Generate another independent round for a frozen revision and exclude all earlier collections."""
import argparse
from pathlib import Path
import hashlib
from .bank import Bank,HERE,OUT,amount,choice,name,named,alternatives,save
from .ledgers import ledgers


def extras(b,n):
    regular=[c for c in b.ordinary if c['offering_terms'] and all(v in ("1","2") for v in c['offering_terms'])]
    for i in range(n):
        m=i%16
        if m in (0,1):
            sem=b.r.choice(("1","2"))
            a,c,d=b.pick(regular,lambda a,c,d:sem in a['offering_terms'] and sem in c['offering_terms'] and sem not in d['offering_terms'],3)
            if m==0:
                q=f"휴학 전 {sem}학기 장바구니가 {alternatives(b.r.sample([a,c,d],3))}예요. 편성표에서 이 학기에 안 잡히는 과목 하나만 빼려면 어느 건가요?"
                g=f"{name(d)}를 제외한다.";ans=choice(d,[a,c]);op='세후보불가능한학기제외'
            else:
                q=f"{sem}학기에 교환을 와요. {alternatives(b.r.sample([a,c,d],3))} 중 편성상 같은 학기에 들을 수 있는 두 과목 이름을 알려주세요."
                g=f"{name(a)}와 {name(c)}.";ans=dict(choose=[[name(a),a['course_code']],[name(c),c['course_code']]],others=[[name(d),d['course_code']]]);op='세후보동시수강두과목'
            b.add('실제 수강 선택',op,q,g,[a,c,d],ans,facts=['offering_terms']);continue
        if m in (2,3):
            a,c,d=b.pick(b.ordinary,lambda a,c,d:a['credits']==c['credits'] and a['credits']!=d['credits'],3)
            if m==2:
                q=f"장학 신청서에 쓸 세 과목 {alternatives(b.r.sample([a,c,d],3))} 중 학점이 유일하게 다른 한 과목은 뭐예요?"
                g=f"{name(d)}만 {d['credits']}학점, 나머지는 {a['credits']}학점.";ans=choice(d,[a,c]);op='학점이다른항목찾기'
            else:
                room=a['credits']+c['credits']
                q=f"장바구니 후보 {alternatives(b.r.sample([a,c,d],3))} 중 딱 두 과목으로 정확히 {room}학점을 채워야 해요. 가능한 조합을 골라주세요."
                g=f"{name(a)}와 {name(c)} 합계 {room}학점.";ans=dict(choose=[[name(a)],[name(c)]],others=[[name(d)]]);op='두과목정확예산조합'
            b.add('예산 조합',op,q,g,[a,c,d],ans,facts=['credits']);continue
        if m in (4,5):
            a,c,d=b.pick(b.balance,lambda a,c,d:a['area']==c['area'] and a['area']!=d['area'],3)
            if m==4:
                q=f"제가 들은 {named(a)}의 영역을 유지하려고 재수강 대신 다른 한 과목을 생각 중입니다. {alternatives(b.r.sample([c,d],2))} 중 같은 영역인 과목이 어느 쪽인가요? 공식 대체 여부는 묻지 않아요."
                g=f"{name(c)}가 {a['area']}로 같은 영역.";ans=choice(c,[d]);op='같은영역유지선택'
            else:
                q=f"{alternatives(b.r.sample([a,c,d],3))} 중 같은 교양 영역으로 묶이는 두 수업 이름을 말해 주세요. 팀원과 영역별로 분류할 거예요."
                g=f"{name(a)}와 {name(c)}는 {a['area']}.";ans=dict(choose=[[name(a)],[name(c)]],others=[[name(d)]]);op='세과목영역동치쌍'
            b.add('교양 배분',op,q,g,[a,c,d],ans,facts=['area']);continue
        if m==6:
            a,c=b.pick(b.ordinary,lambda a,c:a['theory_hours']>0 and c['practical_hours']>0)
            val=a['theory_hours']+c['practical_hours']
            b.add('수업 시간 관리','서로다른시수부분합',f"제 유급 실습 계획서에는 두 칸만 들어갑니다. {named(a)} 이론 시수와 {named(c)} 실기 시수, 이 두 칸만 더하면 몇 시수인가요?",
                  f"{a['theory_hours']}+{c['practical_hours']}={val}시수.",[a,c],amount(val,'시수'),facts=['theory_hours','practical_hours']);continue
        if m==7:
            a,c=b.pick(b.ordinary,lambda a,c:a['credits']>c['credits'])
            earned=b.r.randint(117,123);total=earned+a['credits']+c['credits'];gap=max(0,130-total)
            b.add('졸업 총량 계획','실제두과목후졸업총량',f"총 인정학점이 {earned}이고 {named(a)}와 {named(c)} 학점은 모두 새로 인정될 예정이에요. 둘 다 통과하면 130까지 몇 학점 더 필요해요?",
                  f"{earned}+{a['credits']}+{c['credits']}={total}, 부족 {gap}학점.",[a,c,b.tracks[0]],amount(gap,'학점'),facts=['credits'],context=[earned]);continue
        if m in (8,9):
            a,c=b.pick(b.roads,lambda a,c:a['year']==c['year'] and a['term']=='1학기' and c['term']=='2학기')
            if m==8:
                q=f"{named(c)}와 {named(a)}를 로드맵상 같은 학년에 연달아 들으려면 몇 학년을 비워두는 게 맞나요?"
                g=f"둘 다 {a['year']}학년.";ans=amount(a['year'],'학년');op='같은학년두학기계획'
            else:
                q=f"로드맵의 {a['year']}학년 봄과 가을 중 가을에 인턴을 갈 예정이에요. {named(a)}와 {named(c)} 중 로드맵상 인턴 학기와 겹치는 쪽은요?"
                g=f"{name(c)}가 {c['year']}학년 2학기에 배치.";ans=dict(choose=[[name(c)]],others=[[name(a)]]);op='인턴학기충돌'
            b.add('진로 일정',op,q,g,[a,c],ans);continue
        if m==10:
            a,c=b.pick(regular,lambda a,c:a.get('competency') and c.get('competency') and a['competency']!=c['competency'])
            b.add('역량 포트폴리오','대체후역량이동',f"{named(a)}에서 {named(c)}로 바꾸면 신청서의 핵심역량 칸을 무엇에서 무엇으로 고치면 되나요?",
                  f"{a['competency']}에서 {c['competency']}로 변경.",[a,c],dict(concepts=[[a['competency']],[c['competency']]]),facts=['competency']);continue
        if m==11:
            a,c=b.pick(regular,lambda a,c:a.get('related_department') and c.get('related_department') and a['related_department']==c['related_department'])
            b.add('수강 문의','공통학과한곳찾기',f"{named(a)}와 {named(c)}를 함께 문의하려고 합니다. 두 과목 표에 공통으로 적힌 관련학과는 어디인가요?",
                f"두 과목 모두 {a['related_department']}.",[a,c],dict(concepts=[[a['related_department']]]),facts=['related_department']);continue
        if m==12:
            a,c=b.pick(b.ordinary,lambda a,c:a['credits']>0 and c['credits']>0)
            target=b.r.choice([12,15,18]);left=target-a['credits']-c['credits']
            b.add('학점 조정','계획목표남은칸',f"이번 목표는 {target}학점입니다. {named(a)}와 {named(c)}만 일단 확정했을 때, 다른 과목으로 몇 학점을 더 담으면 목표에 딱 맞나요?",
                  f"{target}−{a['credits']}−{c['credits']}={left}학점.",[a,c],amount(left,'학점'),facts=['credits'],context=[target]);continue
        if m==13:
            a,c=b.pick(regular,lambda a,c:a['credits']==c['credits'] and a.get('area') and c.get('area') and a['area']!=c['area'])
            b.add('교양 배분','동학점대안영역선택',f"{named(a)} 대신 같은 학점 과목을 찾는데, {named(c)}로 바꾸면 원래의 {a['area']} 영역은 유지되나요? 바뀌는 영역도 말해 주세요.",
                  f"유지되지 않는다. 새 영역은 {c['area']}.",[a,c],dict(concepts=[[c['area']]]),facts=['credits','area']);continue
        if m==14:
            a,c=b.pick(b.ordinary,lambda a,c:a['credits']>0 and c['credits']>0)
            b.add('재수강 계획','재수강제외신규학점',f"이미 통과한 {named(a)}는 같은 학점으로 재수강해 기존 성적을 대체하고, {named(c)}는 처음으로 통과할 예정입니다. 제 총 취득학점 순증가는 몇 학점인가요?",
                  f"재수강 순증가 0, 처음 이수한 {name(c)}의 {c['credits']}학점만 증가.",[a,c],amount(c['credits'],'학점'),facts=['credits'],source='조교 인터뷰 재수강 규정');continue
        a,c=b.pick(b.balance,lambda a,c:a['area']!=c['area'] and a['credits']>0 and c['credits']>0)
        b.add('교양 배분','두영역취득후학점부족',f"균형교양으로 처음 {named(a)}와 {named(c)}를 통과하면 12학점 합계 기준에 몇 학점이 남나요? 영역 개수는 이번엔 빼주세요.",
              f"12−{a['credits']}−{c['credits']}={12-a['credits']-c['credits']}학점.",[a,c,b.tracks[0]],amount(12-a['credits']-c['credits'],'학점'),facts=['credits','area'])


def main():
    p=argparse.ArgumentParser();p.add_argument('tag');p.add_argument('bank');p.add_argument('revision');p.add_argument('size',type=int)
    p.add_argument('sheet_input',type=Path);p.add_argument('--prior',action='append',default=[])
    a=p.parse_args();sources=[HERE/'first500.json',*[HERE/(n+'.json') for n in a.prior]]
    seed=int.from_bytes(hashlib.sha256((a.revision+'/'+a.tag).encode()).digest()[:8],'big')
    b=Bank(seed,a.tag,exclude=sources)
    nb=a.size//5
    extras(b,a.size-nb)
    # Each new simulated student's course mix and credit history are independent.
    specs=ledgers(b,nb,mode='holdout')
    b.finish(HERE/(a.bank+'.json'),a.size);save(a.sheet_input,specs)

if __name__=='__main__':main()
