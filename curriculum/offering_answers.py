"""Keep the scope and units of values from identically named offerings in the answer."""
import re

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


def placement_sections(placement, columns, question):
    allowed = placement.get("이 학년을 편성한 개설 구분")
    excluded = placement.get("다른 학년만 편성한 개설 구분")
    if not allowed or not excluded or not set(columns)<={"학년","편성학기"}:
        return []
    grade = f'{placement["학생이 말한 학년"]}학년'
    totals = {"학생의 학년":grade}
    anchors = [grade]
    specific=not question or bool(re.search(r"어느\s*학과|무슨\s*학과|어떤\s*학과|학과별|몇\s*(?:곳|개|학과)|목록|학과명",question))
    for label, group in (("이 학년을 편성",allowed),("다른 학년만 편성",excluded),
                         ("대상 학년 미기재",placement.get("학년 판정이 미확정인 개설 구분"))):
        if group and specific:
            count = group["개설 구분 수"]
            totals[label] = {"학과·전공 수":count}
            if count==1:
                totals[label]["해당 학과·전공"] = group["예시"]
                anchors.append(group["예시"])
    if not specific:
        totals["편성표 대조"]="해당 학년을 포함한 개설 구분과 다른 학년만 편성한 개설 구분이 모두 있음"
    sections = [("이 학생 학년의 편성이 학과에 따라 다르다는 점을 밝히고 어느 학과의 수업인지 묻는다. "
                 "편성과 실제 수강 승인은 구별한다.",totals,anchors)]
    if re.search(r"가능한?학년|가능하다고적힌학년|학년[·ㆍ과]?학기범위",re.sub(r"\s+","",question)):
        ranges = columns["학년"].get("기재값과 개설 구분 예시",[])
        if ranges and len(ranges)==columns["학년"].get("서로 다른 기재값 수"):
            grades = [labelled_value("학년",g["편성값"]) for g in ranges]
            sections.append(("학생이 요청한 전체 대상 학년 범위를 편성별로 요약한다.",
                             {"서로 다른 편성 대상 학년":grades},grades))
    terms = placement.get("대상 학년의 학기별 편성", [])
    if not specific:
        terms=[{"해당 행의 편성학기":term["해당 행의 편성학기"]} for term in terms]
    if "편성학기" in columns and terms:
        anchors = []
        for term in terms:
            label = term["해당 행의 편성학기"]
            if label=="학기 미기재":
                anchors.append(BLANK)
                if "유일한 개설 구분" in term:
                    anchors.append(term["유일한 개설 구분"])
            elif label=="1학기·2학기":
                anchors.extend([("1학기","1·2학기","1,2학기","1~2학기","두 학기","매 학기","양 학기"),
                                ("2학기","두 학기","매 학기","양 학기")])
            elif label=="하계·동계":
                anchors.extend([("하계","여름"),("동계","겨울")])
            else:
                anchors.append(label)
        sections.append(("앞에서 말한 학생 학년이 편성된 행의 학기만 설명한다. 학기 미기재가 있으면 "
                         "그 행에 한정하고 다른 학과의 값과 합치지 않는다.",{"학기별 해당 편성":terms},anchors))
    return sections


def offering_answer_fields(evidence, question=""):
    if comparisons := evidence.get("과목별 실습 기간 비교"):
        winner = evidence.get("비교 결과 과목")
        if winner not in comparisons:
            return []
        sections = []
        for name in sorted(comparisons, key=lambda course: course != winner):
            summary = comparisons[name]
            field = summary["질문한 항목"]["실습기간(주)"]
            group, _ = column_result("실습기간(주)", field)
            if not group:
                return []
            values = group.get("원표에 기재된 모든 값") or [group.get("공통값")]
            if None in values:
                return []
            data = {"과목명": name, "해당 편성에 기재된 전체 실습기간": values}
            if season := evidence.get("지정한 계절"):
                data["편성 계절"] = season
            if name == winner:
                data["이 과목이 해당하는 비교 결과"] = evidence.get("비교 기준", "학생이 물은 비교의 결과")
            instruction = ("이 과목의 이름과 해당 편성의 전체 실습기간을 설명한다. 비교 결과가 주어지면 먼저 밝힌다. "
                           "기간이 여러 가지면 학과별 가능성으로 구분하고 각 숫자에 주 단위를 붙인다.")
            sections.append((instruction, data, [name, *values]))
        return sections

    summary = evidence.get("동명과목의 요청 열 대조", {})
    columns = summary.get("질문한 항목", {})
    if not columns or "학생이 적은 수치의 대조" in summary:
        return []
    if placement := summary.get("질문한 학년의 편성 여부"):
        return placement_sections(placement,columns,question)

    missing = [col for col,f in columns.items() if f.get("미기재인 개설 구분 수")
               or f.get("이 항목을 명시한 편성행 수")==0]
    if not missing or not set(columns)<={"관련학과","학점","실습기간(주)","실기시수","이론시수"}:
        return []
    offerings = evidence.get("같은 이름의 편성 과목",[])
    identity = {"질문한 교과목명":offerings[0]["과목"]} if offerings else {}
    if set(columns)=={"관련학과"}:
        field = columns["관련학과"]
        groups = field.get("기재값과 개설 구분 예시",[])
        if len(groups)==1 and groups[0]["해당 값의 개설 구분 수"]==1 and field.get("미기재인 개설 구분 수")==1:
            entry = groups[0]
            school, contact = entry["개설 구분 예시"], entry["편성값"]
            blank = field["미기재인 개설 구분 예시"]
            return [("해당 과목이 어느 편성에 속하고 관련학과 칸에 무엇이 적혔는지 말한다. "
                     "관련학과 값을 과목명이나 개설 주체로 바꾸지 않는다.",
                     {**identity,"개설 구분":school,"관련학과 칸의 인쇄값":contact},[school,contact]),
                    ("개설 구분에 주어진 학교 조직의 이름을 그대로 문장의 주어로 써서, 그 편성의 관련학과 칸이 공란임을 밝힌다. "
                     "개설 학과의 수나 다른 학과의 개설 여부에 관한 판단을 덧붙이지 않는다.",
                     {**identity,"개설 구분":blank,"공란인 열":"관련학과"},[blank,"관련학과",BLANK])]
    results = {}
    anchors = []
    empty = []
    duration = columns.get("실기시수",{}).get("실기 칸에 기간 단위로 적힌 값")
    for col,f in columns.items():
        if f.get("이 항목을 명시한 편성행 수")==0:
            if col!="실기시수" or not duration:
                empty.append(col)
            continue
        group, required = column_result(col,f)
        if group is None:
            return []
        if col=="실기시수" and duration:
            if count := group.pop("공란인 개설 구분 수",None):
                group["주당 시수가 기재되지 않은 개설 구분 수"]=count
            if school := group.pop("공란인 편성",None):
                group["주당 시수가 기재되지 않은 개설 구분"]=school
        results[col] = group
        anchors.extend(required)
    clarification = summary["학생의 개설 구분 확인 필요"]
    instruction = ("주어진 열의 값과 단위만 원표대로 알려준다. 숫자가 같아도 각 열의 단위를 모두 쓰고, "
                   "일부 행에만 값이 있으면 그 범위를 밝힌다. 입력에 없는 열에는 어떤 설명도 덧붙이지 않는다.")
    if clarification:
        instruction += " 같은 이름의 과목은 어느 학과에서 수강할지 묻는다."
    sections = [(instruction,{**identity,"질문에 해당하는 원표 열":results},anchors)] if results else []
    if duration:
        sections.append(("실기 칸에 주 단위로 인쇄된 값은 전체 실습기간이며, 그 행에서 주당 실기시간은 "
                         "별도 기재되지 않았다고 설명한다. 실제로 표기된 기간을 그대로 적는다.",
                         {**identity,"실기 칸에 적힌 전체 실습기간":duration,"주당 실기시간으로 환산 가능":False},
                         [*duration,"주당"]))
    if empty:
        hour_names = {"실기시수":("실기시수","실기 시간","실기 수업 시간"),"이론시수":("이론시수","이론 시간","이론 수업 시간")}
        sections.append(("원표의 열 이름을 적고 이 열의 값이 공란임을 짧게 말한다. "
                         "시수는 주당 수업 시간이다. 다른 열은 이 문장에서 다루지 않는다.",
                         {**identity,"모든 해당 표에서 기재가 없는 열":empty},
                         [*(hour_names.get(col,col) for col in empty),BLANK]))
    return sections
