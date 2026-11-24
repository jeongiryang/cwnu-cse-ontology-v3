"""Identify pasted code locally while preserving a separately stated curriculum question."""
import re

CODE_LINE=re.compile(r"^\s*(?:\x60{3}|</?[A-Za-z][\w-]*(?:[\s>])|(?:const|let|var|def|function|class|import|from|return|print|console\.log)\b|[{};]\s*$)")
QUESTION=re.compile(r"학점|학기|졸업|교양|전공|학수번호|교과목|학과|이수|교육과정|성적표|면제|교직|필수|편성")
ASK=re.compile(r"[?？]|알려|궁금|얼마|몇|어떻게|무엇|뭐|가능|맞나|필요")


def pasted_request(text):
    lines=text.splitlines()
    code=sum(bool(CODE_LINE.search(line)) for line in lines if line.strip())
    enclosed=bool(re.search(r"(?s)\x60{3}.*\x60{3}|^\s*<([a-z][\w-]*)\b[^>]*>.*</\1>\s*$",text,re.I))
    if code<2 and not enclosed:return None,text
    outside=re.sub(r"(?s)\x60{3}.*?\x60{3}","",text)
    questions=[line.strip() for line in outside.splitlines() if not CODE_LINE.search(line) and QUESTION.search(line) and ASK.search(line)]
    if questions:return None,"\n".join(questions)
    return {"처리":"교육과정 범위 안내","지원":["교육과정 및 과목 조회","본인 성적표 졸업요건 판정"]},text
