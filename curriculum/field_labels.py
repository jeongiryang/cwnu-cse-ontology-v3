"""Closed output vocabulary for the optional course-field model."""
from hashlib import sha256
import re


def exclusively_requested_columns(question):
    text=re.sub(r"\s+","",question)
    return bool(re.search(r"(?:학점|크레딧|학년|학기|시수|시간|구분|분류|코드|학수번호|과목명|영문명|국문명)"
                          r"(?:칸|란|열)?만(?:을)?(?:딱)?(?:빼(?:주|줘|달)|뽑|추려|적어|써|알려|보여|추출)",text))

LABELS = {
    "A": ("credits", "편성 학점"),
    "B": ("schedule", "편성 학년 및 학기"),
    "C": ("category", "이수 구분"),
    "D": ("code", "학수번호"),
    "E": ("english", "영문 과목명"),
    "F": ("name", "한글 과목명"),
    "G": ("theory", "이론 시수"),
    "H": ("practice", "실기 시수"),
    "I": ("hours", "이론과 실기 시수 모두"),
    "J": ("credits_schedule", "학점과 편성 시기 모두"),
    "K": ("code_credits", "학수번호와 학점 모두"),
    "L": ("other", "그 밖의 질문, 규정, 성적표, 모호하거나 여러 대상인 질문"),
}
FIELDS = {
    "credits": ("credits",), "schedule": ("year","term"), "category": ("category",),
    "code": ("code",), "english": ("english",), "name": ("name",),
    "theory": ("theory_hours",), "practice": ("practical_hours",),
    "hours": ("theory_hours","practical_hours"), "credits_schedule": ("credits","year","term"),
    "code_credits": ("code","credits"), "other": (),
}
PROMPT = ("학생이 말한 한 과목에 대해 편람에서 읽어야 할 열을 선택한다. "
          "요청한 열의 조합이 없거나 행정·개인 판정이면 기타를 선택한다. "
          "답은 가장 알맞은 영문 대문자 한 글자다.\n"
          + "\n".join(letter+" "+description for letter,(_,description) in LABELS.items()))
PROMPT_SHA = sha256(PROMPT.encode()).hexdigest()
