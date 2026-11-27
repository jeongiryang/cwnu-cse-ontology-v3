"""Apply the student's requested operation to named curriculum rows in utterance order."""
from itertools import combinations
import re

from .distilled import Answer, canonical, course_rows
from .retrieval import norm
from .course_constraints import course_constraints
from .vocabulary import linked_rules


def planned(facts, rows, *fields):
    return Answer(facts, rows, list(fields), route="student_planning")


def ordered(rows, question):
    q=canonical(question)
    def position(r):
        tokens=[norm(r.get(k)) for k in ("course_name","course_code") if r.get(k)]
        positions=[q.find(t) for t in tokens if t and t in q]
        return min(positions,default=len(q))
    return sorted(rows,key=position)


def names(rows):
    return ", ".join(r["course_name"] for r in rows)


def selection(rows, matches, *fields):
    return planned({"선택과목":[r["course_name"] for r in matches]}, rows, *fields)


def repeated(value, rows, key):
    return [r for r in rows if r.get(key)==value]


def domain_labels(rows, question, key):
    # Mask names so a department or ability inside a course title is not a constraint.
    focus=canonical(question)
    for r in sorted(rows,key=lambda r:-len(r['course_name'])):
        focus=focus.replace(norm(r['course_name']),"과목").replace(r['course_code'].lower(),"과목")
    return list(dict.fromkeys(r[key] for r in rows if r.get(key) and norm(r[key]) in focus))


def dates(knowledge, question, q):
    if not re.search("로드맵|학년별배치|진로포트폴리오",q):return None
    all_rows=[r for r in linked_rules(knowledge,'roadmap-calendar','ROADMAP_ENTRY') if r.get('placement_kind')=='course']
    referenced={r['course_name'] for r in course_rows(knowledge,question)}
    rows=ordered([r for r in all_rows if norm(r['course_name']) in q or r['course_name'] in referenced],question)
    # A shorter title embedded in a longer one is not a second named course.
    rows=[r for r in rows if not any(r!=s and norm(r['course_name']) in norm(s['course_name']) and
          q.count(norm(r['course_name']))==q.count(norm(s['course_name'])) for s in rows)]
    if not rows or any(r['term'] not in ('1학기','2학기') for r in rows):return None
    if len(rows)==1:
        r=rows[0]
        if re.search("몇학년|몇학기|어느칸|배치위치|전공능력열",q) and not re.search("별표|표시|이수구분|필수|차이",q):
            return planned({},rows,"year","term","major_ability")
        return None
    def slot(r):return (r['year']-1)*2+int(r['term'][0])

    fields=('year','term')
    if re.search("몇학기(?:뒤|차|후)|학기간격|학기차이",q) and len(rows)==2:
        return planned(dict(정규학기간격=abs(slot(rows[1])-slot(rows[0]))),rows,*fields)
    if re.search("별표|필수표시|필수쪽",q):
        return selection(rows,[r for r in rows if r['required_mark']],"required_mark")
    wanted=[r for r in rows if norm(r['major_ability']) in q]
    if wanted and re.search("열|역량|능력",q):
        return selection(rows,wanted,"major_ability")
    if re.search("전공능력|역량열|능력열",q) and re.search("각각|어떻게적|뭐라고|어느열|어떤열",q):
        return planned({},rows,"major_ability",*fields)
    deadline=re.search(r"(\d)학년([12])학기까지",q)
    if deadline:
        last=(int(deadline[1])-1)*2+int(deadline[2])
        return selection(rows,[r for r in rows if slot(r)<=last],*fields)
    if re.search("같은학[년기]|연달아|동시",q):
        same=len({slot(r) for r in rows})==1
        if re.search("같은학년|몇학년",q) and len({r['year'] for r in rows})==1:
            return planned({},rows,*fields)
        return planned(dict(동일학기=same),rows,*fields)
    if re.search("먼저|순서|앞서|빠른|앞선",q):
        first=min(map(slot,rows))
        return selection(rows,[r for r in rows if slot(r)==first],*fields)
    event=re.search(r"(봄|가을|[12]학기)(?:에는|에만|에)(?:교환|인턴|실습|휴학|복학|출국)",q)
    term={'봄':'1','가을':'2','1학기':'1','2학기':'2'}.get(event[1]) if event else target_term(q)
    if term and re.search("겹|해당|선택|배치",q):
        return selection(rows,[r for r in rows if r['term']==term+"학기"],*fields)
    return None


def alignment(knowledge,q):
    if not re.search("강하|가까|약한|약하게|덜연결|덜연계|상대적|강한|강하게|높은쪽",q):return None
    cells=[r for r in knowledge.rules if r['kind']=='Alignment' and norm(r['subject'].split(' (')[0]) in q and norm(r['target']) in q]
    if len(cells)<2:return None
    fixed_row=len({r['subject'] for r in cells})==1
    fixed_col=len({r['target'] for r in cells})==1
    if not (fixed_row or fixed_col):return None
    weak=bool(re.search("약한|약하게|덜|낮은",q))
    scores={'high':2,'low':1,'none':0}
    wanted=(min if weak else max)(scores[r['strength']] for r in cells)
    field='target' if fixed_row else 'subject'
    result=', '.join(r[field].split(' (')[0] for r in cells if scores[r['strength']]==wanted)

    return planned(dict(선택=result,강도기준='낮음' if weak else '높음'),cells,'subject','target','strength')


def target_term(q):
    found=re.findall(r"(?<!\d)([12])학기",q)
    if len(set(found))==1:return found[0]
    if "봄" in q and "가을" not in q:return "1"
    if "가을" in q and "봄" not in q:return "2"
    return None


def timetable(rows,q):
    terms=[set(map(str,r.get('offering_terms',[]))) for r in rows]
    if any(not t for t in terms):return None

    common=re.search("공통(?:으로)?(?:편성|학기)|겹치는학기|같은(?:정규)?학기|동시에|함께들을|같이(?:담|들을|들으|들어|마칠)|한학기(?:안)?에(?:같이|함께|모두|들을)",q)
    if common and re.search("학기|편성",q) and not target_term(q):
        both=set.intersection(*terms)
        if "정규" in q:both &= {"1","2"}

        return planned(dict(공통학기=sorted(both)),rows,"offering_terms")
    if re.search("모두편성|학기모두|학기둘다|두학기모두|미룰수|선택지가넓",q):
        return selection(rows,[r for r,t in zip(rows,terms) if {'1','2'}<=t],'offering_terms')
    if re.search("같은(?:정규)?학기|겹치는학기|공통학기",q) and re.search("몇학기|어느학기|언제|공통학기",q):
        both=set.intersection(*terms)

        return planned(dict(공통학기=sorted(both)),rows,'offering_terms')
    term=target_term(q)
    if term and re.search("복학|복귀|맞을|그때|수강할수|들을수|신청할|함께만족|편성상|편성표|편성인|편성된|골라|선택|그학기|먼저|겹치|장바구니",q):
        fits=[r for r,t in zip(rows,terms) if term in t]
        if len(rows)==2 and re.search("로바꾸면|으로바꾸면|로교체하면|으로교체하면",q):
            replacement=rows[-1]
            return planned(dict(변경전과목=rows[0]["course_name"],변경후과목=replacement["course_name"],
                                복학예정학기=term,변경후해당학기편성=replacement in fits),rows,"offering_terms","credits")
        if re.search("안잡|없는과목|편성되지않|제외|빼려",q):fits=[r for r in rows if r not in fits]
        return selection(rows,fits,'offering_terms')
    return None


def area_plan(knowledge, rows, q):
    if not all(r.get('area') for r in rows):return None
    areas=[r['area'] for r in rows];unique=list(dict.fromkeys(areas))
    baseline=areas[0];same=repeated(baseline,rows[1:],'area')
    target=[a for a in unique if norm(a) in q]
    if len(target)==1 and re.search("비었|비어|빈영역|채우|채울",q) and re.search("골|고를|어느|어떤|넣|선택",q):
        matches=[r for r in rows if r["area"]==target[0]]
        return selection(rows,matches,"area")
    if re.search("영역(?:을)?잃|영역을새로|유지되|영역이바뀌",q) and len(rows)==2:
        return planned({},rows,'area')
    if len(rows)>=3 and re.search("대신|교체|갈아|바꾸",q) and re.search("남는영역|한영역만",q):
        kept=list(dict.fromkeys([areas[0],areas[-1]]))
        return planned(dict(교체후영역=kept,영역수=len(kept)),rows,'area')
    if len(rows)>=3 and re.search("다른두|나머지.{0,6}(?:수업|과목|영역)|혼자만",q) and re.search("겹치지|다른영역|혼자만|유일",q):
        return selection(rows,[r for r in rows if areas.count(r['area'])==1],'area')
    if re.search("겹치지|새영역|영역수를하나늘|다른영역을추가",q) and re.search("이미|이수한|들었|들엇|통과한|기존|듣고|들은|먼저",q):
        return selection(rows,[r for r in rows[1:] if r['area']!=baseline],'area')
    if len(rows)>=3 and re.search("후순위|이미.*겹치|같은영역인|영역을유지",q):
        return selection(rows,same,'area')
    if re.search("같은.*영역.*(?:묶|두수업)|영역이같은",q) and len(rows)>2:
        grouped=[r for r in rows if areas.count(r['area'])>1]
        return selection(rows,grouped,'area')
    if re.search("몇영역|영역수|몇개영역|몇개의영역|몇개나남",q):
        required=next((r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and r.get('credit_role')=='required' and '균형교양' in r.get('categories',[])),None)

        if re.search("비나|비어|남|모자|부족|비나요",q) and required:
            missing=[a for a in required['areas'] if norm(a) not in {norm(s) for s in unique}]
            return planned(dict(이수영역=unique,남은영역=missing,남은영역수=len(missing)),rows+[required],'area','areas')
        return planned(dict(이수영역=unique,영역수=len(unique)),rows,'area')
    return None


def workload(rows,q):
    if any(r.get('theory_hours') is None or r.get('practical_hours') is None for r in rows):return None
    theoretical=[r['theory_hours'] for r in rows];practical=[r['practical_hours'] for r in rows]
    both=[t+p for t,p in zip(theoretical,practical)]

    fields=('theory_hours','practical_hours')
    for name, readings, column in (("실기",practical,"practical_hours"),("이론",theoretical,"theory_hours")):
        if len(rows)==2 and re.search(name+r"(?:수업)?(?:시간|시수)?(?:까지|도|이|가)?(?:같|동일)",q):
            return planned({"비교한시수":name,"동일여부":readings[0]==readings[1],
                            "과목별시수":{row["course_name"]:v for row,v in zip(rows,readings)}},rows,column,"credits")
    if re.search("실기(?:가|수업이)?(?:아예)?없|실기가0|무실기",q):
        return selection(rows,[r for r in rows if r['practical_hours']==0],*fields)
    if re.search("이론보다실기|실기보다이론",q):
        practical_first='이론보다실기' in q
        picks=[r for r,t,p in zip(rows,theoretical,practical) if (p>t if practical_first else t>p)]
        return selection(rows,picks,*fields)
    axis=re.search(r"(실기|실습|이론)(?:수업)?(?:시간|시수)?(?:이|가|은|는|이더|가더)?(적|짧|많|긴)",q)
    if axis:
        column="theory_hours" if axis[1]=="이론" else "practical_hours"
        best=(min if axis[2] in ("적","짧") else max)(r[column] for r in rows)
        return selection(rows,[r for r in rows if r[column]==best],column)
    if re.search("시수.*적은|수업시간.*짧|시간.*적은",q):
        return selection(rows,[r for r,v in zip(rows,both) if v==min(both)],*fields)
    if re.search("바[꾸꿀]|대신|교체|넣으면",q) and re.search("늘|줄|차이|더생기|감소|증가",q) and len(rows)==2:
        vals=both if re.search("이론과실기|이론실기.*더|전체시수",q) else practical if '실기' in q else theoretical
        return planned(dict(기존시수=vals[0],교체후시수=vals[1],변화량=vals[1]-vals[0]),rows,*fields)
    if re.search("합|더하|더한|몇시수확보|시수.*확보|몇시간확보",q):
        if re.search("이론.*실기.*두칸|실기.*이론.*두칸",q) and len(rows)==2:
            vals=[theoretical[0],practical[1]] if q.find('이론')<q.find('실기') else [practical[0],theoretical[1]]
        elif re.search("실기(?:수업)?만|실기시수만|실기부담",q):vals=practical
        elif re.search("이론(?:수업)?만|이론시수만",q):vals=theoretical
        else:return None
        return planned(dict(대상시수=vals,합계시수=sum(vals)),rows,*fields)
    return None


def target_gap(knowledge,rows,q):
    if not re.search("몇학점(?:이|을)?(?:더필요|남|부족|모자)|학점이남나",q):return None
    limits=linked_rules(knowledge,'degree-credit-targets','DEGREE_THRESHOLD')
    programs=[r for r in limits if r['degree_track'] in q]
    tracks=programs or limits
    if not tracks or re.search("재수강|중복|미인정|공식인정여부",q):return None
    have=re.search(r"(?:총인정학점|총취득학점|현재총학점|현재인정된학점)(?:은현재|이현재|은|이)?(\d{1,3})(?!\d)",q)
    balanced='균형교양' in q and re.search('처음|아직0학점',q)
    if have and re.search('새로인정|신규인정|모두통과|둘다통과',q):
        targets={r['graduation_total_credits'] for r in tracks}
        if len(targets)!=1:return None
        limit=targets.pop();earned=int(have[1]);refs=tracks;label='졸업 총학점';fields=('credits','graduation_total_credits')
    elif balanced and all(r['category']=='균형교양' for r in rows):
        refs=linked_rules(knowledge,'degree-credit-targets','BALANCED_THRESHOLD')
        if len(refs)!=1:return None
        limit=refs[0]['credits'];earned=0;label='균형교양';fields=('credits',)
    else:return None
    goal=re.search(r"(\d{1,3})(?:학점)?까지",q)
    if goal and int(goal[1])!=limit:return None
    total=earned+sum(r['credits'] for r in rows);gap=max(0,limit-total)

    return planned(dict(기준=label,목표학점=limit,기존학점=earned,합계학점=total,부족학점=gap),rows+refs,*fields)


def credit_plan(rows, question,q):
    val=[r['credits'] for r in rows]
    credit = r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*학점"
    amounts = [float(x) if "." in x else int(x) for x in re.findall(credit, question)]

    if '재수강' in q and re.search("순증|처음.*통과|처음.*이수",q) and len(rows)==2 and re.search("대체|이미통과|이미이수",q):
        return planned(dict(신규인정과목=rows[-1]['course_name'],순증학점=val[-1]),rows,'credits')
    if len(amounts)>=2 and re.search("목표|한도|상한|예산",q):
        current,limit=amounts[:2]
        target = re.search(r"(?:목표|한도|상한|예산)(?:\s*학점)?\s*(?:은|는|이|가|를|을|[:：])?\s*" + credit, question)
        if target and len(amounts) == 2:
            limit = float(target[1])
            current = next((amount for amount in amounts if amount != limit), limit)
        if re.search("넘기|초과|넘어",q):
            total=current+val[0]
            return planned(dict(추가과목=rows[0]["course_name"],기존학점=current,총학점=total,한도=limit,초과학점=max(0,total-limit)),rows[:1],'credits')
        if re.search("맞게|정확|한과목|부족분",q):
            matched = [r["course_name"] for r in rows if current + r["credits"] == limit]
            return planned({"선택과목": matched, "신청 계획": current, "신청 목표": limit,
                            "목표까지 추가할 학점": max(0, limit-current)}, rows, "credits")
    if amounts and re.search("부족분이0|한과목만.*채우|한과목만끝내",q):
        return selection(rows,[r for r in rows if r['credits']>=amounts[0]],'credits')
    if amounts and re.search("정확히|딱.*채",q) and re.search("두과목|세과목",q) and '조합' in q:
        count=2 if '두과목' in q else 3
        groups=[names(combo) for combo in combinations(rows,count) if sum(r['credits'] for r in combo)==amounts[0]]
        return planned(dict(가능한조합=groups,목표학점=amounts[0]),rows,'credits')
    if re.search("유일하게다른|혼자만다른",q):
        return selection(rows,[r for r in rows if val.count(r['credits'])==1],'credits')
    if re.search("빼고|취소|대신|바[꾸꿔꿀]|교체|지우고|갈아",q) and re.search("늘|줄|변동|차이|감소|증가|달라|변하",q) and len(rows)==2:
        if re.search("남길|남겨|유지할",q) and re.search("빼고|취소",q):
            return planned(dict(취소과목=rows[0]['course_name'],변화학점=-val[0]),rows,'credits')
        return planned(dict(기존학점=val[0],교체후학점=val[1],변화학점=val[1]-val[0]),rows,'credits')
    if re.search("적은학점|더적은학점|학점이(?:가장|더)적|최저학점",q):
        matches=[r for r in rows if r['credits']==min(val)]
        if len(rows)==2 and re.search('차이|절약|얼마|몇학점|얼만큼|아낄|줄',q):
            return planned(dict(선택과목=names(matches),학점차이=max(val)-min(val)),rows,'credits')
        return selection(rows,matches,'credits')
    if amounts and re.search("목표.*몇학점.*(?:더|비나|남|모자|부족)|다른과목으로몇학점",q):
        return planned(dict(합계학점=sum(val),목표학점=amounts[0],부족학점=max(0,amounts[0]-sum(val))),rows,'credits')
    return None


def plan_courses(knowledge,question):
    q=canonical(question)
    if not re.search("로드맵|포트폴리오|전공능력|두칸|모두일치|수강목록|연계|연결|수업|이수|과목|학기|학점|시수|영역|관련학과|표에서|장바구니|복학|편성|실습|몇주|주수|어느걸|어느쪽|중.{0,8}(?:고르|골라|넣|택)",q):return None
    rows=ordered(course_rows(knowledge,question),question)
    decision=course_constraints(rows,question,getattr(knowledge,"course_dimensions",None))
    if decision:return decision
    axis=alignment(knowledge,q) or dates(knowledge,question,q)
    if axis:return axis
    grade = re.search(r"(?<!\d)([1-6])학년", q)
    if grade and rows and all(r.get("practical_weeks") and r.get("offering_years") for r in rows) and re.search("방학|학기|하계|동계", q) and not re.search("몇주|학점|보험|선발|대체", q):
        year = int(grade[1])

        next_spring=bool(re.search("겨울|동계",q) and re.search(r"(?:다음|이듬해)(?:해|학년)?(?:봄|1학기)",q))
        requested_terms=set()
        if re.search("여름|하계",q):requested_terms.add("하계")
        if re.search("겨울|동계",q):requested_terms.add("동계")
        if not requested_terms and '계절' in q and '정규' not in q:requested_terms={'하계','동계'}
        if not requested_terms and target_term(q):requested_terms={target_term(q)}
        if len(rows)==2 and re.search("이어서|이어가|다음(?:해|봄|가을|학기)|이듬해",q):
            term_names={"봄":"1","가을":"2","1학기":"1","2학기":"2","여름":"하계","하계":"하계","겨울":"동계","동계":"동계"}
            periods=[term_names[t] for t in re.findall("여름|하계|겨울|동계|봄|가을|[12]학기",q)]
            periods=[t for i,t in enumerate(periods) if i==0 or t!=periods[i-1]]
            if len(periods)==2:
                years=[year,year+int(next_spring or "이듬해" in q)]
                asked=[{"과목":row["course_name"],"신청학년":y,"신청학기":term,
                        "편성대상":y in row["offering_years"] and term in row["offering_terms"]}
                       for row,y,term in zip(rows,years,periods)]
                return planned({"순서별신청":asked,"두신청모두편성":all(v["편성대상"] for v in asked)},
                               rows,"offering_years","offering_terms")
        eligible={r["course_name"]:year in r["offering_years"] and
                  (not requested_terms or bool(requested_terms.intersection(r["offering_terms"]))) for r in rows}
        facts={"현재학년":year,"요청학기":sorted(requested_terms),"현재편성대상여부":eligible,
               "대상과목":[name for name,available in eligible.items() if available]}
        if next_spring:
            facts["다음봄학년"]=year+1
            facts["다음봄대상과목"]=[r["course_name"] for r in rows if year+1 in r["offering_years"] and "1" in r["offering_terms"]]
        return planned(facts, rows, "offering_years", "offering_terms")
    if len(rows)>1 and all(r.get("practical_weeks") for r in rows) and re.search("여름|하계|겨울|동계|계절",q) and re.search("학기|표기",q) and not re.search("차이|며칠|몇주|학점",q):
        return planned({},rows,"offering_terms")
    if len(rows)==1 and re.search("이론",q) and re.search("실기|실습",q) and re.search(r"주(?:당)?\d+시간|주당.*(?:합|몇시간)|시수합|수업시간.*(?:합|몇시간)",q):
        r=rows[0];t,h=r.get("theory_hours"),r.get("practical_hours")
        if t is not None and h is not None:
            return planned(dict(주당총시수=t+h),rows,"credits","theory_hours","practical_hours","sum")
    if rows and len(rows)<=3 and all(r.get("practical_weeks") for r in rows) and re.search("주당|몇주|[0-9]주|실습기간|실기칸|실습주수",q) and not re.search("선수|대체|신청자격|선발|인정기준|보험",q):
        weeks=[r["practical_weeks"] for r in rows]
        facts={"기간단위":"전체 실습 주", "주당시수명시":False}
        if len(rows)==2 and re.search("바[꾸꿔]|교체|늘|차이|줄",q):
            facts.update(기존기간=weeks[0],교체후기간=weeks[1],변동주수=weeks[1]-weeks[0])
        elif len(rows)==2 and re.search("오래|더긴|긴쪽|짧은",q):
            selected=(min if "짧은" in q else max)(weeks)
            facts["선택과목"]=[r["course_name"] for r in rows if r["practical_weeks"]==selected]
        return planned(facts,rows,"practical_weeks","credits")
    if not 2<=len(rows)<=8 or len({r['course_code'] for r in rows})!=len(rows):return None
    # Remove literal titles before matching operations, preserving numbers in user-supplied limits.
    remaining=q
    for r in sorted(rows,key=lambda r:-len(r['course_name'])):
        remaining=remaining.replace(norm(r['course_name']),"과목").replace(r['course_code'].lower(),"과목")
    if re.search("실기|이론|시수",remaining):
        result=workload(rows,remaining)
        if result:return result
    if re.search("학기|봄|가을",remaining):
        result=timetable(rows,remaining)
        if result:return result
    if "영역" in remaining or any(r.get("area") and norm(r["area"]) in remaining for r in rows):
        result=area_plan(knowledge,rows,remaining)
        if result:return result
    for key,label in (("competency","핵심역량"),("related_department","관련학과")):
        if label not in remaining:continue
        vals=domain_labels(rows,question,key)
        if len(vals)==1 and re.search("분류되는|어느쪽|뭘신청|골라|택하|고를",remaining):
            return selection(rows,repeated(vals[0],rows,key),key)
        if all(r.get(key) for r in rows) and re.search("공통|바꾸|무엇에서무엇",remaining):
            if len({r[key] for r in rows})==1:return planned({},rows,key)
            return planned({},rows,key)
    if '학점' in remaining:
        missing=target_gap(knowledge,rows,remaining)
        return missing or credit_plan(rows,question,remaining)
    return None
