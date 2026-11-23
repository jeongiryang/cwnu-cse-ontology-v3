"""Keep each rule's applicability and arithmetic together for multi-part questions."""
import re

from .course_planning import planned
from .distilled import canonical, course_rows
from .distilled_rules import matches, score_answer, score_forecast
from .policies import cited
from .program_guidance import guidance
from .vocabulary import linked_rules


def tagged_amount(q,label):
    m=re.search(label+r"(?:은|는|이|가|을|를|으로|학점은|학점이|학점|인정학점이|인정학점은)?(?:지금|이미|현재)?(\d{1,3})(?!\d)",q)
    return int(m[1]) if m else None


def score_and_restriction(knowledge,q):
    if re.search("수강제한|제한대상|제한학과",q) and re.search("정원|자리|잔여석|학점시수|몇명",q):
        topic="restricted-enrollment";rel="RESTRICTED_OFFERING"
        selected=[r for r in linked_rules(knowledge,topic,rel) if canonical(r["course_name"]) in q or r["course_code"].lower() in q]
        if selected:
            values=knowledge.query_topics[topic]["edge_fields"][rel]
            detail=[]
            for row in selected:
                fields=values[row["id"]]
                detail.append(f"{row['course_name']}의 수강제한 대상 학과는 {fields['department']}입니다. 표의 {row['credits_hours_literal']}은 {fields['credits']}학점·{fields['contact_hours']}시수입니다.")
            if re.search("정원|자리|잔여석|몇명",q):
                detail.append("실제 정원과 남은 자리는 해당 학기 수강신청 시스템에서 확인해야 합니다.")
            return planned(" ".join(detail),selected,"restricted_department","credits_hours_literal")
    if re.search("gtelp|지텔프",q):
        topic="english-exemption-scales";rel="EXEMPTION_SCORE"
        rows=[r for r in linked_rules(knowledge,topic,rel) if r["test"]=="G-TELP"]
        values=knowledge.query_topics.get(topic,{}).get("edge_fields",{}).get(rel,{})
        readings=re.findall(r"(?:level|레벨|등급)([23])(?:성적|점수)?(?:이|가|은|는)?(\d{2,3})점|([23])(?:급|등급|레벨)(?:성적|점수)?(?:이|가|은|는)?(\d{2,3})점",q)
        results=[];evidence=[]
        for a,b,c,d in readings:
            level=int(a or c);score=int(b or d)
            row=next((r for r in rows if values[r["id"]]["level"]==level),None)
            if row is None:continue
            limit=values[row["id"]]["minimum_score"]
            outcome=f"기준 {limit}점을 충족합니다" if score>=limit else f"기준 {limit}점에 {limit-score}점 미달합니다"
            results.append(f"G-TELP {level}급 {score}점은 {outcome}.")
            evidence.append(row)
        if results:return planned(" ".join(results),evidence,"test","score_literal")
    return None


def policy_math(knowledge, question):
    q=canonical(question)
    if score_forecast(question):
        forecast=score_answer(knowledge,q,question)
        if forecast:return forecast
    specific=score_and_restriction(knowledge,q)
    if specific:return specific
    one=course_rows(knowledge,question)
    if len(one)==1 and re.search("과목표에있는지|편성표에있나|과목표에있나|개설목록에있는",q):
        course=one[0]
        return planned(f"네. {course['course_name']}({course['course_code']})은 편성표에 있는 {course['category']} 과목입니다.",one,"course_name","course_code","category")
    tracks=matches(knowledge.rules,"CurriculumTrack")
    default=next(r for r in tracks if r['degree_track']=='단일전공')
    selected=[r for r in tracks if r['degree_track'] in q]
    amounts=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question)
    current=not re.search(r"(?:20(?:0\d|1\d|2[0-5]))(?:학년도|학번|년과정)|과거|소급|경과조치",q)
    if current and len(selected)>1 and len(amounts)==1 and re.search("전공총량|전공소계|전공으로인정|전공합계",q) and re.search("더필요|남는전공|부족분",q):
        ordered=sorted(selected,key=lambda r:q.index(r["degree_track"]))
        held=int(amounts[0])
        body=" / ".join(f"{r['degree_track']} 전공 기준 {r['major_total_credits']}학점, 부족분은 {max(0,r['major_total_credits']-held)}학점" for r in ordered)
        return planned(body+"입니다.",ordered,"major_total_credits","shortfall")
    if current and len(one)==1 and one[0]["category"].endswith("교양") and len(amounts)==1 and "교양" in q and re.search("처음더들|추가이수|새로들",q) and re.search("졸업학점|상한|졸업소요학점",q):
        cap=next(r for r in knowledge.rules if r["kind"]=="CreditRecognitionCap")
        ceiling=cap["arts_credits"] if "예술대" in q else cap["credits"]
        held=int(amounts[0]);credit=one[0]["credits"]
        extra=min(ceiling,held+credit)-min(ceiling,held)
        return planned(f"추가 산입되는 학점은 {extra}학점입니다. 기존 교양 {held}학점, 해당 과목 {credit}학점, 졸업 인정 상한 {ceiling}학점을 적용했습니다.",[cap,*one],"credits","excess_graduation_recognition","marginal_credits")
    track=selected[0] if len(selected)==1 else default
    general=track['general_total_credits']
    if "균형교양" in q and re.search("모두|전부|한영역에만",q) and re.search("영역을다|네영역|4개영역|영역이충족",q):
        groups=linked_rules(knowledge,"degree-credit-targets","BALANCED_THRESHOLD")
        req=next((r for r in groups if r.get("areas")),None)
        if req:
            areas=req["areas"];held=[a for a in areas if canonical(a) in q]
            if len(held)==1:
                missing=[a for a in areas if a not in held]
                return planned(f"말씀한 수업들은 {held[0]} 한 영역만 채웁니다. 남은 {len(missing)}개 영역({', '.join(missing)})에서 각각 한 과목 이상 이수해야 합니다.",[req],"areas")
    major=tagged_amount(q,"전공");gen=tagged_amount(q,"교양")
    if major is not None and gen is not None and re.search("남는몫|남는학점|둘을빼|두기준을빼",q) and re.search("총|졸업",q):
        limit=track["graduation_total_credits"]
        gap=max(0,limit-gen-major)
        return planned(f"{track['degree_track']} 졸업 총 {limit}학점에서 교양 {gen}학점과 전공 {major}학점을 빼면 {gap}학점 남습니다.",[track],"graduation_total_credits","general_total_credits","major_total_credits")
    if major is not None and gen is not None and re.search("부족분|모자|부족",q):
        g=max(0,general-gen);m=max(0,track['major_total_credits']-major)
        bigger="부족분이 같습니다." if g==m else f"{'전공' if m>g else '교양'}이 {max(m,g)}학점으로 더 부족합니다."
        return planned(f"전공 부족 {m}학점, 교양 부족 {g}학점입니다. "+bigger,[track],"major_total_credits","general_total_credits")
    if major is not None and len(selected)==2 and re.search("부족|차이",q):
        needs=[max(0,r['major_total_credits']-major) for r in selected]
        detail=", ".join(f"{r['degree_track']} {v}학점 부족" for r,v in zip(selected,needs))
        return planned(f"부족분 차이는 {abs(needs[0]-needs[1])}학점입니다. {detail}입니다.",selected,"major_total_credits")
    if gen is not None and re.search("예술대|예대",q) and re.search("컴공|컴퓨터공학|일반대",q) and re.search("차이|비교|각각|나도|컴공도",q):
        cap=matches(knowledge.rules,"CreditRecognitionCap")[0]
        regular=min(gen,cap['credits']);arts=min(gen,cap['arts_credits'])
        return planned(f"교양 {gen}학점을 이수하면 컴공은 {regular}학점(상한 {cap['credits']}), 예술대는 {arts}학점(상한 {cap['arts_credits']}) 인정되어 차이는 {abs(regular-arts)}학점입니다. 컴공의 초과분 {gen-regular}학점은 졸업 잔여에 포함되지 않습니다.",[cap],"credits","arts_credits")
    current=not re.search(r"소급|경과|과거|편입|야간|사범|간호|재직|성인학습|계약학과|면제|20(?:0\d|1\d|2[0-5])|(?<!\d)(?:0\d|1\d|2[0-5])학번",q)
    if current and not one and "교양" in q:
        cap=matches(knowledge.rules,"CreditRecognitionCap")[0]
        arts="예술대" in q;limit=cap["arts_credits"] if arts else cap["credits"]
        if gen is not None and re.search("성적표|총취득|취득총",q) and re.search("졸업.{0,8}인정|졸업.{0,4}잡히|인정상한",q) and not re.search("기초|균형|잔여|비교",q):
            counted=min(gen,limit);excess=gen-counted
            return planned(f"성적표의 교양 취득학점은 {gen}학점이고 졸업 교양 인정학점은 {counted}학점입니다. 상한 {limit}학점을 넘는 {excess}학점은 졸업소요학점에 산입되지 않습니다.",[cap],"credits","arts_credits")
        if gen is None and "최소" in q and re.search("최대|상한",q) and not arts and not re.search("기초|균형|전공.{0,6}최소",q):
            return planned(f"컴퓨터공학과 일반 기준으로 교양은 최소 {general}학점을 이수해야 하고 졸업학점으로 인정되는 상한은 {limit}학점입니다.",[track,cap],"general_total_credits","credits")
    claimed=[]
    for r in matches(knowledge.rules,"Exemption"):
        test=r['test'];aliases={'TOEIC':r"토익|toeic",'TOEFL':r"토플|toefl(?:ibt)?",'FLEX':r"플렉스|flex"}
        if test not in aliases:continue
        score=re.search(r"(?:"+aliases[test]+r")(?:성적)?(\d{1,3})(?!\d)",q)
        if score:claimed.append((r,int(score[1]),int(re.search(r"\d+",r['score_literal'])[0])))
    if len(claimed)==1 and re.search("면제선|기준.{0,5}넘|몇점(?:모자|부족|초과)",q) and not re.search("교양.{0,5}학점|몇학점",q):
        r,val,limit=claimed[0]
        diff=val-limit
        message=f"{abs(diff)}점 미달로 기준을 충족하지 않습니다." if diff<0 else f"{diff}점 초과로 기준을 충족합니다." if diff else "면제 점수 기준에 도달했습니다."
        return planned(f"{r['test']} {val}점, 면제선 {limit}점입니다. "+message,[r],'score_literal')
    if len(claimed)>1:
        details=[f"{r['test']} {v}점은 기준 {t}점 "+("충족" if v>=t else "미달") for r,v,t in claimed]
        eligible=[r['test'] for r,v,t in claimed if v>=t]
        return planned(("면제선에 도달한 시험은 "+", ".join(eligible)+"입니다. " if eligible else "제시한 성적은 모두 면제선 미달입니다. ")+", ".join(details)+".",
                       [r for r,_,_ in claimed],"score_literal")
    if re.search("잔여",q) and "교양" in q and re.search("이중|중복|한번더|두번",q):
        remaining=tagged_amount(q,"잔여")
        if remaining is not None:
            return cited(["graduation_residual"],[track],f"잔여는 {remaining}학점 그대로이고, {max(0,track['graduation_remaining_credits']-remaining)}학점 부족합니다.")
    if gen is not None and re.search("추가|보태|보탰|더한|보충",q):
        more=re.search(r"(\d{1,3})학점(?:을|이|만큼)?(?:추가|보태|더하|보탰|보충)",q)
        if more:
            total=gen+int(more[1])
            text=f"교양 {gen} + {more[1]} = {total}학점입니다. 최소 {general}학점"+("을 충족합니다." if total>=general else f"까지 {general-total}학점 남습니다.")
            if re.search("교양잔여|확대교양",q):return cited(["general_residual"],[track],text)
            return planned(text,[track],"general_total_credits")
    english=bool("면제" in q and re.search("영어|토익|토플|텝스|지텔프|toeic|toefl|teps|gtelp|opic|flex",q))
    exams=re.search("토익|토플|텝스|지텔프|toeic|toefl|teps|gtelp|opic|flex",q)
    credited=re.search("학점(?:을|이)?(?:자동|넣|부여|인정)|학점.{0,12}자동(?:인정|부여|산입)|자동.{0,5}학점|자동적립|학점을주는",q)
    exempt=english or (exams and re.search("기준.{0,4}넘|안들어도|면제기준",q))
    current_scope=not re.search(r"20(?:0\d|1\d|2[0-5])|(?<!\d)(?:0\d|1\d|2[0-5])학번|편입|소급|과거|경과|간호|사범|성인학습|재직자",q)
    if current_scope and exempt and credited and not re.search(r"\d+점|각각|부족분|몇점|신청방법|구비서류",q):
        clause=next((r for r in knowledge.rules if r.get("kind")=="Exemption" and r.get("credit_recognition") is False and r.get("replacement_general_credits_required")),None)
        if clause:
            return planned(f"면제 기준을 충족하면 대학영어 필수 이수가 면제됩니다. 성적표에 학점이 자동으로 부여되지는 않으므로 다른 교양으로 최소 {general}학점을 채워야 합니다.",[track,clause],"credit_recognition","replacement_general_credits_required","general_total_credits")
    if "대학영어" in q and len(selected)==1 and re.search("졸업.{0,6}총학점|졸업최소|총학점목표",q) and re.search("목표|기준|최소",q) and re.search("내려가|줄어|낮아|감소",q) and current_scope:
        return planned(f"대학영어의 학점과 관계없이 {track['degree_track']} 졸업 총학점 기준은 {track['graduation_total_credits']}학점입니다.",[track,*one],"graduation_total_credits")
    explicit_years=re.findall(r"(?<!\d)(\d{2}|(?:19|20)\d{2})(?=학번|학년도|년교육과정)",q) if english else []
    if english and all(y in ("26","2026") for y in explicit_years) and "교양" in q and re.search("부족|모자|남|더들|더필요|맞아요|계산",q) and not re.search("편입|예외|사범|간호|야간|계약학과|재직|성인학습|소급|상한|과거",q):
        held=gen
        if held is None:
            match=re.search(r"교양(?:이수표|이수내역|성적표|인정내역|취득내역|총취득학점|취득학점|인정학점|이수학점)(?:에|에는|에서|상|은|이|이현재|으로)?(\d{1,3})학점",q)
            if match:held=int(match[1])
        if held is not None:
            rows=[r for r in linked_rules(knowledge,"english-exemption-scales","EXEMPTION_SCORE") if r.get("replacement_general_credits_required")]
            if rows:
                deficit=max(0,general-held)
                return planned(f"교양 {held}학점을 이미 이수했다면 최소 {general}학점까지 {deficit}학점 더 필요합니다. 대학영어 수업을 면제받아도 별도 학점이 부여되지 않아 교양 최소학점은 그대로입니다.",[track,rows[0]],"general_total_credits","credit_recognition","replacement_general_credits_required")
    if gen is not None and re.search("일반|컴공",q) and re.search("최소|모자|부족|더필요",q) and re.search("직장|재직|성인",q):
        exceptions=matches(knowledge.rules,'RequirementException')
        return planned(f"컴공 일반 신입생은 교양 최소 {general}학점이므로 {max(0,general-gen)}학점 더 필요합니다. 직장 경력만으로 재직자·성인학습자 관련 학과의 특례가 적용되지는 않습니다.",[track]+exceptions,"scope","general_total_credits")
    if gen is not None and re.search("일반|컴공",q) and re.search("최소|모자|부족",q) and not re.search("잔여|상한|면제|영역|기초|균형",q):
        return planned(f"교양 최소 {general}학점에서 인정 {gen}학점을 빼면 {max(0,general-gen)}학점 부족합니다.",[track],"general_total_credits")
    if "심층상담" in q and re.search("한번더|다음학기에도|또받|다시받",q):
        course=next(r for r in knowledge.courses if r['course_name']=='심층상담')
        have=tagged_amount(q,"총학점")
        extra="" if have is None else f"현재 {have}학점 그대로이며 {track['graduation_total_credits']}학점까지 {max(0,track['graduation_total_credits']-have)}학점 남습니다. "
        return cited(["counseling"],[track,course],extra+"심층상담은 0학점이라 다시 받아도 취득학점이 늘지 않습니다.")
    if not one and "균형교양" in q and re.search("최소|최저",q) and re.search("몇학점|학점요",q) and not re.search("예외|면제|재직|과거|편입|야간",q):
        return planned(f"균형교양의 최소 이수량은 {track['balanced_credits']}학점입니다.",[track],"balanced_credits")
    return None


def joined_policies(knowledge,question):
    q=canonical(question)
    program=guidance(knowledge,question,q)
    if program:return program
    exceptions=matches(knowledge.rules,"RequirementException")
    if "교양잔여" in q and "졸업잔여" in q and re.search("같은학점|또표시|중복|두번",q):
        return cited(["general_residual","graduation_residual"])
    if "균형교양" in q and re.search("네영역|4개영역|4영역",q) and re.search("각각하나|한과목씩|각각한과목",q) and re.search("총|합계",q) and not re.search("편입|소급|예외",q):
        taken=re.search(r"(?:총|합계)(?:가|는)?(\d{1,2})학점",q)
        group=next((r for r in knowledge.rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required" and "균형교양" in r.get("categories",[])),None)
        if taken and group:
            need=max(0,group["credits"]-int(taken[1]))
            return planned(f"네 영역의 과목 수 요건은 충족합니다. 균형교양 {group['credits']}학점 기준까지 부족한 학점은 {need}학점입니다.",[group],"areas","credits")
    if re.search("개설과목수|편성과목수",q) and "계절수업" in q and re.search("합계|포함|들어가",q):
        row=next((r for r in knowledge.rules if r["kind"]=="TableAggregate" and r["name"]=="개설 과목수"),None)
        if row:
            counts={k:v for k,v,_ in knowledge.aggregates.get(row["id"],[])}
            if "계절수업" in counts and "합계" in counts:
                return planned(f"합계 {counts['합계']}과목에는 계절수업 {counts['계절수업']}과목이 포함됩니다.",[row],"offering_terms","total_count")
    if re.search("과목명|수업이름|과목이름",q) and re.search("두줄|별도학점|중복인정|두번인정",q):
        return cited(["retake"],prefix="이름이 다르다는 이유만으로 두 번 인정되지는 않습니다. 학교의 동일·대체교과목 지정 시점과 최종 인정 이력을 확인하세요.")
    if re.search("다른대학|타대학",q) and "편입" in q and re.search("이름이같|같은과목|과목명이같",q):
        return cited(["returning","separate"],prefix="과목 이름만으로 편입 학점 인정을 확정할 수 없습니다. 개인별 공식 인정 내역을 확인해야 합니다.")
    if re.search("졸업장|졸업시점|졸업연도",q) and re.search("학번|교육과정",q) and re.search("선택|자동|적용",q):
        return cited(["cohort","readmission"],prefix="졸업하는 연도만으로 그해 신입생 교육과정으로 바뀌지 않습니다.")
    if "편입" in q and re.search("전공필수.*면제|일반신입생.*영역|균형교양.*0과목",q):
        bal=next(r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and r.get('credit_role')=='required' and '균형교양' in r.get('categories',[]))
        general=f"일반 신입생은 균형교양 {len(bal['areas'])}개 영역에서 각각 1과목 이상 이수해야 합니다. 한 과목도 이수하지 않았다면 {len(bal['areas'])}개 영역이 남습니다. " if "일반" in q else ""
        detail="편입생은 교양 영역별 의무이수가 면제됩니다."
        if "전공필수" in q:detail+=" 전공필수에 대한 일괄 면제는 아닙니다."
        return cited(["exceptions","returning"],exceptions+[bal],general+detail)
    if "복학" in q and re.search("졸업|경과",q) and re.search("수강|과목을고|편성표",q):
        return cited(["returning","enrollment"],prefix="수강 학기가 과거 경과조치의 적용 대상을 바꾸지는 않습니다. " if "경과" in q else "")
    if "재입학" in q and re.search("재수강|다시들|두배",q):return cited(["retake","readmission"])
    if re.search("재수강|다시이수",q) and re.search("두번|두배|두차례",q):
        val=re.findall(r"(?<!\d)(\d{1,2})학점",q)
        if val and len(set(val))==1:
            return cited(["retake"],prefix=f"같은 과목을 다시 통과해도 그 과목은 한 번, {val[0]}학점만 인정합니다.")
    if "부전공" in q and re.search("학년|학기",q) and ("※" in question or "필수표시" in q):
        return cited(["minor"],prefix="부전공 필수 표시는 이수 대상 과목을 가리킵니다. 표시만으로 특정 학년의 이수만 인정된다고 볼 수 없습니다.")
    if re.search("자유선택|잔여학점",q) and "균형교양" in q and re.search("빈영역|남은영역|없는영역",q):
        group=next(r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and '균형교양' in r.get('categories',[]) and r.get('credit_role')=='required')
        return cited(["balanced"],[group],prefix="자유선택 학점으로 비어 있는 균형교양 영역을 채울 수 없습니다. 각 영역에서 편성된 과목을 이수해야 합니다.")
    if "같은영역" in q and re.search("옮겨|다른영역에|다른영역으로",q):
        vals=[int(v) for v in re.findall(r"(\d{1,2})학점",q)]
        if len(vals)==2 and re.search('둘다|두과목',q):
            return cited(["balanced"],prefix=f"같은 영역의 두 과목은 {vals[0]} + {vals[1]} = {sum(vals)}학점, 1개 영역으로 인정됩니다. 다른 영역으로 옮길 수 없습니다.")
    if re.search("0학점|영학점|학점0",q) and (re.search("필수|전공필수",q) or re.search("지워|삭제|뺐",q)):
        zero=[r for r in knowledge.courses if r['category']=='전공필수' and r['credits']==0]
        named=[r for r in zero if canonical(r['course_name']) in q]
        if named and re.search("다른0학점|나머지.*과목",q):
            other=[r for r in zero if r not in named]
            return cited(["required_substitution"],zero,prefix="학점 합계와 별도로 지정 과목을 모두 이수해야 합니다. 남은 0학점 전공필수는 "+", ".join(r['course_name'] for r in other)+"입니다.")
        if named and re.search("지워|삭제|뺐",q):
            return planned(f"총 취득학점은 그대로지만 {', '.join(r['course_name'] for r in named)} 등 지정 필수 {len(named)}과목의 이수 기록이 빠집니다.",named,'credits','category')
    if "대체" in q and "다른대학" in q:
        return cited(["separate","required_substitution"],prefix="다른 대학의 같은 이름 과목은 공식 편입·대체 인정 내역을 확인해야 합니다.")
    return None
