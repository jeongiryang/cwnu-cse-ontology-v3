"""Apply the student's requested operation to named curriculum rows in utterance order."""
from itertools import combinations
import re

from .distilled import Answer, canonical, course_rows
from .retrieval import norm
from .course_constraints import course_constraints
from .vocabulary import linked_rules


def planned(body, rows, *fields):
    return Answer(body, rows, list(fields), route="student_planning")


def ordered(rows, question):
    q=canonical(question)
    def position(r):
        tokens=[norm(r.get(k)) for k in ("course_name","course_code") if r.get(k)]
        positions=[q.find(t) for t in tokens if t and t in q]
        return min(positions,default=len(q))
    return sorted(rows,key=position)


def names(rows):
    return ", ".join(r["course_name"] for r in rows)


def selection(rows, matches, reason, *fields):
    if not matches:
        return planned("제시한 과목 중 해당 조건을 충족하는 과목은 없습니다. "+reason, rows, *fields)
    return planned(f"{names(matches)}. {reason}", rows, *fields)


def repeated(value, rows, key):
    return [r for r in rows if r.get(key)==value]


def change(before, after, unit):
    direction="늘어납니다" if after>before else "줄어듭니다"
    particle="로" if unit=="주" else "으로"
    if before==after:return f"{before}{unit}{particle} 그대로입니다."
    return f"{before}{unit}에서 {after}{unit}{particle} {abs(after-before)}{unit} {direction}."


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
            return planned(f"{r['course_name']} — {r['year']}학년 {r['term']}, {r['major_ability']} 열입니다.",rows,"year","term","major_ability")
        return None
    def slot(r):return (r['year']-1)*2+int(r['term'][0])
    placements=" / ".join(f"{r['course_name']} {r['year']}학년 {r['term']}" for r in rows)+"."
    fields=('year','term')
    if re.search("몇학기(?:뒤|차|후)|학기간격|학기차이",q) and len(rows)==2:
        return planned(f"두 배치의 간격은 {abs(slot(rows[1])-slot(rows[0]))}개 정규학기입니다. "+placements,rows,*fields)
    if re.search("별표|필수표시|필수쪽",q):
        return selection(rows,[r for r in rows if r['required_mark']],"로드맵의 필수 표시에 따른 결과입니다.","required_mark")
    wanted=[r for r in rows if norm(r['major_ability']) in q]
    if wanted and re.search("열|역량|능력",q):
        return selection(rows,wanted,"해당 전공능력 열은 "+", ".join(dict.fromkeys(r['major_ability'] for r in wanted))+"입니다.","major_ability")
    if re.search("전공능력|역량열|능력열",q) and re.search("각각|어떻게적|뭐라고|어느열|어떤열",q):
        return planned(" / ".join(f"{r['course_name']} — {r['major_ability']}" for r in rows)+". "+placements,rows,"major_ability",*fields)
    deadline=re.search(r"(\d)학년([12])학기까지",q)
    if deadline:
        last=(int(deadline[1])-1)*2+int(deadline[2])
        return selection(rows,[r for r in rows if slot(r)<=last],placements,*fields)
    if re.search("같은학[년기]|연달아|동시",q):
        same=len({slot(r) for r in rows})==1
        if re.search("같은학년|몇학년",q) and len({r['year'] for r in rows})==1:
            return planned(f"모두 {rows[0]['year']}학년에 배치됩니다. "+placements,rows,*fields)
        return planned(("같은 학기입니다. " if same else "서로 다른 학기입니다. ")+placements,rows,*fields)
    if re.search("먼저|순서|앞서|빠른|앞선",q):
        first=min(map(slot,rows))
        return selection(rows,[r for r in rows if slot(r)==first],placements,*fields)
    event=re.search(r"(봄|가을|[12]학기)(?:에는|에만|에)(?:교환|인턴|실습|휴학|복학|출국)",q)
    term={'봄':'1','가을':'2','1학기':'1','2학기':'2'}.get(event[1]) if event else target_term(q)
    if term and re.search("겹|해당|선택|배치",q):
        return selection(rows,[r for r in rows if r['term']==term+"학기"],placements,*fields)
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
    labels={'high':'높음','low':'적음','none':'없음'}
    detail=', '.join(r[field].split(' (')[0]+' '+labels[r['strength']] for r in cells)
    return planned(f"{result}입니다. 표의 연계 강도는 {detail}입니다.",cells,'subject','target','strength')


def target_term(q):
    found=re.findall(r"(?<!\d)([12])학기",q)
    if len(set(found))==1:return found[0]
    if "봄" in q and "가을" not in q:return "1"
    if "가을" in q and "봄" not in q:return "2"
    return None


def timetable(rows,q):
    terms=[set(map(str,r.get('offering_terms',[]))) for r in rows]
    if any(not t for t in terms):return None
    desc=" / ".join(r['course_name']+' '+ '·'.join(x+'학기' if x in ('1','2') else x for x in sorted(t)) for r,t in zip(rows,terms))+"."
    common=re.search("공통(?:으로)?(?:편성|학기)|겹치는학기|같은(?:정규)?학기|동시에|함께들을|같이(?:담|들을|들으|들어|마칠)|한학기(?:안)?에(?:같이|함께|모두|들을)",q)
    if common and re.search("학기|편성",q) and not target_term(q):
        both=set.intersection(*terms)
        if "정규" in q:both &= {"1","2"}
        msg="공통 편성은 "+", ".join(x+"학기" if x in ("1","2") else x for x in sorted(both))+"입니다." if both else "공통 편성 학기가 없습니다."
        return planned(msg+" "+desc,rows,"offering_terms")
    if re.search("모두편성|학기모두|학기둘다|두학기모두|미룰수|선택지가넓",q):
        return selection(rows,[r for r,t in zip(rows,terms) if {'1','2'}<=t],desc,'offering_terms')
    if re.search("같은(?:정규)?학기|겹치는학기|공통학기",q) and re.search("몇학기|어느학기|언제|공통학기",q):
        both=set.intersection(*terms)
        text="공통 편성은 "+", ".join(x+"학기" if x in ('1','2') else x for x in sorted(both))+"입니다." if both else "공통 편성 학기가 없습니다."
        return planned(text+" "+desc,rows,'offering_terms')
    term=target_term(q)
    if term and re.search("복학|복귀|맞을|그때|수강할수|들을수|신청할|함께만족|편성상|편성표|편성인|편성된|골라|선택|그학기|먼저|겹치|장바구니",q):
        fits=[r for r,t in zip(rows,terms) if term in t]
        if re.search("안잡|없는과목|편성되지않|제외|빼려",q):fits=[r for r in rows if r not in fits]
        return selection(rows,fits,desc,'offering_terms')
    return None


def area_plan(knowledge, rows, q):
    if not all(r.get('area') for r in rows):return None
    areas=[r['area'] for r in rows];unique=list(dict.fromkeys(areas))
    baseline=areas[0];same=repeated(baseline,rows[1:],'area')
    target=[a for a in unique if norm(a) in q]
    if len(target)==1 and re.search("비었|비어|빈영역|채우|채울",q) and re.search("골|고를|어느|어떤|넣|선택",q):
        matches=[r for r in rows if r["area"]==target[0]]
        return selection(rows,matches,f"원문에서 {target[0]} 영역으로 분류됩니다.","area")
    if re.search("영역(?:을)?잃|영역을새로|유지되|영역이바뀌",q) and len(rows)==2:
        return planned(f"{areas[0]} → {areas[1]}입니다. "+("같은 영역이 유지됩니다." if len(unique)==1 else f"교체하면 {areas[1]} 영역을 채웁니다."),rows,'area')
    if len(rows)>=3 and re.search("대신|교체|갈아|바꾸",q) and re.search("남는영역|한영역만",q):
        kept=list(dict.fromkeys([areas[0],areas[-1]]))
        return planned(f"교체 후 {', '.join(kept)}로 {len(kept)}개 영역입니다.",rows,'area')
    if len(rows)>=3 and re.search("다른두|나머지.{0,6}(?:수업|과목|영역)|혼자만",q) and re.search("겹치지|다른영역|혼자만|유일",q):
        detail=" / ".join(f"{r['course_name']} — {r['area']}" for r in rows)+"."
        return selection(rows,[r for r in rows if areas.count(r['area'])==1],detail,'area')
    if re.search("겹치지|새영역|영역수를하나늘|다른영역을추가",q) and re.search("이미|이수한|들었|들엇|통과한|기존|듣고|들은|먼저",q):
        return selection(rows,[r for r in rows[1:] if r['area']!=baseline],f"이미 이수한 영역은 {baseline}입니다.",'area')
    if len(rows)>=3 and re.search("후순위|이미.*겹치|같은영역인|영역을유지",q):
        return selection(rows,same,f"기존 과목과 같은 {baseline} 영역입니다.",'area')
    if re.search("같은.*영역.*(?:묶|두수업)|영역이같은",q) and len(rows)>2:
        grouped=[r for r in rows if areas.count(r['area'])>1]
        return selection(rows,grouped,"표의 영역이 같습니다.",'area')
    if re.search("몇영역|영역수|몇개영역|몇개의영역|몇개나남",q):
        required=next((r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and r.get('credit_role')=='required' and '균형교양' in r.get('categories',[])),None)
        desc=f"이수한 영역은 {', '.join(unique)}로 {len(unique)}개입니다."
        if re.search("비나|비어|남|모자|부족|비나요",q) and required:
            missing=[a for a in required['areas'] if norm(a) not in {norm(s) for s in unique}]
            return planned(f"남은 영역은 {len(missing)}개입니다. "+desc,rows+[required],'area','areas')
        return planned(desc,rows,'area')
    return None


def workload(rows,q):
    if any(r.get('theory_hours') is None or r.get('practical_hours') is None for r in rows):return None
    theoretical=[r['theory_hours'] for r in rows];practical=[r['practical_hours'] for r in rows]
    both=[t+p for t,p in zip(theoretical,practical)]
    desc=' / '.join(f"{r['course_name']} 이론 {t}·실기 {p}시수" for r,t,p in zip(rows,theoretical,practical))+"."
    fields=('theory_hours','practical_hours')
    if re.search("실기(?:가|수업이)?(?:아예)?없|실기가0|무실기",q):
        return selection(rows,[r for r in rows if r['practical_hours']==0],desc,*fields)
    if re.search("이론보다실기|실기보다이론",q):
        practical_first='이론보다실기' in q
        picks=[r for r,t,p in zip(rows,theoretical,practical) if (p>t if practical_first else t>p)]
        return selection(rows,picks,desc,*fields)
    axis=re.search(r"(실기|실습|이론)(?:수업)?(?:시간|시수)?(?:이|가|은|는|이더|가더)?(적|짧|많|긴)",q)
    if axis:
        column="theory_hours" if axis[1]=="이론" else "practical_hours"
        best=(min if axis[2] in ("적","짧") else max)(r[column] for r in rows)
        return selection(rows,[r for r in rows if r[column]==best],desc,column)
    if re.search("시수.*적은|수업시간.*짧|시간.*적은",q):
        return selection(rows,[r for r,v in zip(rows,both) if v==min(both)],desc,*fields)
    if re.search("바[꾸꿀]|대신|교체|넣으면",q) and re.search("늘|줄|차이|더생기|감소|증가",q) and len(rows)==2:
        vals=both if re.search("이론과실기|이론실기.*더|전체시수",q) else practical if '실기' in q else theoretical
        return planned(change(vals[0],vals[1],"시수")+" "+desc,rows,*fields)
    if re.search("합|더하|더한|몇시수확보|시수.*확보|몇시간확보",q):
        if re.search("이론.*실기.*두칸|실기.*이론.*두칸",q) and len(rows)==2:
            vals=[theoretical[0],practical[1]] if q.find('이론')<q.find('실기') else [practical[0],theoretical[1]]
        elif re.search("실기(?:수업)?만|실기시수만|실기부담",q):vals=practical
        elif re.search("이론(?:수업)?만|이론시수만",q):vals=theoretical
        else:return None
        return planned(f"합계 {sum(vals)}시수입니다. "+" + ".join(map(str,vals))+f" = {sum(vals)}시수입니다.",rows,*fields)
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
    expression=' + '.join(str(x) for x in [earned,*[r['credits'] for r in rows]])
    return planned(f"{label} 기준 {limit}학점까지 {gap}학점 남습니다. 제시한 과목을 포함하면 {expression} = {total}학점입니다.",rows+refs,*fields)


def credit_plan(rows, question,q):
    val=[r['credits'] for r in rows]
    amounts=[int(x) for x in re.findall(r"(?<!\d)(\d{1,3})\s*학점",question)]
    desc=' / '.join(f"{r['course_name']} {v}학점" for r,v in zip(rows,val))+"."
    if '재수강' in q and re.search("순증|처음.*통과|처음.*이수",q) and len(rows)==2 and re.search("대체|이미통과|이미이수",q):
        return planned(f"이미 인정된 과목의 학점은 중복되지 않으므로 새로 이수하는 {rows[-1]['course_name']}의 {val[-1]}학점만 늘어납니다.",rows,'credits')
    if len(amounts)>=2 and re.search("목표|한도|상한|예산",q):
        current,limit=amounts[:2]
        if re.search("넘기|초과|넘어",q):
            total=current+val[0]
            return planned(f"{current} + {val[0]} = {total}학점으로, 한도 {limit}학점보다 {max(0,total-limit)}학점 초과합니다.",rows,'credits')
        if re.search("맞게|정확|한과목|부족분",q):
            return selection(rows,[r for r in rows if current+r['credits']==limit],f"목표까지 {limit-current}학점 남았습니다. "+desc,'credits')
    if amounts and re.search("부족분이0|한과목만.*채우|한과목만끝내",q):
        return selection(rows,[r for r in rows if r['credits']>=amounts[0]],f"남은 {amounts[0]}학점을 한 과목으로 충당하는 선택입니다. "+desc,'credits')
    if amounts and re.search("정확히|딱.*채",q) and re.search("두과목|세과목",q) and '조합' in q:
        count=2 if '두과목' in q else 3
        groups=[names(combo) for combo in combinations(rows,count) if sum(r['credits'] for r in combo)==amounts[0]]
        return planned((f"가능한 조합은 {' / '.join(groups)}입니다." if groups else "이 후보에는 목표 학점에 맞는 조합이 없습니다.")+" "+desc,rows,'credits')
    if re.search("유일하게다른|혼자만다른",q):
        return selection(rows,[r for r in rows if val.count(r['credits'])==1],desc,'credits')
    if re.search("빼고|취소|대신|바[꾸꿔꿀]|교체|지우고|갈아",q) and re.search("늘|줄|변동|차이|감소|증가|달라|변하",q) and len(rows)==2:
        if re.search("남길|남겨|유지할",q) and re.search("빼고|취소",q):
            return planned(f"{rows[0]['course_name']}을 빼면 {val[0]}학점 줄어듭니다. "+desc,rows,'credits')
        return planned(change(val[0],val[1],"학점")+" "+desc,rows,'credits')
    if re.search("적은학점|더적은학점|학점이(?:가장|더)적|최저학점",q):
        return selection(rows,[r for r in rows if r['credits']==min(val)],f"가장 큰 후보와의 차이는 {max(val)-min(val)}학점입니다. "+desc,'credits')
    if amounts and re.search("목표.*몇학점.*(?:더|비나|남|모자|부족)|다른과목으로몇학점",q):
        return planned(f"두 과목 합계 {sum(val)}학점이므로 목표 {amounts[0]}학점까지 {max(0,amounts[0]-sum(val))}학점 남습니다.",rows,'credits')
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
        parts = []
        for course in rows:
            terms = "·".join(t + "학기" if t in ("1", "2") else t for t in course["offering_terms"])
            years = "·".join(str(v) for v in course["offering_years"])
            parts.append(f"{course['course_name']} — {years}학년 {terms} 편성.")
        eligible = [course for course in rows if year in course["offering_years"]]
        if len(eligible) == len(rows):
            parts.insert(0, f"{year}학년은 질문한 실습 과목의 신청 대상에 포함됩니다.")
        elif not eligible:
            parts.insert(0, f"{year}학년에는 질문한 실습 과목을 신청할 수 없습니다.")
        if re.search("겨울|동계", q) and re.search(r"(?:다음|이듬해)(?:해|학년)?(?:봄|1학기)", q):
            spring = [r for r in rows if year + 1 in r["offering_years"] and "1" in r["offering_terms"]]
            if spring:
                parts.append(f"다음 봄에 {year+1}학년이 되면 1학기 편성 과목인 {names(spring)} 신청 대상에 포함됩니다.")
        return planned(" ".join(parts), rows, "offering_years", "offering_terms")
    if len(rows)>1 and all(r.get("practical_weeks") for r in rows) and re.search("여름|하계|겨울|동계|계절",q) and re.search("학기|표기",q) and not re.search("차이|며칠|몇주|학점",q):
        return planned(" / ".join(r["course_name"]+" — "+"·".join(t+"학기" if t in ("1","2") else t for t in r["offering_terms"]) for r in rows)+".",rows,"offering_terms")
    if len(rows)==1 and re.search("이론",q) and re.search("실기|실습",q) and re.search(r"주(?:당)?\d+시간|주당.*(?:합|몇시간)|시수합|수업시간.*(?:합|몇시간)",q):
        r=rows[0];t,h=r.get("theory_hours"),r.get("practical_hours")
        if t is not None and h is not None:
            return planned(f"{r['course_name']} — {r['credits']}학점이고, 이론 {t}시수와 실기 {h}시수를 더한 주당 수업은 {t+h}시수입니다.",rows,"credits","theory_hours","practical_hours","sum")
    if rows and len(rows)<=3 and all(r.get("practical_weeks") for r in rows) and re.search("주당|몇주|[0-9]주|실습기간|실기칸|실습주수",q) and not re.search("선수|대체|신청자격|선발|인정기준|보험",q):
        detail=" / ".join(f"{r['course_name']} — {r['credits']}학점, 실습 기간 {r['practical_weeks']}주" for r in rows)+"입니다."
        if re.search(r"주당|주[0-9]+시간|매주",q):
            detail+=" 주 수는 전체 실습 기간입니다. 이 표기로 주당 수업시간을 정할 수 없습니다."
        if len(rows)==2:
            if re.search("바[꾸꿔]|교체|늘|차이|줄",q):
                detail=change(rows[0]["practical_weeks"],rows[1]["practical_weeks"],"주")+" "+detail
            elif re.search("오래|더긴|긴쪽|짧은",q):
                key=min if "짧은" in q else max
                n=key(r["practical_weeks"] for r in rows)
                detail=names([r for r in rows if r["practical_weeks"]==n])+f"의 실습 기간이 {n}주입니다. "+detail
        return planned(detail,rows,"practical_weeks","credits")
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
            return selection(rows,repeated(vals[0],rows,key),f"원문 {label} 표기는 {vals[0]}입니다.",key)
        if all(r.get(key) for r in rows) and re.search("공통|바꾸|무엇에서무엇",remaining):
            if len({r[key] for r in rows})==1:return planned(f"공통 {label} 표기는 {rows[0][key]}입니다.",rows,key)
            return planned(" / ".join(f"{r['course_name']} — {label} {r[key]}" for r in rows)+".",rows,key)
    if '학점' in remaining:
        missing=target_gap(knowledge,rows,remaining)
        return missing or credit_plan(rows,question,remaining)
    return None
