"""Versioned query vocabulary over the immutable 19-page source graph."""
import hashlib
import json
import re
from pathlib import Path

PATH=Path(__file__).resolve().parents[1]/"data/query-vocabulary.json"
PROJECT="cwnu-cse-ontology-v3"
RELATIONS={"CURRENT_RECOMMENDATION","HISTORICAL_RELEASE","ROADMAP_ENTRY","DEGREE_THRESHOLD","BALANCED_THRESHOLD","RESTRICTED_OFFERING","EXEMPTION_SCORE","PROGRAM_COURSE_RULE"}


def source_fields(relation,row):
    if relation=="PROGRAM_COURSE_RULE":
        return {"single_category":row["category"],"single_required":row["category"]=="전공필수","minor_marked":row["minor_required"]}
    if relation=="RESTRICTED_OFFERING":
        credit,hours=map(int,row["credits_hours_literal"].split("/"))
        return {"credits":credit,"contact_hours":hours,"department":row["restricted_department"]}
    if relation!="EXEMPTION_SCORE":return {}
    test=row["test"];literal=row["score_literal"]
    values=[int(v) for v in re.findall(r"\d+",literal)]
    if test=="OPIc":return {"scale":test,"minimum_rating":literal.split("(")[0]}
    if test=="TEPS":return {"scales":["TEPS","New TEPS"],"minimum_scores":values}
    if test=="G-TELP":return {"scale":test,"level":values[0],"minimum_score":values[1]}
    return {"scale":test,"minimum_score":values[0]}


def linked_rules(knowledge,topic,relation):
    ids=knowledge.query_topics.get(topic,{}).get('links',{}).get(relation,[])
    source=knowledge.rule_by_id
    if any(ident not in source for ident in ids):
        source={**source,**{c["id"]:c for c in knowledge.courses}}
    return [source[ident] for ident in ids]


def specification():
    raw=PATH.read_bytes();spec=json.loads(raw)
    if spec["project"]!=PROJECT:raise ValueError("Vocabulary project mismatch")
    return spec,hashlib.sha256(raw).hexdigest()


def materialize(bundle):
    spec,sha=specification()
    props=[n['properties'] for n in bundle['nodes']]
    terms={};edges={}
    for topic in spec['topics']:
        key=topic['id']
        terms[key]=dict(id=key,project=PROJECT,label=topic['label'],aliases=topic['aliases'],
                        alias_source=topic['alias_source'],vocabulary_sha256=sha,base_sha256=bundle['manifest']['bundle_sha256'])
        for rule in topic['links']:
            rel=rule['relation']
            if rel not in RELATIONS:raise ValueError("Unknown vocabulary relation")
            selected=[p for p in props if p.get('kind')==rule['kind'] and p['excerpt_page']==rule['page'] and (not rule.get('name') or p['name']==rule['name'])]
            if not selected:raise ValueError("Vocabulary rule has no PDF-grounded targets")
            edges.update({(key,rel,p['id']):source_fields(rel,p) for p in selected})
    return terms,edges


def read_links(session):
    rows=session.run("""MATCH (v:CurriculumQueryTerm {project:$project})-[e]->(n:CurriculumLiteral)
        RETURN v.id AS topic, v.aliases AS aliases, type(e) AS relation, n.id AS target, properties(e) AS fields ORDER BY n.id""",project=PROJECT)
    topics={}
    for row in rows:
        obj=topics.setdefault(row['topic'],{'aliases':row['aliases'],'links':{},'edge_fields':{}})
        obj['links'].setdefault(row['relation'],[]).append(row['target'])
        obj['edge_fields'].setdefault(row['relation'],{})[row['target']]=row['fields']
    return topics


def verify_vocabulary(session,bundle):
    terms,edges=materialize(bundle)
    actual={r['p']['id']:r['p'] for r in session.run("MATCH (v:CurriculumQueryTerm {project:$p}) RETURN properties(v) AS p",p=PROJECT)}
    links=read_links(session)
    seen={(k,t,v):item['edge_fields'][t][v] for k,item in links.items() for t,vs in item['links'].items() for v in vs}
    if actual!=terms or seen!=edges:raise ValueError("Vocabulary nodes or source links differ from the committed vocabulary")
    return {'vocabulary_sha256':specification()[1],'topics':len(terms),'source_links':len(edges),'aliases':sum(len(x["aliases"]) for x in terms.values())}


def install_vocabulary(session,bundle):
    terms,edges=materialize(bundle)
    base=bundle['manifest']['bundle_sha256']
    def apply(tx):
        if not tx.run("MATCH (:CurriculumImport {project:$p,digest:$base}) RETURN 1 AS ok",p=PROJECT,base=base).single():
            raise ValueError("Install vocabulary only on the matching curriculum snapshot")
        for v in terms.values():
            tx.run("MERGE (n:CurriculumQueryTerm {project:$p,id:$id}) SET n=$properties",p=PROJECT,id=v['id'],properties=v).consume()
        # Reconcile only the project's authored vocabulary and its outgoing edges.
        tx.run("MATCH (v:CurriculumQueryTerm {project:$p}) WHERE NOT v.id IN $ids DETACH DELETE v",p=PROJECT,ids=list(terms)).consume()
        for key in terms:
            wanted=[typ+"|"+end for start,typ,end in edges if start==key]
            tx.run("MATCH (:CurriculumQueryTerm {project:$p,id:$id})-[e]->(n:CurriculumLiteral) WHERE NOT (type(e)+'|'+n.id IN $wanted) DELETE e",p=PROJECT,id=key,wanted=wanted).consume()
        for (key,typ,end),fields in edges.items():
            cypher="MATCH (v:CurriculumQueryTerm {project:$p,id:$id}),(n:CurriculumLiteral {id:$end}) MERGE (v)-[e:"+typ+"]->(n) SET e=$fields RETURN count(e) AS matches"
            if tx.run(cypher,p=PROJECT,id=key,end=end,fields=fields).single(strict=True)['matches']!=1:raise ValueError("Missing source target")
    session.execute_write(apply)
    return verify_vocabulary(session,bundle)
