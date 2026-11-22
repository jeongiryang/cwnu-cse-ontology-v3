"""Student decisions crossing roadmap, degree, language and historical rules."""
from .bank import amount,choice,code_or_name,named,name


def academics(b,n_road,n_matrix,n_policy):
    order=lambda r:(r["year"]-1)*2+int(r["term"][0])
    roads=b.roads
    for i in range(n_road):
        m=i%6
        if m in (0,1,4):
            a,c=b.pick(roads,lambda a,c:order(a)+1<order(c))
            if m==0:
                text=f"제가 {named(c)}랑 {named(a)} 둘 다 들을 계획인데요. 로드맵 순서를 지키려면 어느 과목을 먼저 잡아둘까요?"
                gold=f"{name(a)}가 {a['year']}학년 {a['term']}으로 먼저다.";ans=dict(choose=[[name(a)]],others=[[name(c)]]);op="두과목로드맵선후"
            elif m==1:
                diff=order(c)-order(a)
                text=f"로드맵대로 {named(a)}를 들은 뒤 {named(c)}를 들으면 몇 학기 뒤예요? 계절학기는 빼고 정규학기로 계산해요."
                gold=f"{a['year']}학년 {a['term']}에서 {c['year']}학년 {c['term']}까지 {diff}개 정규학기 뒤.";ans=amount(diff,"학기");op="로드맵간격계산"
            else:
                text=f"교환학생 가기 전에 {a['year']}학년 {a['term']}까지만 다닐 수 있어요. 로드맵 기준 {named(c)}와 {named(a)} 중 그 전에 배치된 과목은 어느 쪽이에요? 마지막 학기도 포함해요."
                gold=f"{name(a)}가 출국 전 배치.";ans=dict(choose=[[name(a)]],others=[[name(c)]]);op="교환전로드맵가능"
        elif m==2:
            a,c=b.pick(roads,lambda a,c:order(a)==order(c))
            text=f"{named(a)}와 {named(c)}를 같은 학기에 두는 계획이 로드맵하고 맞나요? 몇 학년 몇 학기인지도 궁금해요."
            gold=f"두 과목 모두 {a['year']}학년 {a['term']}.";ans=dict(concepts=[[f"{a['year']}학년"],[a['term']]]);op="로드맵동시배치"
        elif m==3:
            a,c=b.pick(roads,lambda a,c:a['major_ability']!=c['major_ability'])
            text=f"진로 포트폴리오를 '{a['major_ability']}' 열 중심으로 정리 중입니다. {named(c)}와 {named(a)} 중 어느 쪽이 그 열에 들어가요?"
            gold=f"{name(a)}가 {a['major_ability']} 열.";ans=dict(choose=[[name(a)]],others=[[name(c)]]);op="로드맵역량중심선택"
        else:
            a,c=b.pick(roads,lambda a,c:a['required_mark'] and not c['required_mark'])
            text=f"로드맵에 나온 {named(c)}와 {named(a)} 중 별표가 붙은 필수 쪽을 우선 넣으려는데 어느 과목이에요?"
            gold=f"{name(a)}에 필수 별표가 있다.";ans=dict(choose=[[name(a)]],others=[[name(c)]]);op="로드맵필수우선순위"
        b.add("학년별 진로 계획",op,text,gold,[a,c],ans)
    strength={"none":0,"low":1,"high":2}
    axes=b.by["Alignment"]
    for i in range(n_matrix):
        m=i%4
        a,c=b.pick(axes,lambda a,c:(a['subject']==c['subject'] if m in (0,2) else a['target']==c['target'] and a['subject_kind']==c['subject_kind']) and strength[a['strength']]>strength[c['strength']])
        x=a['subject'].split(' (')[0];y=c['subject'].split(' (')[0]
        if m==0:
            text=f"포트폴리오를 '{x}'에 맞추려는데 '{c['target']}'와 '{a['target']}' 중 표에서 더 강하게 연결된 쪽을 우선하면 뭘 골라요?"
            label,alternative=a['target'],c['target'];op="행고정높은연계선택"
        elif m==1:
            text=f"'{a['target']}'를 강조하는 자기소개서를 쓰려고요. '{y}'와 '{x}' 중 연계표에서 더 가까운 항목은요?"
            label,alternative=x,y;op="열고정높은연계선택"
        elif m==2:
            text=f"학과 연계표의 '{x}' 행에서 '{a['target']}'와 '{c['target']}'를 비교 중이에요. 상대적으로 연계가 약한 쪽은 어느 열인가요?"
            label,alternative=c['target'],a['target'];op="행고정약한연계선택"
        else:
            text=f"'{a['target']}' 열을 보고 있어요. '{x}'와 '{y}' 중 상대적으로 덜 연결되어 있는 행은 어느 쪽이죠?"
            label,alternative=y,x;op="열고정약한연계선택"
        words={'high':'높음','low':'적음','none':'없음'}
        b.add("역량 포트폴리오",op,text,f"{label}. {x} → {a['target']} {words[a['strength']]}, {y} → {c['target']} {words[c['strength']]}.",[a,c],
              dict(choose=[[label]],others=[[alternative]]))
    exams={r['test']:r for r in b.by['Exemption'] if r['test'] in ('TOEIC','TOEFL','FLEX')}
    thresholds={'TOEIC':700,'TOEFL':79,'FLEX':630}
    cap,=b.by['CreditRecognitionCap']
    track=b.tracks[0]
    for i in range(n_policy):
        m=i%6;j=i//6
        if m==0:
            t=b.tracks[j%len(b.tracks)];cur=13+j if j%2==0 else 2+j//2
            b.add("규정이 함께 적용되는 상황","전공교양동시부족비교",
                f"{t['degree_track']}인데 전공은 {t['major_total_credits']-cur}학점, 교양은 {t['general_total_credits']-j-2}학점을 채웠어요. 두 기준의 부족분 중 큰 쪽은 무엇이고 몇 학점이에요?",
                f"전공 부족 {cur}학점, 교양 부족 {j+2}학점. 더 큰 쪽은 {'전공' if cur>j+2 else '교양'} {max(cur,j+2)}학점.",[t],
                dict(concepts=[["전공" if cur>j+2 else "교양"]],value=max(cur,j+2),unit="학점"),context=[cur,j+2]);continue
        if m==1:
            score=701+j*3; gen=21+j
            b.add("규정이 함께 적용되는 상황","면제와교양보충동시계산",
                f"토익 {score}점이고 영어 말고 다른 교양을 {gen}학점 들었어요. 면제가 승인된다고 할 때 교양 최소량까지 실제로 몇 학점을 더 들어야 하나요?",
                f"영어 과목 면제로 학점은 생기지 않으므로 34−{gen}={34-gen}학점 더 이수.",[exams['TOEIC'],track],
                amount(34-gen,"학점"),context=[score,gen]);continue
        if m==2:
            earned=39+j
            b.add("규정이 함께 적용되는 상황","두대학동일성적상한차이",
                f"컴공 친구와 예술대 친구가 나란히 교양 {earned}학점을 취득했대요. 두 사람의 졸업 인정 교양학점 차이는 몇 학점이에요?",
                f"컴공 {min(earned,42)}, 예술대 {min(earned,50)}, 차이 {min(earned,50)-min(earned,42)}학점.",[cap],
                amount(min(earned,50)-min(earned,42),"학점"),context=[earned]);continue
        if m==3:
            A,B=b.r.sample(list(exams),2);av=thresholds[A]+3+j;bv=thresholds[B]-2-j
            b.add("규정이 함께 적용되는 상황","보유영어성적선택",
                f"대학영어 면제 증빙을 하나 내려고요. {A} {av}점과 {B} {bv}점 중 기준을 넘기는 건 어느 성적표예요?",
                f"{A}는 {thresholds[A]}점 기준을 충족, {B}는 {thresholds[B]}점 미달.",[exams[A],exams[B]],
                dict(choose=[[A]],others=[[B]]),context=[av,bv]);continue
        if m==4:
            a=b.tracks[j%2];c=b.tracks[2+j%3];earned=36+j
            b.add("규정이 함께 적용되는 상황","전공유형변경부족량차",
                f"같은 전공 {earned}학점을 보유한 상태에서 {a['degree_track']}과 {c['degree_track']}을 비교하고 있어요. PDF 기준 두 유형의 전공 부족분 차이가 몇 학점이에요?",
                f"{a['degree_track']} {78-earned}학점 부족, {c['degree_track']} {max(0,45-earned)}학점 부족. 차이 {78-earned-max(0,45-earned)}학점.",[a,c],
                amount(78-earned-max(0,45-earned),"학점"),context=[earned]);continue
        yrs=[2002+j%8,2011+j%10]
        row=next(r for r in b.by['TransitionClause'] if '교양 및 전공 이수 학점을' in r['name'])
        col=["전공필수","전공선택","교양"][j%3];before,after={"전공필수":(15,21),"전공선택":(48,48),"교양":(26,26)}[col]
        b.add("규정이 함께 적용되는 상황","두입학연도경과학점차",
            f"{yrs[0]} 교육과정 선배와 {yrs[1]} 교육과정 선배의 경과표를 비교 중이에요. {col} 기준이 두 사람 사이에 몇 학점 차이예요?",
            f"{yrs[0]}년 {before}, {yrs[1]}년 {after}. 차이 {abs(after-before)}학점.",[row],amount(abs(after-before),"학점"),context=[*yrs,col])
