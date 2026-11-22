"""Verify every query-topic target against its original PDF cells, including the dotted grid."""
import gzip
import json
import re
import pdfplumber
from curriculum.vocabulary import source_fields
from .teacher import ROOT,OUT,read,save
from .source_check import form


def main():
    spec=read(ROOT/'data/query-vocabulary.json')
    nodes=[n['properties'] for n in json.loads(gzip.decompress((ROOT/'data/curriculum.json.gz').read_bytes()))['nodes']]
    results=[]
    with pdfplumber.open(ROOT/'sources/curriculum-2026.pdf') as pdf:
        roadmap=pdf.pages[14].find_tables()[1];road=roadmap.extract()
        for topic in spec['topics']:
            for rule in topic['links']:
                group=[n for n in nodes if n.get('kind')==rule['kind'] and n['excerpt_page']==rule['page'] and (not rule.get('name') or rule['name']==n['name'])]
                for n in group:
                    p=pdf.pages[n['excerpt_page']-1];scope=n['kind']
                    if scope=='RoadmapPlacement':
                        row=[i for i in range(1,9) if (road[i][0] or road[i-1][0])==str(n['year']) and road[i][1]==n['term']][0]
                        col=next(i for i,v in enumerate(road[0]) if form(v)==form(n['major_ability']))
                        x=roadmap.rows[0].cells[col];y=roadmap.rows[row].cells[1]
                        raw=p.crop((x[0]+.4,y[1]+.4,x[2]-.4,y[3]-.4)).extract_text() or ''
                        literal=re.sub(r'\s','',raw);course=re.sub(r'\s','',n['course_name'])
                        ok=course in literal and bool(re.search(re.escape(course)+r'\*',literal))==n['required_mark']
                    elif scope=='Recommendation':
                        table=p.extract_tables()[0];row=next(r for r in table if r[1]==n['course_code'])
                        raw=' | '.join(map(str,row));ok=(form(row[2])==form(n['course_name']) and form(row[3])==str(n['credits']) and form(row[5])==form(n['suggested_year_term']))
                    elif scope=='CurriculumTrack':
                        table=p.extract_tables()[1];i=next(i for i,r in enumerate(table) if r[1]==n['degree_track'])
                        raw=table[i]
                        def cell(j):return next((table[k][j] for k in range(i,2,-1) if table[k][j] is not None),'')
                        ok=all(form(cell(j))==str(n[k]) for j,k in [(13,'graduation_total_credits'),(3,'balanced_credits'),(11,'major_total_credits')])
                    elif scope=='RequirementCreditGroup':
                        table=p.extract_tables()[0];raw=[table[int(re.search(':row:(\\d+)',sid)[1])][4] for sid in n['source_unit_ids'] if sid.endswith(':04')]
                        ok=str(n['credits']) in [form(v) for v in raw]
                    elif scope=='CourseOffering':
                        table=p.extract_tables()[n['table_index']-1];raw=table[n['table_row']]
                        fields=source_fields(rule['relation'],n)
                        category=''.join(raw[2].split());printed=raw[4]
                        note=pdf.pages[16].extract_text()
                        ok=(raw[3]==n['course_code'] and form(printed.replace('※',''))==form(n['course_name']) and
                            fields['single_category']==category and fields['single_required']==(category=='전공필수') and
                            fields['minor_marked']==('※' in printed) and '부전공' in note and '※' in note)
                    elif scope=='CourseRestriction':
                        table=p.find_tables()[0];header,stacked=table.extract()
                        codes=stacked[2].splitlines();i=codes.index(n['course_code'])
                        box=table.rows[1].cells
                        code=next(w for w in p.crop(box[2]).extract_words() if w['text']==codes[i])
                        dept=min(p.crop(box[0]).extract_words(),key=lambda w:abs(w['top']+w['bottom']-code['top']-code['bottom']))['text']
                        raw=[dept,stacked[3].splitlines()[i],stacked[4].splitlines()[i]]
                        values=source_fields(rule['relation'],n)
                        ok=(raw==[n['restricted_department'],n['course_name'],n['credits_hours_literal']] and
                            form(header[4])==form('학점/시수') and [values['credits'],values['contact_hours']]==list(map(int,raw[2].split('/'))))
                    elif scope=='Exemption':
                        table=p.extract_tables()[1];i=int(re.search(r':row:(\d+)',n['id'])[1]);raw=table[i]
                        ok=raw[1:3]==[n['test'],n['score_literal']]
                        fields=source_fields(rule['relation'],n)
                        if 'minimum_scores' in fields:ok=ok and fields['minimum_scores']==[int(v) for v in re.findall(r'\d+',raw[2])]
                        elif 'minimum_rating' in fields:ok=ok and raw[2].startswith(fields['minimum_rating']+'(')
                        elif 'level' in fields:ok=ok and raw[2]==f"Level {fields['level']}: {fields['minimum_score']}"
                        else:ok=ok and re.search(r'\d+',raw[2])[0]==str(fields['minimum_score'])
                    elif scope=='TransitionClause':
                        table=p.extract_tables()[0];idx=int(re.search(':row:(\\d+)',n['id'])[1]);raw=table[idx]
                        ok=form(n['text']) in form(' '.join(v or '' for v in raw)) and all(str(year) in form(raw[0]) for year in (n['curriculum_year_from'],n['curriculum_year_to']))
                    else:raise ValueError(scope)
                    results.append(dict(topic=topic['id'],relation=rule['relation'],source_id=n['id'],page=n['excerpt_page'],pdf_literal=raw,matched=ok))
    save(OUT/'graph-path-audit.json',dict(total=len(results),matched=sum(r['matched'] for r in results),rows=results))
    missed=[r['source_id'] for r in results if not r['matched']];print(len(results),'mismatches',missed)
    if missed:raise ValueError('Inspect the original PDF cells.')


if __name__=='__main__':main()
