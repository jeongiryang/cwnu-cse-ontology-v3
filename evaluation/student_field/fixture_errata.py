"""Review confirmed fixture-key corrections without rewriting the sealed browser capture."""
import hashlib
from .teacher import HERE

ELIGIBLE='be7f006ce204a0a843b3f65316f4d467178d5e1634192241ab0a8bf043edf22b'


def apply(row):
    audit=row.get('audit') or {}
    expected=[{'field':'major.earned','expected':78,'actual':81}]
    if audit.get('fixture') not in ('J5-X016','J5-X016.xlsx') or audit.get('differences')!=expected:return row
    path=HERE/'sheets/J5-X016.xlsx'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=ELIGIBLE:raise ValueError('The adjudicated workbook changed')
    import openpyxl
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        rows=iter(book.active.values);header=next(rows)
        fields=[dict(zip(header,r)) for r in rows]
        earned=sum(r['취득학점'] for r in fields if r['공식인정구분'] in ('전공필수','전공선택') and r['성적'] not in ('F','W'))
        if len({r['학수번호'] for r in fields})!=len(fields) or earned!=81:raise ValueError('Recount differs')
    finally:book.close()
    return {**row,'audit':{**audit,'raw_differences':expected,'differences':[],'key_erratum':'전공 21+60=81. 엑셀 생성 뒤 증가한 전공선택 3학점이 부가 정답표 한 칸에서 누락됨.'}}
