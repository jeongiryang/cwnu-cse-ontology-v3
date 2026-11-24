"""Match ledger outcomes to the actual course offering before explaining a missing subject."""
import re
from .retrieval import norm
from .transcript import ledger_values


def audit_packet(knowledge, claims, ledger, question):
    facts=ledger_values(claims,ledger)
    rules=facts.get("요건",[])
    missing={norm(name) for r in rules for name in r.get("missing_items",[])}
    rows=[r for r in knowledge.courses if norm(r["course_name"]) in missing and r.get("category")=="전공필수"]
    if rows:
        facts["미이수필수과목상세"]=[{"과목":r["course_name"],"학수번호":r["course_code"],
                                   "편성학점":r["credits"],"이수구분":r["category"]} for r in rows]
        zero=[r["course_name"] for r in rows if r.get("credits")==0]
        if zero and re.search("0학점|영학점|상담",question):
            facts["미이수영학점과목명"]=zero
            facts["미이수영학점과목수"]=len(zero)
        failures=[e for e in ledger.get("excluded",[]) if norm(e.get("course","")) in missing]
        if failures:
            facts["해당과목의제외행"]=ledger_values(failures,ledger)
    if facts.get("제외") or facts.get("해당과목의제외행"):
        facts["제외행의인정학점기여"]=0
    q=norm(question)
    if re.search("인정|배정|잡힌|잡혀|쌓인|누적",q) and rules:
        facts["현재인정학점"]={r["label"]:r["earned"] for r in rules if "earned" in r}
    if facts.get("확인사항"):
        facts["확인할항목"]=[v for x in facts["확인사항"] for v in (x.get("미확정근거") or {}).get("확인항목",[])]
    return facts,rows
