"""Check a displayed answer against a frozen source calculation; defer ambiguous prose."""
import re
from evaluation.student_field.assess import compact, judged, visible


def check(q, r):
    rule = q.get("oracle")
    if not isinstance(rule,dict) or "kind" not in rule:
        return None
    text = visible(r["text"])
    flat = compact(text)
    kind = rule["kind"]

    def ok(reason):
        return judged("P", reason, "화면 결론과 독립 정답 대조")

    def ncredit(n):
        return rf"(?<!\d){n}\s*학점"

    def match(pattern):
        return re.search(pattern, text, re.I)

    if kind == "code":
        code, name = rule["code"].lower(), compact(rule["name"])
        if name in flat and code in flat:
            if rule["code"] == rule["proposed"] and set(re.findall(r"\b[a-z]{3}\d{4}\b", text.lower())) == {code}:
                if not re.search("불일치|다른 과목|잘못|아닙|확인할 수 없",text):
                    return ok("원문의 과목명과 입력한 코드가 일치한다는 답변이다.")
            if re.search(re.escape(name)+r"(?:의|은|는|학수번호|코드|과목|번호|입니다|이수업|정확한){0,6}"+code,flat):
                return ok("과목명을 올바른 학수번호와 짝지어 표시했다.")
    elif kind == "workload":
        if match(ncredit(rule["v"])) and match(rf"이론(?:\s*(?:수업|시간|시수))?\s*[:은는]?\s*{rule['t']}\s*(?:시수|시간)") and match(rf"(?:실기|실습)(?:\s*(?:수업|시간|시수))?\s*[:은는]?\s*{rule['h']}\s*(?:시수|시간)"):
            return ok("학점·이론·실기 세 열을 각각 정확히 제시했다.")
    elif kind == "category":
        if rule["cat"] in text and match(ncredit(rule["v"])) and len(set(re.findall(r"(?<!\d)(\d+)\s*학점",text)))==1:
            if not re.search("아니|아닙|아닌|불일치",text):
                return ok("원문 행의 이수구분과 학점이 모두 맞다.")
    elif kind == "gap":
        n = rule["amount"]
        if match(ncredit(n)+r"(?:을|이|만|을 더)?\s*(?:더|부족|남|추가|필요|모자)") or match(r"(?:부족|남은|차이|필요|추가|모자란)[^.\n]{0,13}"+ncredit(n)) or re.fullmatch(ncredit(n)+r"(?:입니다|이에요)?[.!]?", text):
            return ok("두 과목을 담은 뒤 목표까지 남은 학점을 계산했다.")
    elif kind == "choose":
        pick, other = compact(rule["pick"]), compact(rule["other"])
        head=compact(text.split(".",1)[0])
        if head==pick:
            return ok("화면 첫 문장에서 조건에 맞는 과목을 하나로 선택했다.")
        if head==other:
            return judged("F","실기 시간만 비교해야 하는데 전체 수업시수가 적은 과목을 선택했다.","비교 열 선택")
        if head in (pick+other,other+pick):
            return judged("S","두 과목의 시수를 제시했지만 실기 대신 전체 시수 동률을 적용해 한 과목을 고르지 못했다.","비교 열 선택")
        if "—" in text and "교양영역" in text and pick in flat and other in flat:
            return judged("S","두 영역을 나열한 뒤 빈 영역에 해당하는 한 과목을 선택하지 않았다.","표 조회 후 선택")
        if pick in flat and other not in flat and not re.search("없|아니|아닙|제외|어렵|불가|둘다|두과목모두|높습니다|더많",flat):
            return ok("질문의 조건을 충족하는 과목을 하나로 지정했다.")
    elif kind == "terms":
        common = re.search(r"(?:공통(?:으로)?|함께|동시)[^.\n]{0,65}",text)
        if common and flat.startswith("공통편성"):
            clause=common.group(0); want=set(rule["terms"])
            terms=set(re.findall(r"([12])\s*학기",clause))
            if re.search(r"1\s*[,·/와과및]\s*2\s*학기|양\s*학기|두\s*학기\s*모두",clause):terms={"1","2"}
            neg=re.search("없|불가|불가능|겹치지|함께.*어렵",clause)
            if (not want and neg) or (want and terms==want and not neg):
                return ok("두 편성학기의 교집합을 정확히 답했다.")
    elif kind == "change":
        v,w=rule["v"],rule["w"]
        direction=r"(?:늘|증가|많아|높아)" if w>v else r"(?:줄|감소|적어|낮아)"
        if match(ncredit(abs(w-v))+r"(?:이|만큼|으로|씩|가)?\s*"+direction):
            return ok("교체 후 학점의 증가·감소 방향과 차이를 정확히 표시했다.")
    elif kind == "english":
        if compact(rule["english"]) in flat and rule["code"].lower() in flat:
            return ok("원문의 영문명과 학수번호 두 칸이 모두 맞다.")
    elif kind == "outside":
        if ("편성됩" in text or "실기 시수는" in text) and not match("확인|자료|정보|수록"):
            return judged("F","강좌 운영 정보의 유무에 답하지 않고 편성학기 또는 실기 시수를 반환했다.","의도·원자료 범위")
        if match(r"(?:자료|PDF|교육과정|표|문서|원문).{0,110}(?:없|않|미수록|알기 어렵|확인하기 어[렵려]|확인이 어[렵려])") and not match(r"\d+\s*(?:%|원|명|월|일)"):
            return ok("실시간·강좌별 운영 정보가 교육과정 자료 밖에 있음을 안내했다.")
    elif kind == "record":
        if compact(rule["name"]) in flat:
            if rule["state"]=="인정" and match(r"인정학점은\s*\d+\s*학점") and not match(r"없|제외|확인 필요|해당 과목 인정학점은 0"):
                return ok("제출 기록에서 해당 과목의 인정학점을 직접 명시했다.")
            if rule["state"]=="미기재" and match(r"(?:기록|내역|기재|행|과목).{0,35}(?:없|찾을 수 없|확인되지 않|기재되지 않|빠져)") and not match(r"자동.{0,8}인정"):
                return ok("해당 과목이 제출한 파일에서 확인되지 않는다고 답했다.")
            if rule["state"]=="인정" and match(r"(?:인정(?:되었|됐|됩|된|되며|됩니다|되었습니다|했습니다)|이수(?:한 것으로|가 확인|했| 완료)|\d+학점.{0,8}인정)") and not match(r"확인 필요|수강중|제외|미충족|기록이 없|인정되지"):
                return ok("파일에서 과목 이수와 인정을 확인했다.")
        if ("요건 판정은" in text or "이수학점 · 인정" in text or "최종 인정 행을 확인" in text) and compact(rule["name"]) not in flat:
            return judged("F","요청한 과목의 파일 기록 대신 전체 요건이나 다른 행의 상태를 답했다.","성적표 행 선택")
    elif kind == "projection":
        n=rule["amount"]
        if "졸업 인정 총학점 · 인정" in text and not match(r"가정|예상|중복 산입"):
            if n==rule["old"]:
                return judged("S","표시한 현재 총학점과 예상값은 같지만 이미 이수한 과목의 중복 여부를 판단하지 않았다.","가정 판정")
            return judged("F","새 과목을 반영하지 않고 현재 성적표 집계를 그대로 답했다.","가정 판정")
        if match(r"(?:예상|가정 후|이수 후|가정한|반영 후|가정하면)[^.\n]{0,32}"+ncredit(n)) and not match(r"판정할 수 없|가산할 수 없"):
            return ok("기존 인정 행을 중복 산입하지 않은 가정 후 총학점이 맞다.")
    return None
