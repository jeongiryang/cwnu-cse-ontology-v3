"""Attribute claims in a streamed answer when a search returned competing evidence."""
from collections import Counter
import re
import unicodedata

from .retrieval import norm


_MISSING = re.compile(r"(?:원문|편람|자료|교육과정|근거|정보|내용|명칭|과목).{0,38}(?:없습니다|없어요|없어|미확인|확인되지|찾을수없|조회되지|확인할수없)")
_NONCLAIM = re.compile(r"무엇을도와|알려주세요|알려주시면|물어보세요|질문해주세요|확인해주세요|말씀해주세요|어떤.{0,18}(?:궁금|원하시)")
_WORD = re.compile(r"[가-힣]{2,}\d*|[a-zA-Z]{2,}\d{0,6}|\d+(?:\.\d+)?\s*(?:학점|시간|학기|학년|등급|등|위|주|점|개)")
_END = re.compile(r"(?:입니다|합니다|됩니다|에서는|으로는|으로|에서|에게|와는|과는|이며|이고|에는|에만|까지|부터|보다|라는|은|는|이|가|을|를|의|에|와|과|도|만)$")
_COMMON = {"과목","교과목","교육과정","편람","정보","안내","과정","자료","확인","근거","학점","원본","항목","학과","이수","학생","학년","학기","학수번호","원문","대학","기준","전공","교양","가능","해당","설명","질문","대해","관련"}


def terms(text):
    words=set()
    for token in _WORD.findall(str(text)):
        word=norm(token)
        stem=_END.sub("",word)
        if len(stem)>=2:word=stem
        if len(word)>=2 and word not in _COMMON:
            words.add(word)
    return words


_RANK_POINTS = re.compile(r"(?<!\d)(\d+)\s*(?:등(?!급)|위)(?:(?!\d+\s*(?:등|위|점)).){0,36}?(\d+(?:\.\d+)?)\s*점")
_EXAM_LEVEL = re.compile(r"(?<![a-z0-9])([a-z][a-z-]{0,10}[a-z])\s*[\)）:]?\s*(\d+(?:\.\d+)?)\s*(등급|급|점)", re.I)


def missing_evidence_claim(text):
    # A waiver of an obligation is a substantive claim even when the sentence ends in 없다.
    without_obligation=re.sub(r"필요(?:가|는|도)?없", "불필요", norm(text))
    # A reason for rejecting an academic conclusion is not a statement about missing sources.
    claim=re.sub(r"근거로(?=.{0,38}(?:충족|채웠|인정|대체|이수|면제|통과).{0,14}"
                 r"(?:볼|간주할|인정할|판단할|단정할|판정할)수없)", "이유로", without_obligation)
    return bool(_MISSING.search(claim))


def answer_sources(text, rows):
    """Choose evidence for each affirmative clause. Duplicate copies do not earn extra citations."""
    sources=[(r,norm(r["text"]),terms(r["text"])) for r in rows]
    support=set()
    frequency=Counter(w for _,_,words in sources for w in words)
    levels_by_row={r["id"]:{(name.casefold(),number,unit) for name,number,unit in _EXAM_LEVEL.findall(r["text"])} for r in rows}
    for clause in re.split(r"[\n!?]+|(?<!\d)\.(?=\s|$)|(?<=다)\.\s*",text):
        normal=norm(clause)
        if not normal or missing_evidence_claim(normal) or _NONCLAIM.search(normal):
            continue
        asked=terms(clause)
        ranks=set(_RANK_POINTS.findall(clause))
        for name,number,unit in _EXAM_LEVEL.findall(clause):
            fact=(name.casefold(),number,unit)
            witnesses=[r for r,_,_ in sources if fact in levels_by_row[r["id"]]]
            if len(witnesses)==1:
                support.add(witnesses[0]["id"])
        matches=[]
        for row,body,words in sources:
            if ranks and (row_ranks:=set(_RANK_POINTS.findall(row["text"]))) and not ranks.intersection(row_ranks):
                continue
            found={w for w in asked if w in words or len(w)>=3 and w in body}
            if not found:continue
            strong=any(re.fullmatch(r"[a-z]{2,6}\d{3,5}",w) for w in found)
            if not strong and (len(found)<2 and not any(len(w)>=4 and w in words and frequency[w]==1 for w in found)):
                continue
            matches.append((row,found))
        # Keep independent facts on different pages; reprinting the same fact adds no support.
        covered=set()
        while matches:
            best=max(matches,key=lambda pair:sum(len(w)/(1+frequency[w]) for w in pair[1]-covered))
            new=best[1]-covered
            if not new:break
            # One incidental noun can also occur in an unrelated heading or example.
            # A second page needs an identifiable value, or two new substantive anchors.
            rare={w for w in new if len(w)>=3 and frequency[w]<=1}
            if not covered or len(rare)>=2 or any(re.search(r"\d",w) for w in new):
                support.add(best[0]["id"])
            covered.update(new)
            matches.remove(best)
    return [r for r in rows if r["id"] in support]


def catalogue_claim_sources(answer, rows):
    """Match the visible offering values to graph cells, including their units."""
    clauses=[part for part in re.split(r"[\n!?]+|(?<=다)\.\s*",answer)
             if part and not missing_evidence_claim(part) and not _NONCLAIM.search(norm(part))]
    claims=" ".join(norm(part) for part in clauses)
    def english(text):
        return re.sub(r"[‐‑–—]","-"," ".join(unicodedata.normalize("NFKC",text).casefold().split()))
    original=english(" ".join(clauses))
    by_value={}
    for row in rows:
        for field,value in row.get("citation_values",()):
            if field=="english":
                value=english(value)
                found=re.search(r"(?<![a-z0-9])"+re.escape(value)+r"(?![a-z0-9])",original)
            else:
                pattern=(r"(?<!\d)" if value[:1].isdigit() else "")+re.escape(value)
                if value[-1:].isdigit():pattern+=r"(?!\d)"
                found=re.search(pattern,claims)
            if found:by_value.setdefault((field,value),[]).append(row)
    used=set()
    for candidates in sorted(by_value.values(),key=len):
        named=[r for r in candidates if any(name and name in claims for name in r["citation_scope"])]
        if named:used.update(r["id"] for r in named)
        elif not any(r["id"] in used for r in candidates):used.add(candidates[0]["id"])
    return [r for r in rows if r["id"] in used]


def cited_evidence(trace, rows, answer):
    if any("citation_values" in row for row in rows):
        selected=catalogue_claim_sources(answer,rows)
        notes=[r for r in rows if "citation_values" not in r]
        if notes:selected+=answer_sources(answer,notes)
    else:
        selected=answer_sources(answer,rows)
    trace["retrieved_evidence"]=trace.get("evidence",[])
    trace["evidence"]=[{k:r[k] for k in ("id","page","start","end") if k in r} for r in selected]
    return sorted({r["page"] for r in selected})


def withdrawal_provisions(question, rows):
    """Bind a change of enrolment status and its stated credit effect to the same provision."""
    q=norm(question)
    actions=set(re.findall(r"포기|철회|취소|중단",q))
    if len(actions)!=1 or not re.search(r"이수구분|학점|인정|어떻게(?:되|바뀌)|처리",q):
        return []
    if re.search(r"또한|동시에|그리고|각각|기간|비교|신청방법|절차",q):
        return []
    scopes={s for s in ("교직","복수전공","부전공","융합전공","연계전공","현장실습") if s in q}
    action=next(iter(actions))
    results=[]
    for row in rows:
        for line in row.get("text","").splitlines():
            text=norm(line)
            if (action in text and all(k in text for k in scopes)
                    and re.search(r"인정|산입|처리|취득학점|이수구분",text)):
                results.append({**row,"text":line.strip()})
    return results


def relevant_candidates(question, facts, verified_ids, *, track_subjects=(), tracks=()):
    """Route tags alone cannot establish that a ranked row concerns the student's subject."""
    clues=terms(question)-{"알려줘","알려주세요","가르쳐줘","뭐야","무엇","어떻게","얼마","되는지","있나요"}
    if not clues and not track_subjects:return facts
    def matches(row):
        if track_subjects and row.get("kind")=="CurriculumTrack":
            return row.get("department") in track_subjects and (not tracks or row.get("track") in tracks)
        return row["id"] in verified_ids or any(word in norm(row["text"]) for word in clues)
    return [r for r in facts if matches(r)]


def course_scope_sources(university,plan,packet,rows,trace):
    """Cite the printed cells used for a common value or the named examples of an ambiguity."""
    from .offering_scope import scoped_writer_values

    summary=packet.get("동명과목의 요청 열 대조")
    if summary and not summary["학생의 개설 구분 확인 필요"] and not plan.get("student_year"):
        common=scoped_writer_values(summary).get("모든 해당 행에 공통인 값",{})
        if common and set(common)==set(summary["질문한 항목"]):
            sample=next((r for r in rows if r.get("kind")=="교과목" and
                         all(r.get(field) not in (None,"") for field in plan["fields"])),None)
            if sample:
                supporting=set(university.offering_source_ids([sample["id"]]))
                if packet.get("공통 졸업규정에서 직접 언급된 과목"):
                    supporting.update(set(university.graduation_rules).intersection(r["id"] for r in rows))
                trace["retrieved_evidence"]=trace["evidence"]
                trace["evidence"]=[r for r in trace["evidence"] if r["id"] in supporting]
                return sorted({r["page"] for r in trace["evidence"]}),None
    from .offering_scope import field_value,labelled_value
    from .university_query import COURSE_FIELDS,HOUR_FIELDS

    annotated=[]
    columns=summary.get("질문한 항목",{}) if summary else {}
    # An empty cell or an eligibility note is explained in prose. Keep its full source context.
    typed=bool(columns) and not plan.get("student_year") and not plan.get("eligibility_title") and all(
        not field.get("미기재인 개설 구분 수") and
        ("모든 해당 편성행의 값" in field or "서로 다른 기재값 수" in field) for field in columns.values())
    fields=set(plan.get("fields",()))|{"code"}
    for row in rows:
        copy={**row,"text":" ".join(str(row.get(k) or "") for k in ("department","code","name","text"))}
        if typed and row.get("kind")=="교과목":
            values=[]
            for label,key in (COURSE_FIELDS|HOUR_FIELDS).items():
                if key not in fields or key=="name":continue
                value=field_value(key,row.get(key))
                if value is None:continue
                printed=str(labelled_value(label,value))
                if key!="english":printed=norm(printed)
                if printed:values.append((key,printed))
            copy["citation_values"]=values
            school=university.session_labels.get(row["id"],row.get("department")) or "공통 교양"
            copy["citation_scope"]=[norm(school),norm(row.get("code"))]
        annotated.append(copy)
    return sorted({r["page"] for r in rows}),annotated
