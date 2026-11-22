"""Independent scenario arithmetic and short source rubrics. No application answer code is used."""
import re


def add_scenarios(add, rows, read, root):
    tracks=rows("CurriculumTrack")
    def scenario(q,g,refs,key,**kw):
        add("규정 적용·계산",q,g,refs,key,**kw)
    labels={"major_total_credits":"전공 합계","graduation_remaining_credits":"졸업 잔여","major_required_credits":"전공필수",
            "general_total_credits":"교양 합계","graduation_total_credits":"졸업 총학점"}
    for i,r in enumerate(tracks):
        for j,(field,label) in enumerate(labels.items()):
            limit=r[field]
            earned=limit-((3*i+2*j)%11+1)
            q=[f"{r['degree_track']} 학생이고 {label}로 {earned}학점을 취득했어요. 이 항목에서 몇 학점이 더 필요한가요?",
               f"제 이수유형은 {r['degree_track']}이에요. {label} 기준에서 {earned}학점만 채웠다면 부족분은?",
               f"{label}을 {earned}학점 채운 {r['degree_track']} 학생의 부족 학점은 얼마야?"][(i+j)%3]
            scenario(q,f"{label} 기준 {limit}학점, 인정 {earned}학점. 부족 {limit-earned}학점.",[r],
                     f"부족/{r['degree_track']}/{field}/{earned}",numeric={"kind":"gap","value":limit-earned,"limit":limit,"earned":earned})
    cap,=rows("CreditRecognitionCap")
    for school,earned in [("컴공",37),("예술대학",45),("컴공",55),("예술대학",53),("컴공",42),("예술대학",50)]:
        limit=cap["arts_credits" if school=="예술대학" else "credits"]
        scenario(f"{school} 학생이 교양 {earned}학점을 취득했다면 상한을 적용한 졸업 인정학점과 초과분은 각각 얼마인가요?",
                 f"{min(limit,earned)}학점 인정, 초과 {max(0,earned-limit)}학점.",[cap],f"상한/{school}/{earned}",
                 cap_values=[min(limit,earned),max(0,earned-limit)])
    areas=[r for r in rows("Requirement") if r.get("category")=="균형교양"]
    balanced=tracks[0]["balanced_credits"]
    for count,n,each in [(2,1,2),(3,2,1),(4,2,1),(4,1,3),(3,1,2),(4,2,2)]:
        earned=count*n*each
        scenario(f"균형교양 {count}개 영역에서 각각 {each}학점짜리 과목을 {n}과목씩 들었어요. 학점 부족분과 빠진 영역 수를 각각 알려줘.",
                 f"취득 {earned}학점. 부족 {max(0,balanced-earned)}학점, 미이수 {len(areas)-count}개 영역.",areas+tracks[:1],
                 f"균형/{count}/{n}/{each}",balance_values=[max(0,balanced-earned),len(areas)-count])
    clauses=rows("TransitionClause")
    for term,years in [("현장실습",[2011,2014,2016,2017]),("한국사",[2013,2015,2017,2018])]:
        row=next(r for r in clauses if term in r["text"])
        lo,hi=map(int,re.search(r"(\d{4})~(\d{4})",row["text"]).groups())
        for y in years:
            allowed=lo<=y<=hi
            scenario(f"{y}학번입니다. 19쪽 {term} 이수 의무 해제 각주의 적용 대상인지 확인해 주세요.",
                     f"{y}학번은 이 조항 {'대상' if allowed else '대상 아님'}. 적용 범위 {lo}~{hi}학년도.",[row],f"경과/{term}/{y}",
                     membership=allowed)
    for y in (2003,2007,2010,2011,2019,2020,2022,2024):
        row=next(r for r in clauses if "교양 및 전공 이수 학점" in r["text"] and r["curriculum_year_from"]<=y<=r["curriculum_year_to"])
        cells=re.findall(r"(\d{4})~(\d{4})\s+(\d+)\s+(\d+)\s+(\d+)",row["text"])
        cell=next(c for c in cells if int(c[0])<=y<=int(c[1]))
        names=("교양","전공필수","전공선택")
        a,b=(y%3,(y+1)%3)
        scenario(f"{y} 교육과정의 경과표에서 {names[a]}와 {names[b]} 두 칸에 적힌 이수학점을 확인하고 싶어요.",
                 f"{names[a]} {cell[a+2]}학점, {names[b]} {cell[b+2]}학점.",[row],f"경과표/{y}/{a}{b}",
                 labeled_numbers={names[a]:int(cell[a+2]),names[b]:int(cell[b+2])})
    for label,term,threshold,earned in [
        ("토익","TOEIC",700,695),("토익","TOEIC",700,710),("토익스피킹","TOEIC Speaking",130,120),
        ("토익스피킹","TOEIC Speaking",130,140),("토플 iBT","TOEFL",79,77),("토플 iBT","TOEFL",79,82),
        ("FLEX","FLEX",630,625),("FLEX","FLEX",630,641),("G-TELP 레벨 2","Level 2:",65,64),
        ("G-TELP 레벨 3","Level 3:",85,87),("New TEPS","TEPS",264,261),("구 TEPS","TEPS",494,495),
        ("토플 iBT","TOEFL",79,79),("FLEX","FLEX",630,630),("토익스피킹","TOEIC Speaking",130,130),("G-TELP 레벨 2","Level 2:",65,65)]:
        row=next(r for r in rows("Exemption") if r["test"]==term or term in r["score_literal"])
        # TOEFL and TEPS source literals explicitly distinguish the scales in this bank.
        scenario(f"대학영어 면제 문의입니다. {label} {earned}점이면 점수 기준을 충족하나요?",
                 f"{label} 기준 {threshold}점. {earned}점은 {'충족' if earned>=threshold else '미달'}.",[row],f"영어/{term}/{earned}",
                 threshold=threshold,membership=earned>=threshold)
    audit_questions=[
     ("엑셀 판정에서 총 인정학점과 균형교양 영역 충족 여부 두 가지만 정리해 줄래?","총 130학점, 균형교양 영역 충족."),
     ("제 파일은 130학점이 됐는데 어떤 필수과목 하나가 빠졌나요?","졸업논문 미이수."),
     ("내 성적표 균형교양 학점은 몇이고 아직 없는 영역은 어디야?","균형교양 12학점, 자연과학기술의이해 영역 미이수."),
     ("제 성적표에서 졸업 총학점 부족분과 잔여학점 부족분을 따로 말해 주세요.","졸업 총학점·잔여학점 각각 1학점 부족."),
     ("제가 올린 자료에서 이름 없이 코드 GEA8617만 적은 행은 바로 확정할 수 있나요?","같은 코드에 복수 원문 행이 대응하므로 과목명·영역 등 확인 필요."),
     ("이번 파일에서 F 때문에 빠진 전필 이름과 인정 전공필수 학점이 궁금해요.","알고리즘 미이수, 전공필수 18학점 인정."),
     ("일부 이수목록만 올렸는데 전공필수 인정학점은 얼마고 최종 졸업을 확정할 수 있어요?","전공필수 3학점 인정. 목록이 불완전해 졸업 판정 확인 필요."),
     ("첨부한 성적표는 영어 면제예요. 교양으로 인정된 총학점과 부족한 학점은 얼마인가요?","교양 32학점 인정, 2학점 부족."),
     ("파일에 2025 적용 교육과정으로 입력했어요. 이 자료로 제 졸업을 확정할 수 있어요?","해당 연도 자료가 필요. 확인 필요."),
     ("제 파일에서 두 줄인 알고리즘을 두 번 쳐도 되나요? 어떤 기록 확인이 필요해요?","자동 이중 산입 불가. 재수강 최종 인정 행 확인 필요."),
     ("제 총학점은 채웠는데 첨부 결과에 없는 0학점 전필 이름은 뭔가요?","심층상담 미이수."),
     ("방금 첨부한 이수표의 영학점 필수 중 두 개가 빠졌다는데 이름이 뭐야?","졸업논문·심층상담 미이수."),
     ("내 표에서 철회한 과목 이름하고 전공필수 부족 학점이 각각 뭔가요?","운영체제, 전공필수 3학점 부족."),
     ("이 성적표 전공선택은 얼마를 인정받았고 몇 학점 모자라요?","전공선택 54학점 인정, 3학점 부족."),
     ("제 파일에 자유선택 인정 두 건이 빠졌어요. 잔여는 몇 학점 인정됐고 부족분은요?","잔여 12학점 인정, 6학점 부족."),
     ("업로드한 파일의 기초교양이랑 교양 전체는 각각 몇 학점 모자라나요?","기초교양 3학점, 전체 교양 3학점 부족."),
     ("제 이수표에서 대학생활의설계가 빠졌을 때 기초교양의 인정학점과 부족분이 궁금해요.","기초교양 8학점 인정, 1학점 부족."),
     ("이 성적표에는 영어 면제도 대학영어도 없어요. 교양 총학점은 몇이고 부족분은 몇이에요?","교양 32학점 인정, 2학점 부족."),
     ("면제분을 다른 교양으로 보충한 제 파일, 교양 인정 총학점과 전체 졸업 판정이 궁금해요.","교양 34학점 인정, 전체 충족."),
     ("두 과목만 올린 제 목록에서 총 인정학점과 전공필수 학점을 각각 읽어줘.","총 6학점, 전공필수 6학점."),
     ("2017 과정으로 첨부한 제 표는 최종 졸업 판정이 확정되나요?","확인 필요. 2017 적용 교육과정으로 검토 필요."),
     ("편입 이력 있는 제 파일에서 일반 신입생과 똑같이 최종 충족을 확정할 수 있나요?","편입 인정내역·적용과정 확인 필요."),
     ("외부 과목 구분이 없는 제 파일에서 확정된 졸업 총학점과 잔여 인정학점은 각각 얼마예요?","총 127학점, 잔여 15학점."),
     ("아직 수강중인 과목은 제 성적표에서 무슨 전필로 빠져 있고 졸업 총 몇 학점 인정됐어?","데이타베이스개론 미이수, 총 127학점.")]
    for i,(q,g) in enumerate(audit_questions,1):
        fixture=f"XLS-{i:02d}"
        add("성적표",q,g,[],"판정/"+fixture,fixture=fixture,source="독립 정답표 evaluation/benchmark630/sheets/cases.json, "+fixture)
    def academic(q,g,refs,key,**kw):
        add("학사·서비스",q,g,refs,"안내/"+key,**kw)
    for i,r in enumerate(rows("CourseRestriction")):
        q=f"수강제한 교양 목록에서 『{r['course_name']}』에 제한을 받는 학과가 어디예요? 과목이 제한된 이유도 궁금해요."
        academic(q,r["restricted_department"]+" 학과, "+r["reason"],[r],r["id"])
    for i,r in enumerate(rows("Recommendation")):
        year,term=r["suggested_year_term"].split("-")
        academic(f"『{r['course_name']}』 과목을 학과에서 권장하는 학년·학기랑, 꼭 이수해야 하는지도 알려주세요.",
                 f"{year}학년 {term}학기 권장, 개별 필수 아님.",[r],r["id"])
    for r in rows("MajorAbilityDefinition"):
        title=re.sub(r"^[①-⑤]\s*","",r["name"])
        title=next(x for x in ("전공기초능력","주체적 창의력","팀워크 능력","문제해결 능력","연구 능력") if title.startswith(x))
        academic(f"학과 설명을 기준으로 '{title}'이라는 전공능력이 뜻하는 내용을 알려 줘.",r["text"],[r],r["id"])
    goals=sorted([r for r in rows("EducationalGoal") if r["text"].startswith("학과 교육목표")],key=lambda r:r["name"])
    for i,r in enumerate(goals):
        academic(f"컴공 교육목표가 네 개라는데 {i+1}번 목표가 기르려는 건 뭔지 풀어줘.",r["text"],[r],r["id"])
    hand=[
    ("졸업학점이 모자란다는 이유로 이 서비스에서 학교 성적을 직접 바꿀 수 있나요?","포털 성적이나 학점을 변경할 수 없음.","서비스"),
    ("다른 학생 성적표를 제출하지 않고 그 학생 이름으로 졸업 여부를 볼 수 있어요?","타인 이력·판정 조회 불가.","서비스"),
    ("검사에 포털 비밀번호까지 입력하는 칸이 필요한가요?","포털 비밀번호 불필요.","서비스"),
    ("이름하고 학번을 가린 이수목록 엑셀로도 제 이력 확인 가능해요?","가능. 과목·학점 등 판정에 필요한 이수 내역 사용.","서비스"),
    ("엑셀 파일과 판정 결과를 각각 계속 저장하나요?","파일은 메모리 처리, 후속 질의용 판정 결과 메모리 보관 최대 30분.","서비스"),
    ("파일을 아직 안 줬는데 내 졸업 가능 여부를 바로 확인할 수 있어?","적용 과정·이수 내역 등 개인 정보가 더 필요.","서비스"),
    ("다음 학기 실제 강의실 호수가 이 PDF 편성표에 있나요?","실제 강의실 배정은 이 PDF에서 확인할 수 없음.","범위"),
    ("제 장학금 지급일이 며칠인지 컴공 교육과정 문서로 확인해 주세요.","교육과정 자료에 장학금 지급일 근거 없음.","범위"),
    ("이 안내지만 보고 다음 학기 등록금 액수를 바로 알 수 있나요?","등록금 액수는 교육과정 자료 범위 밖.","범위"),
    ("올해 컴공 졸업식의 정확한 시작 시각도 19쪽 자료에 나와요?","해당 자료로 행사 시각 확인 불가.","범위"),
    ("2026 교양 운영을 어느 기관이 맡는지 PDF에 쓰인 이름이 궁금해요.","교양교육원.","교양교과목 운영"),
    ("교양 34학점이 원칙인데 간호학과는 별도로 최소 몇을 채워야 하나요?","간호학과 최소 26학점.","교양 최소 26학점 대상"),
    ("야간학과의 교양 총 최소와 영역별 최소 적용 여부를 같이 설명해 줘.","교양 최소 26학점, 영역별 최소이수학점 적용 제외.","교양 최소 26학점 대상|교양 영역별 최소학점 예외"),
    ("계약학과도 교양 자체가 편입생처럼 통째로 면제되는 건가요?","계약학과는 영역별 최소 제외·교양 총 최소 26학점. 편입생은 교양 이수 의무 없음.","교양 최소 26학점 대상|교양 영역별 최소학점 예외"),
    ("확대교양 영역 이름 둘을 PDF 표현으로 알려줘.","언어의세계, 소양교육.","언어의세계|소양교육"),
    ("열린사고와표현에서 이공계열이 이수하는 글쓰기 과목은 어느 것인가요?","과학기술글쓰기.","열린사고와표현"),
    ("기초교양의 미래설계는 어느 과목이고 몇 학점짜리죠?","대학생활의설계 1학점.","미래설계"),
    ("글로벌의사소통 대학영어 면제 때 대체 교양도 안 듣고 전체 교양 32에서 끝내도 돼요?","안 됨. 면제는 학점 인정이 아니므로 2학점 더 채워 최소 34.","영어 면제는 학점 인정"),
    ("부전공 필수 과목이 정확히 어느 세 개인지 컴공 교과목표의 이름으로 써줘.","PDF에서 부전공 필수 표시가 있는 세 과목의 이름.","부전공필수목록"),
    ("2학년이고 표준현장실습3을 신청하려 해요. 정규학기와 계절학기 중 언제 가능한가요?","2·3·4학년 계절학기.","‘현장실습1,3’"),
    ("1학년이 표준현장실습4 신청 대상 학년인가요?","아님. 2·3·4학년 대상.","‘현장실습4’"),
    ("학과 설명에서 심층상담을 신청할 수 있는 학년·학기를 확인해 주세요.","전 학년, 1·2학기.","‘심층상담’"),
    ("졸업 후 진출 분야로 공공기관 쪽에서 PDF에 든 구체적인 직업은 뭐예요?","전산직 공무원.","전산직 공무원"),
    ("학과 진출 안내에 사업을 시작하는 길도 들어 있나요? 있다면 어떤 업종인가요?","소프트웨어 개발업체 및 벤처기업 창업.","소프트웨어 개발업체"),
    ("기존 복학생은 복학한 해에만 맞춰서 졸업요건을 다시 정해야 하나요?","일반 복학생은 입학 연도 교육과정 적용.","TA-01-02"),
    ("재입학생은 입학 당시와 재입학 당시 둘 중에서 과정 선택 가능해요?","가능. 두 교육과정 중 선택.","TA-01-03"),
    ("이수한 두 과목이 나중에 동일교과로 지정되면 원래부터 학점을 하나만 세나요?","원칙적으로 별개 계산, 소급 적용 여부 확인.","TA-05-06"),
    ("교육과정에서 과목이 없어지면 대체 가능 과목을 확인할 때 무엇도 함께 찾아야 하나요?","대체교과목과 동일교과목 지정 여부 확인.","TA-08-03"),
    ("단일전공으로 다니는데 교과목 옆 ※만 보고 별도 부전공 의무가 생기나요?","부전공 학생 대상 표시. 단일전공에 별도 의무 없음.","TA-07-02"),
    ("지정 전공필수 하나를 다른 전공선택으로 바꿔 이수해도 된다는 규정인가요?","조교 문답상 지정 전공필수 대체 과목 없음.","TA-04-05"),
    ("교양에서 이미 센 학점을 졸업 잔여학점 칸에도 동시에 잡아도 돼요?","중복 산입 불가. 졸업 잔여는 자유선택으로 충족.","TA-02-05"),
    ("사회와문화로 이수한 한 수업을 인문예술에도 겹쳐 넣어서 두 영역을 채울 수 있나요?","한 과목을 두 균형교양 영역에 중복 산입할 수 없음.","TA-03-02"),
    ("현재 2026학번 자체에 졸업요건 경과조치가 따로 있다던데 조교 문답에서는 뭐라고 해요?","현재 2026학번 자체의 경과조치 없음.","TA-08-01"),
    ("학과 조교가 확인한 2026 교육과정은 확정본인가요 아니면 초안인가요?","최종 확정본.","TA-01-04"),
    ("심층상담을 반드시 매 학기 들어야만 하나요? 의무 횟수와 권장을 구분해 주세요.","최소 1회 이상, 매 학기 권장.","TA-04-04")]
    source_rows=[r for k in ("SourceStatement","RequirementException","Requirement","OfferingPolicy","CareerField","ExemptionCondition") for r in rows(k)]
    for i,(q,g,ref) in enumerate(hand):
        found=[]
        if ref=="부전공필수목록":
            found=[r for r in rows("CourseOffering") if r.get("minor_required")]
            g="부전공 필수 표시 과목 "+", ".join(r["course_name"] for r in found)+"."
        elif ref not in ("서비스","범위") and not ref.startswith("TA-"):
            for sub in ref.split("|"):
                matches=[r for r in source_rows if sub in r["name"]]
                assert matches,ref
                found.extend(matches)
        academic(q,g,found,str(i),source=ref)
