"""Compare explicit, visible conclusions to independently authored keys."""
import re
from .assess import compact,visible,judged


def equivalents(s):
    s=visible(s)
    changes={'학점이에요':'학점입니다','시수예요':'시수입니다','학기예요':'학기입니다','부족해요':'부족합니다',
        '과목이에요':'과목입니다','충족해요':'충족합니다','남아요':'남습니다','있어요':'있습니다','없어요':'없습니다',
        '필요해요':'필요합니다','해당해요':'해당합니다','확인해 보세요':'확인해 주세요','판정 결과는':'판정은'}
    for a,b in changes.items():s=s.replace(a,b)
    return re.sub(r'\s+','',s)


def reply(q,r):
    t=(r.get('terminal') or {}).get('trace',{})
    a=q.get('answer',{});op=q['operation'];s=visible(r.get('text',''));first=re.split(r'[.!?](?:\s|$)',s,1)[0]
    normalized=compact(first);f=compact(s)
    def ok(what):return judged('P',what+' 원문 정답과 일치한다.','화면 결론 대조')
    if t.get('routes')!=['student_planning']:return None
    if a.get('choose'):
        if op=='세과목중유일영역' and '이미이수한' in f:return None
        if all(any(compact(v) in normalized for v in group) for group in a['choose']) and not any(compact(v) in normalized for group in a.get('others',[]) for v in group):
            if not re.search('확인할수없|골라야하는지|미달|대상이아닙|선택하지않',normalized):
                return ok('첫 문장에서 지정한 후보가')
    if op in ('교체영역전환','대체후역량이동','동학점대안영역선택','공통학과한곳찾기','포트폴리오교체후영역','로드맵동시배치'):
        if a.get('concepts') and all(any(compact(v) in f for v in group) for group in a['concepts']):
            if op!='포트폴리오교체후영역' or ('교체후' in f and '1개영역' in f):
                return ok('표에 명시한 영역·속성·배치의 대응이')
    if 'value' not in a:return None
    v=re.escape(str(a['value']));u={'학점':'학점','시수':'(?:시수|시간)','학기':'(?:개정규)?학기','학년':'학년','영역':'개(?:영역)?'}.get(a['unit'],re.escape(a['unit']))
    n=r'(?<!\d)'+v+u
    checks={'실제이수영역합집합':r'이수한영역은.+로'+n,
       '실제과목기준미충족영역수':r'남은영역은'+n,
       '동시수강편성교집합':r'공통편성은'+n,'로드맵간격계산':r'배치의간격은'+n,
       '같은학년두학기계획':r'모두'+n+r'에배치',
       '교체전체시수차':n+r'늘어','동학점교체실기차':n+'늘어','동학점교체이론차':n+'줄어',
       '교체학점증가':n+'늘어','수강취소순변동':n+'줄어','개인시간표초과량':n+'초과',
       '선택기회비용':r'후보와의차이는'+n,'두대학동일성적상한차이':r'차이는'+n,
       '전공유형변경부족량차':r'부족분차이는'+n,'두입학연도경과학점차':r'차이는'+n,
       '재수강제외신규학점':n+r'만늘어','서로다른시수부분합':'합계'+n,
       '실제두과목후졸업총량':n+r'(?:더)?(?:남|부족|더필요)',
       '두영역취득후학점부족':n+r'(?:더)?(?:남|부족|더필요)','계획목표남은칸':n+r'(?:더)?남',
       '묶음이론시간':'합계'+n,'묶음실기부담':'합계'+n}
    if op in checks and re.search(checks[op],f):
        return ok('묻는 연산의 결과값·단위와 방향이')
    if op=='전공교양동시부족비교' and a.get('concepts') and all(any(compact(v) in f for v in group) for group in a['concepts']):
        if re.search(n+r'으로더부족',f):return ok('큰 부족분과 해당 이수 구분이')
    return None
