"""Resolve department names against the scopes in one verified edition of the graph."""
import asyncio
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
import unicodedata

import httpx

from .university_graph import DEPARTMENTS, norm

# Existing student vocabulary. Every entry is registered on the matching graph scope.
KNOWN = {"컴퓨터공학과": ("컴공", "컴공과")}
WORD = re.compile(r"[가-힣A-Za-z0-9]+(?:\([가-힣A-Za-z0-9/]+\))?")
ENDING = re.compile(r"(?:으로할게요|로할게요|으로요|으로|에서의|에서는|에서|입니다|이에요|예요|인데요|인데|이요|이야|인뎅|이랑|랑|하고|으로|의|은|는|을|를|도|요|임|이|가|로|에)$")
CHOICE = re.compile(r"^(?:(?:저는|저요|선택은)\s*)?(\d{1,2})\s*(?:번째|번)?\s*(?:으로할게요|으로할게|으로요|으로|이요|이야|입니다|이에요|이거요|요|할게요)?[.! ]*$")
FIELD_WORDS = {"단일전공","복수전공","부전공","융합전공","연계전공","심화전공","주전공","다전공","전공",
               "학과","학부","학점","교양","교양학점","과목","학과별","타학과","다른학과","우리학과","무슨과","어느학과","몇학점","결과"}
ENTITY_END = re.compile(r"학과|학부|전공|과$")
SUFFIX = re.compile(r"(?:학과|학부|전공|과)$")
COHORT_PREFIX = re.compile(r"^(?:20)?\d{2}(?:학번|학년도)")
QUESTION_SUFFIX = re.compile(r"졸업(?:요건|조건|기준|총학점)|(?:단일|복수)전공(?:졸업|기준)")


def registered_aliases(title):
    bare = re.sub(r"\([^()]*\)", "", title).strip()
    forms = {title, bare, *KNOWN.get(bare, ())}
    words = bare.split()
    if len(words) > 1:
        forms.add(words[-1])
        if words[0].endswith("학부"):
            forms.add(words[0])  # A shared faculty intentionally resolves to several IDs.
    if bare.endswith("학과") and not bare.endswith(("공학과","과학과")) and len(bare) > 3:
        forms.add(bare[:-2] + "과")
    return sorted(form for form in forms if len(norm(form)) >= 2)


@dataclass(frozen=True)
class Surface:
    start: int
    end: int
    text: str


def without_ending(word):
    reduced = ENDING.sub("", word)
    return reduced if len(reduced) >= 2 else word


def surfaces(question):
    words = list(WORD.finditer(question))
    result = []
    for i, end in enumerate(words):
        word = end[0]
        prefix = COHORT_PREFIX.match(word)
        offset = prefix.end() if prefix else 0
        short = QUESTION_SUFFIX.search(word, offset)
        limit = short.start() if short else len(word)
        trimmed = without_ending(word[offset:limit])
        if not trimmed:
            continue
        last = end.start() + offset + len(trimmed)
        result.append(Surface(end.start()+offset,last,trimmed))
        if offset:
            continue
        for j in range(max(0,i-3),i):
            if not all(question[left.end():right.start()].isspace() for left,right in zip(words[j:i],words[j+1:i+1])):
                continue
            start=words[j].start()
            result.append(Surface(start,last,question[start:last]))
    return result


def stem(name):
    return SUFFIX.sub("", norm(name))


def close_spelling(a,b):
    if len(a)>len(b): a,b=b,a
    if len(b)-len(a)>1: return False
    head=next((i for i,(x,y) in enumerate(zip(a,b)) if x!=y),len(a))
    if len(a)!=len(b):return a[head:]==b[head+1:]
    return (a[head+1:]==b[head+1:] or
            head+1<len(a) and a[head:head+2]==b[head:head+2][::-1] and a[head+2:]==b[head+2:])


class DepartmentNames:
    def __init__(self,scopes):
        self.scopes={s["id"]:s for s in scopes if s["kind"] in DEPARTMENTS}
        self.names=defaultdict(list)
        titles=defaultdict(list)
        for scope in self.scopes.values():
            titles[norm(scope["title"])].append(scope)
        self.labels={}
        for ident,scope in self.scopes.items():
            peers=titles[norm(scope["title"])]
            label=scope["title"]
            if len(peers)>1:
                college=scope.get("college") or scope["chapter"]
                if sum((s.get("college") or s["chapter"])==college for s in peers)>1:
                    college+=f", 원본 {scope['start']}쪽"
                label+=f" ({college})"
            self.labels[ident]=label
            self.names[norm(label)].append(ident)
            for alias in {scope["title"],*scope.get("aliases",())}:
                value=norm(alias)
                if value and ident not in self.names[value]:
                    self.names[value].append(ident)
        self.order={key:i for i,key in enumerate(sorted(self.scopes,key=lambda k:(self.scopes[k]["start"],k)))}
        self.spellings={alias:(stem(alias),unicodedata.normalize("NFD",stem(alias))) for alias in self.names}

    def exact(self,question):
        hits=[]
        for part in sorted(surfaces(question),key=lambda p:(p.start,-p.end)):
            ids=self.names.get(norm(part.text))
            if ids and not any(start<=part.start and part.end<=end for start,end,_ in hits):
                hits.append((part.start,part.end,ids))
        return hits

    def candidates(self,question):
        # Rank names, not graduation content. Generic suffixes such as 학과 carry no evidence.
        words=[p for p in surfaces(question) if not re.search(r"\s",p.text) and norm(p.text) not in FIELD_WORDS
               and not re.search(r"\d|졸업|이수유형",p.text)]
        parts=[p for p in words if ENTITY_END.search(p.text)]
        bare=not parts
        if bare:
            parts=[p for p in words if len(p.text)==2]
        ranked={}
        for part in parts:
            key=stem(part.text)
            if len(key)<2:continue
            jamo=unicodedata.normalize("NFD",key)
            for alias,(name,letters) in self.spellings.items():
                if len(name)<2 or abs(len(name)-len(key))>max(2,len(key)//2):continue
                if bare and (len(alias)!=2 or not close_spelling(key,name)):continue
                score=SequenceMatcher(None,jamo,letters,autojunk=False).ratio()
                if score<(.80 if bare else .70):continue
                close=len(key)>=3 and close_spelling(key,name)
                for ident in self.names[alias]:
                    if ident not in ranked or (score,close)>(ranked[ident][0],ranked[ident][1]):
                        ranked[ident]=(score,close,part)
        if not ranked:return [],None,False
        ordered=sorted(ranked,key=lambda k:(-ranked[k][0],self.order[k]))
        high,close,part=ranked[ordered[0]]
        nearby=[k for k in ordered if high-ranked[k][0]<=.12]
        if len(nearby)>6:return [],part,False
        return nearby,part,bool(len(nearby)==1 and close and high>=.82)

    def choice(self,reply,allowed):
        surface=re.sub(r"^(?:저는\s*|전\s+|(?:제\s*)?(?:학과|전공|소속)(?:은|는)\s*)","",reply.strip())
        compact=re.sub(r"\s+","",surface).rstrip("?!？.")
        ordinals={"첫번째":1,"첫째":1,"두번째":2,"둘째":2,"세번째":3,"셋째":3,"네번째":4}
        ordinal=ordinals.get(without_ending(compact))
        number=CHOICE.fullmatch(str(ordinal) if ordinal else compact)
        if number:
            i=int(number[1])-1
            return ("selected",allowed[i]) if 0<=i<len(allowed) and allowed[i] in self.scopes else ("invalid",None)
        if len(surface)>75:return "new",None
        candidate=without_ending(surface.strip(" .!?？"))
        if allowed and re.fullmatch(r"\d년제|주간|야간",candidate):
            matching=[k for k in allowed if k in self.scopes and candidate in self.scopes[k]["title"]]
            return ("selected",matching[0]) if len(matching)==1 else ("invalid",None)
        numbered=re.fullmatch(r"(\d{1,2})번\s+(.+)",candidate)
        if numbered:
            i=int(numbered[1])-1
            assigned=self.names.get(norm(numbered[2]),[])
            if assigned:
                return ("selected",allowed[i]) if 0<=i<len(allowed) and allowed[i] in assigned else ("invalid",None)
        exact=self.names.get(norm(candidate),[])
        if not exact:
            if "?" in surface or re.search("졸업|학점|알려|몇학기|수강|요건|과목|궁금|신청",candidate):return "new",None
            return ("invalid",None) if len(candidate)<40 and SUFFIX.search(norm(candidate)) else ("new",None)
        matches=[k for k in exact if not allowed or k in allowed]
        return ("selected",matches[0]) if len(matches)==1 else ("invalid",None)

    def bind(self,question,ident):
        title=self.scopes[ident]["title"]
        hits=self.exact(question)
        if len(hits)==1:
            a,b,_=hits[0]
            return question[:a]+title+question[b:]
        _,part,_=self.candidates(question) if not hits else ([],None,False)
        if part:return question[:part.start]+title+question[part.end:]
        return question+" (조회 학과 "+title+")"

    async def resolve(self,question,models):
        hits=self.exact(question)
        if hits:
            ids=sorted({ident for _,_,group in hits for ident in group},key=self.order.get)
            if len(hits)>1 and len(ids)>1 and re.search("차이|비교|각각|둘다|모두",norm(question)):
                return {"method":"comparison","ids":ids}
            return {"method":"exact" if len(ids)==1 else "shared_name","ids":ids,
                    "selected":ids[0] if len(ids)==1 else None}
        ids,part,strong=self.candidates(question)
        if not ids:return {"method":"no_candidate","ids":[],"selected":None}
        choices=[{"id":k,"이름":self.labels[k],"별칭":self.scopes[k].get("aliases",[])} for k in ids]
        schema={"type":"object","properties":{"id":{"type":"string","enum":["",*ids]}},"required":["id"],"additionalProperties":False}
        messages=[{"role":"system","content":"학생이 적은 학과명의 오타를 대조한다. 주어진 학과 중 명칭이 한 곳으로 충분히 좁혀지면 그 ID를, 불분명하면 빈 문자열을 출력한다."},
                  {"role":"user","content":json.dumps({"표기":part.text,"후보":choices},ensure_ascii=False)}]
        model_status="reply"
        try:
            # Give a unique, graph-supported spelling match time to finish constrained decoding.
            async with asyncio.timeout(6 if strong and len(ids)==1 else 2.5):
                answer=json.loads(await models.generate("intent",messages,budget=65,schema=schema))
            pick=answer.get("id") if isinstance(answer,dict) else None
        except (TimeoutError,ValueError,TypeError,RuntimeError,httpx.HTTPError) as error:
            pick=None
            model_status=type(error).__name__
        valid=isinstance(pick,str) and pick in ids
        if not valid and model_status=="reply":model_status="abstained" if pick=="" else "invalid_id"
        return {"method":"spelling_verified" if valid and strong else "spelling_confirm","ids":ids,"model_status":model_status,
                "model_id":pick if valid else None,"strong_name_match":strong,"selected":pick if valid and strong else None}


async def resolve_question(knowledge,models,question,pending):
    from .audit_scope import personal_request
    from .context_resolution import TRACKS, credit_field
    from .conversation import CONTROL, OPERATIONS, OUTSIDE
    from .degree_courses import checklist_question
    from .graduation_overview import is_overview

    university=knowledge.university
    names=university.department_names
    if CONTROL.search(norm(question)) or OPERATIONS.search(question) or OUTSIDE.search(norm(question)):
        return None
    original=question
    if pending:
        intent,ident=names.choice(question,pending["ids"])
        if intent=="selected":
            return {"method":"student_choice","ids":pending["ids"],"selected":ident,
                    "lookup":names.bind(pending["question"],ident),"original":pending["question"]}
        if intent=="invalid":
            return {"method":"invalid_choice","ids":[],"selected":None}
    if CHOICE.fullmatch(question.strip()):
        return {"method":"unbound_choice","ids":[],"selected":None}
    if personal_request(question) or re.search("성적표|엑셀|이수내역|내가들은",norm(question)):
        return None
    campus_policy=getattr(university,"campus_degree_policy",None)
    if campus_policy and campus_policy(question):
        return None
    overview=is_overview(question)
    checklist=checklist_question(question)
    field=credit_field(question,knowledge)
    if not (overview or checklist or field):return None
    q=norm(question)
    if not (overview or checklist):
        if re.search("편람|원본|발췌|몇쪽|페이지|모든학과|학과마다|학과별|학번이전|경과|수강신청",q):
            return None
        if university.named_courses(question) or re.search(r"[A-Za-z]{2,6}[- ]?\d{3,5}",question):
            return None
    result=await names.resolve(question,models)
    if result["method"]=="comparison":return None
    if not result.get("selected"):
        # The general-education table already distinguishes common and restricted choices.
        # A missing major does not prevent reading the named areas from that table.
        foundation=getattr(university,"foundation_list_plan",None)
        if result["method"]=="no_candidate" and foundation and foundation(question):
            return None
        # Existing edition- and campus-wide questions have their own rule routes.
        if not (overview or checklist or result["ids"] or any(t in q for t in TRACKS)):
            return None
        return {**result,"original":original}
    return {**result,"lookup":names.bind(original,result["selected"]),"original":original}


def install_aliases():
    """Add names to the live, published edition in one transaction without rebuilding any sources."""
    from .store import connection
    from .university_graph import DOC, ORIGINAL_SHA256
    driver,database=connection()
    try:
        with driver.session(database=database) as session:
            def install(tx):
                scopes=tx.run("""MATCH (d:UniversityDoc {id:$doc,sha256:$sha,ready:true})-[:HAS_CHAPTER]->(:UniversityChapter)-[:HAS_SCOPE]->(s:UniversityScope)
                    WHERE s.kind IN $kinds RETURN DISTINCT s.id AS id,s.title AS title""",
                    doc=DOC,sha=ORIGINAL_SHA256,kinds=sorted(DEPARTMENTS)).data()
                if not scopes:raise ValueError("Verified graph has no department scopes")
                rows=[{"id":s["id"],"names":registered_aliases(s["title"])} for s in scopes]
                count=tx.run("""UNWIND $rows AS row MATCH (s:UniversityScope {id:row.id})
                    SET s.aliases=reduce(names=coalesce(s.aliases,[]), value IN row.names |
                        CASE WHEN value IN names THEN names ELSE names+value END)
                    RETURN count(s) AS n""",rows=rows).single(strict=True)["n"]
                if count!=len(rows):raise ValueError("Department alias installation incomplete")
                return count
            return session.execute_write(install)
    finally:
        driver.close()


if __name__=="__main__":
    print(install_aliases())
