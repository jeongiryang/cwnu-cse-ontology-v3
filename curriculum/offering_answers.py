"""Keep the scope and units of values from identically named offerings in the answer."""
from .offering_scope import labelled_value


BLANK = ("공란", "빈칸", "비어", "미기재", "기재되지", "명시되지", "기재되어 있지", "적혀 있지", "미표기")


def column_result(column, field):
    if "모든 해당 편성행의 값" in field:
        value = labelled_value(column, field["모든 해당 편성행의 값"])
        return {"공통값":value}, [value]
    if field.get("이 항목을 명시한 편성행 수") == 0:
        return {"원표에서의 상태":"모든 해당 행에서 공란"}, [BLANK]
    groups = field.get("기재값과 개설 구분 예시", [])
    if len(groups) != field.get("서로 다른 기재값 수"):
        return None, []
    values = [labelled_value(column, group["편성값"]) for group in groups]
    data = {"원표에 기재된 모든 값":values}
    anchors = list(values)
    if len(groups)==1 and groups[0]["해당 값의 개설 구분 수"]==1:
        data["이 값이 기재된 편성"] = groups[0]["개설 구분 예시"]
        anchors.append(data["이 값이 기재된 편성"])
    if count := field.get("미기재인 개설 구분 수"):
        data["공란인 개설 구분 수"] = count
        anchors.append(BLANK)
        if count==1:
            data["공란인 편성"] = field["미기재인 개설 구분 예시"]
            anchors.append(data["공란인 편성"])
    return data, anchors


def offering_answer_fields(evidence):
    if comparisons := evidence.get("과목별 실습 기간 비교"):
        winner = evidence.get("비교 결과 과목")
        if not winner:
            return []
        results = {}
        anchors = []
        for name, summary in comparisons.items():
            field = summary["질문한 항목"]["실습기간(주)"]
            group, _ = column_result("실습기간(주)", field)
            if not group:
                return []
            values = group.get("원표에 기재된 모든 값") or [group.get("공통값")]
            if None in values:
                return []
            results[name] = values
            anchors.extend([name, *values])
        return [("해당 계절에 기간이 적힌 편성끼리 비교한다. 비교 결과와 각 과목의 주 수를 모두 쓰고, "
                 "학과별로 기간이 다르면 기재된 가능성을 구분한다.",
                 {"편성 계절":evidence.get("지정한 계절"), "과목별 전체 실습기간":results,
                  "비교 결과 과목":winner}, anchors)]

    summary = evidence.get("동명과목의 요청 열 대조", {})
    columns = summary.get("질문한 항목", {})
    if not columns or "학생이 적은 수치의 대조" in summary:
        return []
    if placement := summary.get("질문한 학년의 편성 여부"):
        allowed = placement.get("이 학년을 편성한 개설 구분")
        excluded = placement.get("다른 학년만 편성한 개설 구분")
        if not allowed or not excluded or not set(columns)<={"학년","편성학기"}:
            return []
        grade = f'{placement["학생이 말한 학년"]}학년'
        data = {"학생의 학년":grade, "이 학년이 대상인 예시":allowed["예시"],
                "이 학년이 대상이 아닌 예시":excluded["예시"]}
        anchors = [grade, allowed["예시"], excluded["예시"]]
        terms = placement.get("그 학년을 포함하는 행의 편성학기", [])
        if "편성학기" in columns and terms:
            data["그 학년이 편성된 행에서만 확인한 학기"] = terms
            anchors.extend(t if t!="학기 미기재" else BLANK for t in terms)
        return [("각 예시 학과에서 학생의 학년이 대상인지 구분한다. 주어진 편성학기와 공란을 구분하고, "
                 "학생에게 소속 학과를 확인한다.", data, anchors)]

    missing = [col for col,f in columns.items() if f.get("미기재인 개설 구분 수")
               or f.get("이 항목을 명시한 편성행 수")==0]
    if not missing or not set(columns)<={"관련학과","학점","실습기간(주)","실기시수","이론시수"}:
        return []
    results = {}
    anchors = []
    for col,f in columns.items():
        group, required = column_result(col,f)
        if group is None:
            return []
        results[col] = group
        anchors.extend(required)
    clarification = summary["학생의 개설 구분 확인 필요"]
    instruction = ("원표에 값이 적힌 편성과 빈칸인 편성을 구분한다. 학점, 전체 실습 주 수, 주당 수업 시수는 "
                   "각각 독립된 열이다. 숫자가 같아도 해당 단위를 모두 쓰고, 표에서 비어 있는 열을 명시한다.")
    if clarification:
        instruction += " 같은 이름의 과목은 어느 학과에서 수강할지 묻는다."
    return [(instruction,{"질문에 해당하는 원표 열":results},anchors)]
