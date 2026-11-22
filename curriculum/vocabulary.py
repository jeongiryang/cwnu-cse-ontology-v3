"""Versioned query vocabulary over the immutable 19-page source graph."""
import hashlib
import json
from pathlib import Path

PATH=Path(__file__).resolve().parents[1]/"data/query-vocabulary.json"
PROJECT="cwnu-cse-ontology-v3"
RELATIONS={"CURRENT_RECOMMENDATION","HISTORICAL_RELEASE","ROADMAP_ENTRY","DEGREE_THRESHOLD","BALANCED_THRESHOLD"}


def linked_rules(knowledge,topic,relation):
    ids=knowledge.query_topics.get(topic,{}).get('links',{}).get(relation,[])
    return [knowledge.rule_by_id[ident] for ident in ids]


def specification():
    raw=PATH.read_bytes();spec=json.loads(raw)
    if spec["project"]!=PROJECT:raise ValueError("Vocabulary project mismatch")
    return spec,hashlib.sha256(raw).hexdigest()


def materialize(bundle):
    spec,sha=specification()
    props=[n['properties'] for n in bundle['nodes']]
    terms={};edges=set()
    for topic in spec['topics']:
        key=topic['id']
        terms[key]=dict(id=key,project=PROJECT,label=topic['label'],aliases=topic['aliases'],
                        alias_source=topic['alias_source'],vocabulary_sha256=sha,base_sha256=bundle['manifest']['bundle_sha256'])
        for rule in topic['links']:
            rel=rule['relation']
            if rel not in RELATIONS:raise ValueError("Unknown vocabulary relation")
            selected=[p for p in props if p.get('kind')==rule['kind'] and p['excerpt_page']==rule['page'] and (not rule.get('name') or p['name']==rule['name'])]
            if not selected:raise ValueError("Vocabulary rule has no PDF-grounded targets")
            edges.update((key,rel,p['id']) for p in selected)
    return terms,edges


def read_links(session):
    rows=session.run("""MATCH (v:CurriculumQueryTerm {project:$project})-[e]->(n:CurriculumLiteral)
        RETURN v.id AS topic, v.aliases AS aliases, type(e) AS relation, n.id AS target ORDER BY n.id""",project=PROJECT)
    topics={}
    for row in rows:
        obj=topics.setdefault(row['topic'],{'aliases':row['aliases'],'links':{}})
        obj['links'].setdefault(row['relation'],[]).append(row['target'])
    return topics


def verify_vocabulary(session,bundle):
    terms,edges=materialize(bundle)
    actual={r['p']['id']:r['p'] for r in session.run("MATCH (v:CurriculumQueryTerm {project:$p}) RETURN properties(v) AS p",p=PROJECT)}
    links=read_links(session)
    seen={(k,t,v) for k,item in links.items() for t,vs in item['links'].items() for v in vs}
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
        for key,typ,end in sorted(edges):
            cypher="MATCH (v:CurriculumQueryTerm {project:$p,id:$id}),(n:CurriculumLiteral {id:$end}) MERGE (v)-[e:"+typ+"]->(n) RETURN count(e) AS matches"
            if tx.run(cypher,p=PROJECT,id=key,end=end).single(strict=True)['matches']!=1:raise ValueError("Missing source target")
    session.execute_write(apply)
    return verify_vocabulary(session,bundle)
