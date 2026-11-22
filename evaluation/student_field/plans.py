"""Questions about choosing and changing real courses. Solutions use ledger rows only."""
from itertools import combinations
from .bank import alternatives,amount,choice,code_or_name,name,named


def planning(b, counts):
    pick=b.r.choice
    course=b.ordinary
    balanced=b.balance
    regular=[r for r in course if set(r["offering_terms"]) <= {"1","2"}]
    contacts=lambda c:c["theory_hours"]+c["practical_hours"]
    term=lambda t:"봄" if t=="1" else "가을"
    for i in range(counts[0]):
        sem=pick(["1","2"]);other="2" if sem=="1" else "1"
        mode=i%5
        if mode==0:
            a,c=b.pick(regular,lambda a,c:sem in a["offering_terms"] and sem not in c["offering_terms"])
            text=f"휴학 전에 {sem}학기만 학교에 다녀요. {alternatives(b.r.sample([a,c],2))} 중 편성표상 그때 들을 수 있는 쪽은요?"
            gold=f"{name(a)}가 {sem}학기에 편성되어 있다.";ans=choice(a,[c]);op="한학기복귀후보"
        elif mode==1:
            a,c=b.pick(regular,lambda a,c:set(a['offering_terms'])=={'1','2'} and len(c['offering_terms'])==1)
            text=f"근로 일정 때문에 수강을 한 학기 미룰 수도 있어요. {alternatives(b.r.sample([a,c],2))} 중 어느 쪽이 1·2학기 모두 편성돼서 선택지가 넓어요?"
            gold=f"{name(a)}가 두 정규학기 모두 편성.";ans=choice(a,[c]);op="수강연기유연성"
        elif mode==2:
            a,c=b.pick(regular,lambda a,c:set(a["offering_terms"])=={sem} and set(c["offering_terms"])=={"1","2"})
            text=f"{alternatives([a,c])} 두 수업을 같은 정규학기에 듣고 싶어요. 과목표에서 두 수업이 겹치는 학기는 몇 학기예요?"
            gold=f"교집합은 {sem}학기.";ans=amount(int(sem),"학기");op="동시수강편성교집합"
        elif mode==3:
            a,c=b.pick(regular,lambda a,c:a['credits']==c['credits'] and sem in a['offering_terms'] and sem not in c['offering_terms'])
            text=f"원래 {named(c)}를 생각했는데 {sem}학기에 복학해요. 같은 학점인 {named(a)}로 바꾸면 편성 학기가 맞을까요?"
            gold=f"그렇다. {name(a)}는 {sem}학기 편성이고 두 과목은 각각 {a['credits']}학점.";ans=dict(concepts=[["가능","맞습니다","맞아요","편성되어","편성된","들을 수","네,"]]);op="복학학기대안"
        else:
            a,c=b.pick(regular,lambda a,c:set(a["offering_terms"])=={"1"} and set(c["offering_terms"])=={"2"})
            text=f"{alternatives(b.r.sample([a,c],2))}을 1년 안에 과목표 순서대로 나눠 듣고 싶어요. 봄에 먼저 신청할 과목이 어느 쪽일까요?"
            gold=f"{name(a)}를 봄(1학기)에 먼저 신청.";ans=choice(a,[c]);op="정규학년순서선택"
        b.add("복학·시간표",op,text,gold,[a,c],ans,facts=["offering_terms", "credits"] if mode==3 else ["offering_terms"])
    for i in range(counts[1]):
        mode=i%5
        a,c=b.pick(course,lambda a,c:0<a["credits"]<c["credits"])
        room=a["credits"] if mode in (0,1) else c["credits"]
        fixed=pick([9,10,11,12,13,14,15,16])
        if mode==0:
            text=f"신청 계획이 이미 {fixed}학점이고 이번 목표가 {fixed+room}학점이에요. {alternatives(b.r.sample([a,c],2))} 중 딱 맞게 채울 한 과목을 골라주세요."
            gold=f"{name(a)}. {fixed}+{room}={fixed+room}학점.";ans=choice(a,[c]);op="신청목표정확히채우기"
        elif mode==1:
            text=f"이번에 {fixed}학점 담았고 스스로 정한 상한은 {fixed+room}학점이에요. {named(c)}까지 신청하면 한도를 몇 학점 넘기게 되나요? {named(a)}도 대안으로 보고 있어요."
            gold=f"{fixed+c['credits']}학점이어서 한도를 {c['credits']-room}학점 초과.";ans=amount(c['credits']-room,'학점');op="개인시간표초과량"
        elif mode==2:
            text=f"졸업에 {room}학점만 남았고 두 후보는 전부 해당 항목으로 인정된다고 가정해요. {alternatives(b.r.sample([a,c],2))} 중 한 과목만 끝내도 부족분이 0이 되는 건?"
            gold=f"{name(c)} 한 과목이면 {room}학점을 채운다.";ans=choice(c,[a]);op="한과목마감선택"
        elif mode==3:
            text=f"두 과목 모두 신청하려던 계획에서 {named(c)}만 빼고 {named(a)}는 남길 거예요. 신청 학점이 원래 계획보다 얼마나 줄어요?"
            gold=f"뺀 {name(c)}의 {c['credits']}학점만큼 줄어든다.";ans=amount(c['credits'],'학점');op="수강취소순변동"
        else:
            text=f"학점 예산을 아끼고 싶어요. {alternatives(b.r.sample([a,c],2))} 중 더 적은 학점인 과목으로 정하면 다른 쪽보다 몇 학점을 비워둘 수 있나요?"
            gold=f"{name(a)} 선택 시 {c['credits']-a['credits']}학점을 비운다.";ans=amount(c['credits']-a['credits'],'학점');op="선택기회비용"
        b.add("수강학점 예산",op,text,gold,[a,c],ans,facts=["credits"],context=[fixed] if mode<2 else [])
    for i in range(counts[2]):
        mode=i%5
        if mode==0:
            a,c=b.pick(course,lambda a,c:a['credits']<c['credits']);d=c['credits']-a['credits']
            text=f"장바구니에서 {named(a)}를 빼고 {named(c)}를 넣을게요. 원래 계획보다 학점이 얼마나 늘어요?"
            gold=f"{a['credits']}에서 {c['credits']}학점으로, {d}학점 증가.";ans=amount(d,"학점");op="교체학점증가"
        elif mode==1:
            a,c=b.pick(course,lambda a,c:a['credits']==c['credits'] and a['theory_hours']>c['theory_hours']);d=a['theory_hours']-c['theory_hours']
            text=f"{named(a)} 대신 {named(c)}를 담으면 학점은 같은데 이론 수업 부담은 얼마나 줄까요? 과목표 시수로 알려주세요."
            gold=f"이론 {a['theory_hours']}→{c['theory_hours']}로 {d}시수 감소.";ans=amount(d,"시수");op="동학점교체이론차"
        elif mode==2:
            a,c=b.pick(course,lambda a,c:contacts(a)<contacts(c));d=contacts(c)-contacts(a)
            text=f"{named(a)}에서 {named(c)}로 바꿀까 해요. 이론과 실기를 더한 수업 시수가 몇 시수 늘어나는지 궁금해요."
            gold=f"합계 {contacts(a)}→{contacts(c)}, {d}시수 증가.";ans=amount(d,"시수");op="교체전체시수차"
        elif mode==3:
            a,c=b.pick(balanced,lambda a,c:a['area']!=c['area'])
            text=f"두 과목 중 하나만 인정할 계획입니다. {named(a)} 자리에 {named(c)}를 넣으면 어느 교양영역을 잃고 어느 영역을 새로 채우나요?"
            gold=f"{a['area']}를 잃고 {c['area']}를 새로 채움.";ans=dict(concepts=[[a['area']],[c['area']]]);op="교체영역전환"
        else:
            a,c=b.pick(course,lambda a,c:a['credits']==c['credits'] and a['practical_hours']<c['practical_hours']);d=c['practical_hours']-a['practical_hours']
            text=f"{named(a)}를 {named(c)}로 바꾸면 편성학점은 유지되죠? 제가 궁금한 건 실기 시간이 몇 시수 더 생기는지예요."
            gold=f"같은 {a['credits']}학점, 실기는 {d}시수 증가.";ans=amount(d,"시수");op="동학점교체실기차"
        b.add("과목 교체",op,text,gold,[a,c],ans,facts=(["area"] if mode==3 else [["credits"],["credits","theory_hours"],["theory_hours","practical_hours"],[],["credits","practical_hours"]][mode]))
    for i in range(counts[3]):
        mode=i%5
        if mode in (1,3):
            target=(i//5)%3+1
            a,c,d=b.pick(balanced,lambda a,c,d:len({a["area"],c["area"],d["area"]})==target,3)
        else:
            a,c,d=b.pick(balanced,lambda a,c,d:a['area']==c['area'] and a['area']!=d['area'],3)
        if mode==0:
            text=f"{named(a)}는 이미 통과했어요. {alternatives(b.r.sample([c,d],2))} 중 기존 영역과 겹치지 않게 영역 수를 하나 늘릴 과목은요?"
            gold=f"{name(d)} 선택. {d['area']} 영역이 새로 추가됨.";ans=choice(d,[c]);op="이력대비새영역"
        elif mode==1:
            text=f"제가 들은 균형교양이 {alternatives(b.r.sample([a,c,d],3))} 세 과목뿐이에요. 영역으로 묶어 중복을 빼면 몇 영역을 채운 건가요?"
            gold=", ".join(dict.fromkeys(r["area"] for r in (a,c,d)))+f" 총 {target}개 영역.";ans=amount(target,"영역");op="실제이수영역합집합"
        elif mode==2:
            text=f"지금 {named(a)}만 들었고 나머지 후보는 {alternatives(b.r.sample([c,d],2))}예요. 영역별로 다른 과목을 채우는 관점에서 후순위로 둬도 되는 겹치는 과목은요?"
            gold=f"{name(c)}는 이미 들은 {a['area']}와 겹친다.";ans=choice(c,[d]);op="중복후순위"
        elif mode==3:
            text=f"균형교양을 {alternatives([a,c,d])}로 채우려는데요. 컴공 일반 신입생 기준 네 영역 중 아직 몇 영역이 비나요?"
            gold=f"서로 다른 영역 {target}개라서 4−{target}={4-target}개 영역이 남는다.";ans=amount(4-target,"영역");op="실제과목기준미충족영역수"
        else:
            text=f"{named(a)}와 {named(d)}를 신청해 뒀는데 {named(d)} 대신 {named(c)}를 넣으면 한 영역만 남게 되나요? 남는 영역 이름을 알려주세요."
            gold=f"두 과목 다 {a['area']}라서 {a['area']} 한 영역만 남는다.";ans=simple_area(a['area']);op="포트폴리오교체후영역"
        b.add("실제 이수과목과 교양영역",op,text,gold,[a,c,d],ans,facts=["area"])
    for i in range(counts[4]):
        mode=i%5
        if mode==0:
            a,c=b.pick(course,lambda a,c:a['credits']==c['credits'] and contacts(a)<contacts(c))
            text=f"둘 다 같은 학점이라 알바 시간을 더 남기고 싶어요. {alternatives(b.r.sample([a,c],2))} 중 이론+실기 시수 합이 더 적은 수업은요?"
            gold=f"{name(a)}가 {contacts(a)}시수라 더 적다.";op="동학점최소시수";ans=choice(a,[c])
        elif mode==1:
            a,c=b.pick(course,lambda a,c:a['practical_hours']==0 and c['practical_hours']>0)
            text=f"이번엔 실기가 아예 없는 과목으로 고르려고요. {alternatives(b.r.sample([a,c],2))} 중 표에서 실기가 0인 과목은 뭐예요?"
            gold=f"{name(a)}의 실기가 0시수.";op="무실기선택";ans=choice(a,[c])
        elif mode==2:
            a,c=b.pick(course,lambda a,c:a['practical_hours']>a['theory_hours'] and c['practical_hours']<=c['theory_hours'])
            text=f"이론보다 실기 시간이 많은 수업을 찾고 있습니다. {alternatives(b.r.sample([a,c],2))} 중 제 조건에 해당하는 건?"
            gold=f"{name(a)}는 이론 {a['theory_hours']}시수, 실기 {a['practical_hours']}시수.";op="실기비중우세";ans=choice(a,[c])
        elif mode==3:
            a,c=b.pick(course,lambda a,c:a['practical_hours']>0 and c['theory_hours']>0 and c['practical_hours']>0)
            text=f"{named(a)}와 {named(c)} 두 과목을 같이 들을 때, 실기 수업만 합산하면 몇 시수인가요? 학점 말고요."
            val=a['practical_hours']+c['practical_hours'];gold=f"실기 {a['practical_hours']}+{c['practical_hours']}={val}시수.";op="묶음실기부담";ans=amount(val,"시수")
        else:
            a,c=b.pick(course,lambda a,c:a['theory_hours']>c['theory_hours'] and c['practical_hours']>=1)
            text=f"{alternatives([a,c])}를 같이 넣으면 이론 수업만 몇 시수 확보되나요? 실기는 따로 계산할게요."
            val=a['theory_hours']+c['theory_hours'];gold=f"이론 {a['theory_hours']}+{c['theory_hours']}={val}시수.";op="묶음이론시간";ans=amount(val,"시수")
        b.add("일·수업 시간 조정",op,text,gold,[a,c],ans,facts=["theory_hours","practical_hours"]+(["credits"] if mode==0 else []))
    for i in range(counts[5]):
        mode=i%4;sem=pick(["1","2"])
        if mode==0:
            a,c=b.pick(balanced,lambda a,c:a['area']==c['area'] and sem in a['offering_terms'] and sem not in c['offering_terms'])
            text=f"{a['area']}가 비었고 {sem}학기에만 수강할 수 있어요. {alternatives(b.r.sample([a,c],2))} 중 영역과 학기를 함께 만족하는 과목은요?"
            gold=f"{name(a)}. {a['area']}에 속하며 {sem}학기 편성.";cols=["area","offering_terms"];op="영역과학기동시제약"
        elif mode==1:
            a,c=b.pick(regular,lambda a,c:a.get('competency') and a['competency']!=c.get('competency') and a['credits']==c['credits'])
            text=f"{alternatives(b.r.sample([a,c],2))}는 학점이 같더라고요. 핵심역량 포트폴리오에서 ‘{a['competency']}’로 분류되는 쪽을 택하려면 뭘 신청하죠?"
            gold=f"{name(a)}의 핵심역량이 {a['competency']}.";cols=["competency","credits"];op="동학점역량선택"
        elif mode==2:
            a,c=b.pick(balanced,lambda a,c:a['area']==c['area'] and a['credits']<c['credits'])
            text=f"{a['area']} 한 영역만 아직 안 들었어요. {alternatives(b.r.sample([a,c],2))} 중 그 영역을 적은 학점으로 채울 수 있는 과목은요?"
            gold=f"{name(a)}가 {a['credits']}학점으로 더 적다.";cols=["area","credits"];op="같은영역최저학점"
        else:
            a,c=b.pick(regular,lambda a,c:a.get('related_department') and c.get('related_department') and a['related_department']!=c['related_department'])
            text=f"{alternatives(b.r.sample([a,c],2))} 중에서 교과목표에 관련학과가 ‘{a['related_department']}’로 적힌 수업을 골라야 해요. 어느 쪽이에요?"
            gold=f"{name(a)}의 관련학과 표기가 {a['related_department']}.";cols=["related_department"];op="문의부서역조회"
        b.add("조건에 맞는 후보 선택",op,text,gold,[a,c],choice(a,[c]),facts=cols)


def simple_area(area):
    return dict(concepts=[[area]])
