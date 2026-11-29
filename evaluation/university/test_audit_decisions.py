import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from curriculum.audit_context import select_audit
from curriculum.audit_evidence import audit_packet, compound_ledger_fields
from curriculum.catalogue_writer import confirmed_ledger_sections, ledger_statement_matches
from curriculum.ledger_query_values import submission_measures
from curriculum.personal_courses import bind_ledger_courses, personal_course_answer
from curriculum.transcript import audit, decision_facts
from curriculum.writer_evidence import writer_input


class AuditDecisions(unittest.TestCase):
    def test_total_credit_verdict_cannot_claim_all_required_courses_are_complete(self):
        total={"성적표의 단일 학점 요건":"총학점","판정":"충족"}
        major={"성적표의 단일 학점 요건":"전공필수","판정":"미충족"}
        self.assertTrue(ledger_statement_matches(total,"총학점은 130학점으로 기준을 충족합니다."))
        self.assertFalse(ledger_statement_matches(total,"총학점 기준을 충족했고 빠진 필수 과목은 없습니다."))
        self.assertFalse(ledger_statement_matches(total,"총학점이 미달입니다."))
        self.assertTrue(ledger_statement_matches(major,"전공필수는 18/21학점으로 부족합니다."))
        self.assertFalse(ledger_statement_matches(major,"전공필수 요건을 충족합니다."))

    def test_zero_credit_course_status_is_projected_per_record(self):
        fields={"0학점 전공필수의 개별 이수 상태":{"A과목":"이수 인정","B과목":"성적표에서 인정 제외"}}
        facts={"질문에서 지정한 항목":fields,"전체내역":False}
        sections=confirmed_ledger_sections("0학점 필수에서 통과한 과목과 미통과 과목은?",facts)
        self.assertEqual([s[1]["0학점 필수 과목"] for s in sections],["A과목","B과목"])
        self.assertFalse(ledger_statement_matches(sections[0][1],"A과목은 학점 인정에서 제외됐습니다."))
        self.assertTrue(ledger_statement_matches(sections[1][1],"B과목은 파일에서 인정 제외됐습니다."))
        self.assertFalse(ledger_statement_matches(sections[1][1],"B과목은 통과했습니다."))
        self.assertFalse(ledger_statement_matches(sections[1][1],"B과목은 제외이나 통과 여부는 확인할 수 없습니다."))
        categories={"성적표와 대조한 과목별 편성값":{"A과목":{"이수구분":"전공선택"}}}
        self.assertFalse(ledger_statement_matches(categories,"A과목은 전공선택으로 이수해야 합니다."))
        self.assertTrue(ledger_statement_matches(categories,"A과목은 전공선택으로 편성됐습니다."))
        absent={"0학점 필수의 파일상 이수 상태":"이수 기록 없음","전체내역":False}
        self.assertTrue(ledger_statement_matches(absent,"파일에서 해당 과목의 이수 기록이 없습니다."))
        self.assertFalse(ledger_statement_matches(absent,"이 과목은 이미 이수했습니다."))
        complete={**absent,"제출한 전체 이수 내역에서의 결과":"미이수"}
        self.assertTrue(ledger_statement_matches(complete,"제출한 전체 성적표에서 A과목은 미이수 상태입니다."))
        self.assertFalse(ledger_statement_matches(complete,"이수 기록이 없으나 전체 내역에는 이수된 것으로 확인됩니다."))
        self.assertFalse(ledger_statement_matches(complete,"전체 내역에 포함되었으나 이수 기록은 없습니다."))
        self.assertFalse(ledger_statement_matches(absent,"이수 기록이 없어 졸업 불가입니다."))

    def test_raw_and_capped_general_credits_reach_the_writer_with_course_details(self):
        general={"key":"general","earned":42,"details":"이수 43학점, 졸업 인정 상한 42학점","pages":[1,16]}
        q="제 표의 실제 교양합계, 졸업에 들어가는 교양, 인정 총학점을 구분해서 알려 주세요."
        for ledger in ({"rules":[general]}, {"rules":[general],"_rule_facts":{"general":{"원래이수교양학점":43}}}):
            result,_,pages=submission_measures(self.knowledge,q,ledger)
            self.assertEqual(result["성적표의 실제 교양 이수와 졸업 인정"],{
                "상한 적용 전 실제 교양 이수학점":43,"졸업에 인정되는 교양학점":42})
            self.assertEqual(set(pages),{1,16})
            requested={**result,"파일 전체 졸업 인정 총학점":{"인정학점":138},
                       "질문한 과목별 값":{"과목 A":{"편성표 이수구분":"기초교양"}}}
            messages=writer_input(q,{"제출한 파일의 판정":{"질문에서 지정한 항목":requested}},pages)
            sent=json.loads(messages[-1]["content"].split("근거·계산값\n",1)[1])
            self.assertEqual(sent["제출한 파일의 판정"]["질문에서 지정한 항목"],requested)

    def test_partial_file_total_is_independent_of_the_named_course_subtotal(self):
        ledger={"record_complete":False,"status":"확인 필요","coursework_status":"확인 필요",
                "rules":[{"key":"total","earned":14,"required":130,"missing":116}],
                "excluded":[{"course":"신호처리","outcome":"수강중"}]}
        q="신호처리를 포함하면 현재 파일에서 확인된 학점은 얼마이고 전체 이수를 확정할 수 있나요? 두 과목 소계도 알려주세요."
        values,_,_=submission_measures(self.knowledge,q,ledger)
        self.assertEqual(values["파일 전체 졸업 인정 총학점"]["earned"],14)
        self.assertEqual(values["함께 물은 제외 과목의 처리"]["신호처리"]["인정학점"],0)
        self.assertEqual(values["제출 범위와 전체 이수 판정"]["학점·과목 이수요건"],"확인 필요")
        subset,_,_=submission_measures(self.knowledge,"파일에서 신호처리로 인정된 학점만 알려주세요.",ledger)
        self.assertNotIn("파일 전체 졸업 인정 총학점",subset)

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "data/curriculum.json.gz", "rt", encoding="utf-8") as stream:
            nodes = json.load(stream)["nodes"]
        cls.knowledge = SimpleNamespace(
            courses=[n["properties"] for n in nodes if "CourseOffering" in n["labels"]],
            rules=[n["properties"] for n in nodes if n["properties"].get("answer_eligible") and "CourseOffering" not in n["labels"]],
        )
        cls.directory = root / "evaluation/transcripts"

    def test_cse_workbooks_and_final_followup(self):
        cases = json.loads((self.directory / "cases.json").read_bytes())
        for case in cases:
            with self.subTest(case=case["id"]):
                form = {k: {"true": True, "false": False}.get(v, v) for k, v in case["form"].items()}
                form["year"] = int(form["year"])
                result = audit(self.knowledge, (self.directory / case["file"]).read_bytes(), **form)
                self.assertEqual(result["coursework_status"], case["expected"])
                self.assertEqual(result["graduation_certification"]["status"], "확인 필요")
                question = "제 성적표로 최종 졸업과 졸업인증까지 확정인가요?"
                claims, _, _ = select_audit(question, result)
                packet, _ = audit_packet(self.knowledge, claims, result, question)
                self.assertEqual(packet["학점·과목 이수요건"], case["expected"])
                self.assertEqual(packet["졸업인증"], "확인 필요")

    def test_previous_ticket_without_separate_verdicts(self):
        legacy = {"status": "충족", "recognized": [], "excluded": [], "rules": [], "issues": []}
        self.assertEqual(decision_facts(legacy)["졸업인증"], "확인 필요")

    def test_grade_subtotal_only_uses_confirmed_rows_with_a_known_grade(self):
        question="제 파일에서 P로 획득한 학점만의 합, 철회한 네트워크프로그래밍의 인정분, 다른 성적까지 포함한 총합을 나눠 줄래요?"
        ledger={"rules":[{"key":"total","earned":12}],"recognized":[
            {"row":"표!2","name":"실습","credits":6},{"row":"표!3","name":"실험","credits":1},
            {"row":"표!4","name":"다른 성적","credits":5}],
            "_submitted_grades":{"표!2":"P","표!3":"PASS","표!4":"A0","표!5":"P"},
            "excluded":[{"row":"표!5","course":"네트워크프로그래밍"}]}
        values,_,_=submission_measures(self.knowledge,question,ledger)
        self.assertEqual(values["성적등급별 인정학점"]["등급 소계"],7)
        self.assertEqual(values["질문한 제외 행의 인정학점"],{"네트워크프로그래밍":0})
        self.assertEqual(values["파일 전체 졸업 인정 총학점"]["earned"],12)
        del ledger["_submitted_grades"]
        values,_,_=submission_measures(self.knowledge,question,ledger)
        self.assertIn("확인할 자료",values["성적등급별 인정학점"])

    def test_counted_file_rows_and_passed_zero_credit_rows(self):
        ledger={"recognized":[{"name":"실습","credits":2},{"name":"상담","credits":0}],
                "excluded":[{"course":"심사","outcome":"NP"}],"rules":[{"key":"total","earned":2}]}
        q="제 파일 세 줄의 확인 학점 합계와 0학점으로 이수한 과목을 알려주세요."
        values,_,_=submission_measures(self.knowledge,q,ledger)
        self.assertEqual(values["파일 전체 졸업 인정 총학점"]["earned"],2)
        self.assertEqual(values["파일에서 해당 학점으로 이수 인정된 과목"]["인정 과목"],["상담"])
        other,_,_=submission_measures(self.knowledge,q.replace("세 줄","두 줄"),ledger)
        self.assertNotIn("파일 전체 졸업 인정 총학점",other)
        ledger["issues"]=[{"row":"표!6", "reason":"최종 성적 미확정"}]
        pending,_,_=submission_measures(self.knowledge,q,ledger)
        self.assertNotIn("파일 전체 졸업 인정 총학점",pending)

    def test_missing_area_effect_preserves_ledger_scope_and_separate_credit_status(self):
        ledger={"recognized":[],"record_complete":True,"rules":[
            {"key":"balanced_areas","missing_items":["예술"],"status":"미충족"},
            {"key":"balanced","earned":12,"required":12,"status":"충족"}]}
        q="제 파일에 균형교양에서 빠진 영역이 있고 이수요건에 영향이 있나요?"
        values,_,_=submission_measures(self.knowledge,q,ledger)
        area=values["파일에서 확인되는 균형교양 영역"]
        self.assertEqual(area["영역별 이수요건 판정"],"미충족")
        self.assertEqual(area["균형교양 학점 요건"]["status"],"충족")
        self.assertEqual(area["제출한 이수내역의 범위"],"전체")

    def test_offering_credits_filter_searches_all_confirmed_rows(self):
        course=next(c for c in self.knowledge.courses if c["credits"]==6)
        rows=[{"name":course["course_name"],"code":course["course_code"],"credits":6}]
        ledger={"recognized":rows,"rules":[{"key":"major","label":"전공","earned":9},
                                           {"key":"general","label":"교양","earned":3}]}
        values,offerings,_=submission_measures(self.knowledge,
            "파일 전체의 전공 소계와 교양 소계를 나누고 6학점으로 편성된 과목명을 써 주세요.",ledger)
        self.assertEqual(values["파일 전체의 이수구분별 인정학점"],{"전공":9,"교양":3})
        self.assertEqual([row["id"] for row in offerings],[course["id"]])
        self.assertEqual(values["파일에서 해당 편성학점으로 인정된 과목"]["과목명"],[course["course_name"]])
        sections=confirmed_ledger_sections("전공 소계와 교양 소계는요?",{"질문에서 지정한 항목":values})
        self.assertEqual(sections[0][1],{"전공":"9학점","교양":"3학점"})
        self.assertIn(course["course_name"],sections[1][2])
        values["질문한 과목별 값"]={"별도 과목":{"편성표 학수번호":"ABC0012"}}
        sections=confirmed_ledger_sections("전공 소계와 교양 소계는요?",{"질문에서 지정한 항목":values})
        self.assertEqual(sections[-1][2],["별도 과목","ABC0012"])
        self.assertNotIn("별도 과목",sections[1][2])

    def test_balanced_area_overlap_uses_each_recognized_course(self):
        courses=[{"name":name,"code":str(i),"category":"균형교양","area":area,"page":4}
                 for i,(name,area) in enumerate([("분석실습","디지털"),("정보활용","디지털"),("미술","인문")])]
        ledger={"recognized":courses,"rules":[{"key":"balanced_areas","missing_items":["사회","자연"]}]}
        q="제 파일의 분석실습과 정보활용은 영역이 겹치나요? 균형교양 영역 수와 빠진 영역은요?"
        values,_,_=submission_measures(self.knowledge,q,ledger)
        summary=values["파일에서 확인되는 균형교양 영역"]
        self.assertEqual(summary["질문에 나온 이수 과목의 영역"],{"분석실습":"디지털","정보활용":"디지털"})
        sections=confirmed_ledger_sections(q,{"질문에서 지정한 항목":values})
        self.assertEqual(sections[0][2],["2개","사회","자연"])
        self.assertEqual(sections[1][2],["디지털","분석실습","정보활용"])
        evidence=sections[1][1]
        self.assertTrue(ledger_statement_matches(evidence,"두 과목은 같은 디지털 영역에서 각각 이수한 과목입니다."))
        self.assertFalse(ledger_statement_matches(evidence,"분석실습과 정보활용은 함께 이수해야 합니다."))
        self.assertFalse(ledger_statement_matches(evidence,"디지털 영역에서는 두 과목 중 하나만 수강하여 인정됩니다."))

    def test_partial_workbook_hypothesis_keeps_an_already_recognized_course(self):
        result=audit(self.knowledge,(self.directory/"XLS-07.xlsx").read_bytes(),year=2026,track="단일전공",
                     admission="일반",mode="list",complete=False,english_exempt=False,international=False)
        q="일부 과목만 표시한 파일에 알고리즘을 넣었다고 가정하면 학교 졸업이 확정인가요?"
        facts,_,_=personal_course_answer(self.knowledge,q,result)
        self.assertFalse(facts["전체졸업확정가능"])
        self.assertEqual(facts["예상인정총학점"],facts["현재인정총학점"])
        self.assertTrue(facts["과목별처리"][0]["기존이수인정"])
        self.assertFalse(facts["과목별처리"][0]["가정에서새로산입"])

    def test_earned_general_course_and_unmet_foundation_area_keep_their_sources(self):
        book=self.directory.parent/"student_field"/"sheets"/"S5-X015.xlsx"
        result=audit(self.knowledge,book.read_bytes(),year=2026,track="단일전공",admission="일반",
                     mode="transcript",complete=True,english_exempt=False,international=False)
        q="제 성적표에서 컴공 기초교양 영역과 최종 판정을 알려 주세요."
        claims,_,_=select_audit(q,result)
        packet,sources=audit_packet(self.knowledge,claims,result,q)
        table=packet["과목 이수와 기초교양 영역 충족 대조"]
        self.assertEqual(table["파일 전체 졸업 인정 총학점"],130)
        self.assertEqual(table["학점이 인정된 과목"][0]["학수번호"],"GEA8811")
        self.assertFalse(table["학점이 인정된 과목"][0]["이 학생의 해당 영역 필수 요건 충족"])
        applicable=table["해당 학생의 영역별 이수 대상 과목"]["AI융합기초"]
        self.assertNotIn("인문사회계열을위한인공지능입문",applicable)
        self.assertIn("자연공학계열을위한인공지능입문",applicable)
        sections=confirmed_ledger_sections(q,packet)
        self.assertIn("3학점",sections[0][2])
        evidence=sections[-1][1]
        self.assertEqual(evidence["판정 항목별 결과"],{"학점·과목 이수요건":"미충족","졸업인증":"확인 필요"})
        self.assertTrue(ledger_statement_matches(evidence,"학점·과목 이수요건은 미충족이고 졸업인증은 확인이 필요합니다."))
        self.assertFalse(ledger_statement_matches(evidence,"졸업인증은 미충족이고 학점·과목 이수요건은 확인 필요입니다."))
        self.assertFalse(ledger_statement_matches(evidence,"졸업인증은 확인이 필요합니다."))
        certification={"졸업인증의 공식 결과":"확인 필요"}
        self.assertTrue(ledger_statement_matches(certification,"졸업인증은 별도로 확인하셔야 합니다."))
        self.assertTrue(ledger_statement_matches(certification,"졸업인증은 확인이 필요합니다."))
        self.assertFalse(ledger_statement_matches(certification,"졸업인증은 확인이 필요하지 않습니다."))
        self.assertFalse(ledger_statement_matches(certification,"졸업인증은 충족했습니다."))
        self.assertTrue(any("이공계열" in m for m in table["충족되지 않은 영역의 원문 이수방법"]))
        self.assertTrue(any(r.get("course_code")=="GEA8811" for r in sources))

    def test_confirmed_subtotal_stays_bound_to_pending_rows_and_secondary_course_lookup(self):
        question="제 표에 번호가 뒤바뀐 두 줄이 있어요. 확실한 다른 과목들 합만 계산하고 무엇을 대조할지 알려주세요."
        ledger={"recognized":[],"issues":[{"row":"이수내역!5"}],"rules":[{"key":"total","earned":9,"required":130}]}
        values,_,_=submission_measures(self.knowledge,question,ledger)
        self.assertEqual(values["미확정 행을 제외한 인정학점 합계"],9)
        values["질문한 과목별 값"]={"축구":{"편성표 학수번호":"GEA8643"}}
        pending={"과목":"자료구조","성적표행":"이수내역!5","미확정근거":{"확인항목":["과목코드","원래 과목명"]}}
        facts={"질문에서 지정한 항목":values,"확인사항":[pending]}
        sections=confirmed_ledger_sections(question,facts)
        self.assertEqual(sections[0][2],["9학점"])
        self.assertIn("GEA8643",sections[-1][2])
        self.assertIn("자료구조",sections[1][1]["원본 대조 전이라 인정 보류인 과목"])
        self.assertEqual(confirmed_ledger_sections(question+" 졸업인증도 확인해 주세요.",facts),[])

    def test_unresolved_credits_keep_both_numbers_and_independent_catalogue_answer(self):
        facts={"확인사항":[{"과목":"학점 불일치 과목","미확정근거":{
            "확인항목":["최종 인정학점"],"성적표학점":2,"편성학점":3}}],
            "질문에서 지정한 항목":{"미확정 행을 제외한 인정학점 합계":12,
            "질문한 과목별 값":{"다른 과목":{"편성표 학수번호":"ABC1002"}}}}
        sections=confirmed_ledger_sections("다른 행 합계와 양쪽 표기 숫자, 다른 과목의 번호는요?",facts)
        self.assertEqual(sections[0][2],["12학점"])
        self.assertEqual(sections[1][1]["성적표에 적힌 학점"],"2학점")
        self.assertEqual(sections[1][1]["편람 편성학점"],"3학점")
        self.assertIn("ABC1002",sections[-1][2])

    def test_course_title_containing_foundation_is_not_a_foundation_credit_request(self):
        course={"name":"생성형AI기초","code":"GEA8834","credits":1,"category":"균형교양","page":7}
        def rule(key):
            return {"key":key,"label":key,"status":"확인 필요","earned":0,"pages":[1]}
        ledger={"recognized":[course],"excluded":[],"issues":[],"record_complete":False,
                "rules":[rule(k) for k in ("general","foundation","remaining","major")]}
        question="잔여 인정분, 전공 인정분, 교양까지 합한 파일 총합은요? 인정된 생성형AI기초의 학수번호도 알려 주세요."
        _,_,fields=select_audit(question,ledger)
        self.assertIn("general",fields)
        self.assertNotIn("foundation",fields)
        _,_,fields=select_audit("제 파일에서 기초교양 인정학점과 생성형AI기초의 학수번호를 알려 주세요.",ledger)
        self.assertIn("foundation",fields)

    def test_named_courses_in_the_uploaded_list_keep_their_own_awarded_category_and_credit(self):
        names=["컴퓨터네트워크","취업과진로"]
        offerings=[c for c in self.knowledge.courses if c["course_name"] in names]
        recognized=[{"name":c["course_name"],"code":c["course_code"],"category":c["category"],"credits":c["credits"]}
                    for c in offerings]
        ledger={"recognized":recognized,"issues":[],"excluded":[],"rules":[{"key":"total","earned":5}]}
        question="보낸 이수 과목목록에서 컴퓨터네트워크와 취업과진로는 각각 교양 쪽인가요, 전공 쪽인가요? 인정 구분과 두 과목 학점을 알려주세요."
        facts,pages,_=personal_course_answer(self.knowledge,question,ledger)
        self.assertEqual(facts["과목별인정"]["컴퓨터네트워크"]["파일의 인정 구분"],"전공선택")
        self.assertEqual(facts["과목별인정"]["취업과진로"]["파일의 인정 구분"],"확대교양")
        self.assertEqual(facts["인정학점합계"],5)
        self.assertEqual(set(pages),{c["excerpt_page"] for c in offerings})

    def test_current_sentence_antecedent_and_shared_fields(self):
        question=("모바일프로그래밍와 빅데이터를 봐 주세요. 데이타통신의 예전 행만 재수강삭제라고 돼요. "
                  "그 과목 최종 인정학점과 이번 파일 총합을 알려주세요. 빅데이터와 데이타통신의 이수구분도 각각 적어야 해요.")
        bound=bind_ledger_courses(self.knowledge,question)
        self.assertIn("데이타통신 최종 인정학점",bound)
        ambiguous="빅데이터와 데이타통신을 봤어요. 그 과목의 학점은요?"
        self.assertEqual(bind_ledger_courses(self.knowledge,ambiguous),ambiguous)
        ledger={"rules":[{"key":"total","earned":9}],"recognized":[{"name":"데이타통신","code":"","credits":3}],
                "issues":[],"excluded":[]}
        facts,_=compound_ledger_fields(self.knowledge,bound,ledger)
        self.assertEqual(facts["파일 전체 졸업 인정 총학점"]["earned"],9)
        rows=facts["질문한 과목별 값"]
        self.assertEqual(rows["빅데이터"]["편성표 이수구분"],"전공선택")
        self.assertEqual(rows["데이타통신"]["편성표 이수구분"],"전공필수")
        self.assertEqual(rows["데이타통신"]["제출 파일 인정학점"],3)

    def test_two_named_rows_are_a_subtotal_even_when_the_next_sentence_requests_the_full_total(self):
        ledger={"rules":[{"key":"total","earned":9}],"recognized":[{"name":"초급한국어","code":"","credits":1},
                {"name":"우리시대의윤리","code":"","credits":2}],"issues":[],"excluded":[]}
        for first in ("우리시대의윤리하고 초급한국어의 합계만 적었어요.","우리시대의윤리와 초급한국어를 적었어요."):
            facts,rows=compound_ledger_fields(self.knowledge,first+" 이 둘의 학점 합계랑 파일 전체 총학점을 구분해 주세요.",ledger)
            sums=facts["지정한 과목만의 인정학점 소계"]
            self.assertEqual([s["합계"] for s in sums],[3])
            self.assertEqual(facts["파일 전체 졸업 인정 총학점"]["earned"],9)
            self.assertEqual({r["course_name"] for r in rows},{"초급한국어","우리시대의윤리"})

    def test_coordinated_titles_preserve_a_decimal_or_a_separate_short_title(self):
        ledger={"rules":[{"key":"total","earned":6}],"recognized":[],"issues":[],"excluded":[]}
        for titles in (("디지털4.0시대의글로벌사이버이슈","논리설계"),("표준현장실습1","현장실습1")):
            q=f"제 표를 봐 주세요. {titles[0]}와 {titles[1]}의 이수구분도 각각 알려 주세요."
            facts,_=compound_ledger_fields(self.knowledge,q,ledger)
            self.assertEqual(set(facts["질문한 과목별 값"]),set(titles))


if __name__ == "__main__":
    unittest.main()
