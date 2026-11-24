"""Load a reproducible curriculum snapshot and verify the committed graph over Bolt."""
from __future__ import annotations

from collections import defaultdict
import gzip
import json
import os
from pathlib import Path
import re

from neo4j import GraphDatabase

from .extract import ORIGINAL_SHA256, PDF_SHA256, validate_literal_bundle

IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "data" / "curriculum.json.gz"
SOURCE = ROOT / "sources" / "curriculum-2026.pdf"
MARKER = "cwnu-cse-ontology-v3"


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def save_bundle(bundle, path=SNAPSHOT):
    path.parent.mkdir(parents=True, exist_ok=True)
    # An atomic replacement also leaves an existing snapshot readable during rebuilds.
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as item:
        temporary = Path(item.name)
        with gzip.GzipFile(filename="", fileobj=item, mode="wb", mtime=0) as stream:
            stream.write(json_bytes(bundle))
    temporary.replace(path)


def read_bundle(path=SNAPSHOT):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def connection(config=None):
    values = {}
    filename = config or os.environ.get("V3_NEO4J_CONFIG")
    if filename:
        values = json.loads(Path(filename).read_text(encoding="utf-8-sig"))
    url = values.get("uri") or os.environ.get("NEO4J_URI", "bolt://127.0.0.1:19787")
    username = values.get("username") or os.environ.get("NEO4J_USER", "neo4j")
    password = values.get("password") or os.environ["NEO4J_PASSWORD"]
    database = values.get("database") or os.environ.get("NEO4J_DATABASE", "neo4j")
    return GraphDatabase.driver(url, auth=(username, password), connection_timeout=8), database


def neo_properties(raw):
    result = {}
    for key, value in raw.items():
        if value is None:
            continue
        if isinstance(value, dict) or isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
            result[key + "_json"] = json_bytes(value).decode("utf-8")
        else:
            result[key] = value
    return result


def grouped(items, key):
    groups = defaultdict(list)
    for row in items:
        groups[key(row)].append(row)
    return groups.items()


def batches(rows, size=400):
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def _import(tx, bundle):
    digest = bundle["manifest"]["bundle_sha256"]
    marker = tx.run(
        "MERGE (s:CurriculumImport {project: $project}) SET s.project=$project RETURN s.digest AS digest",
        project=MARKER,
    ).single(strict=True)["digest"]
    if marker == digest:
        return "existing"
    if marker is not None or tx.run("MATCH (n) WHERE NOT n:CurriculumImport RETURN n LIMIT 1").peek():
        raise ValueError("An empty, dedicated database or the identical V3 snapshot is required.")
    for labels, rows in grouped(bundle["nodes"], lambda n: tuple(n["labels"])):
        if not all(IDENTIFIER.fullmatch(label) for label in labels):
            raise ValueError("Invalid label")
        query = "UNWIND $rows AS row CREATE (n:" + ":".join(labels) + ") SET n = row"
        for batch in batches(rows):
            tx.run(query, rows=[neo_properties(n["properties"]) for n in batch]).consume()
    for kind, rows in grouped(bundle["relationships"], lambda edge: edge["type"]):
        if not IDENTIFIER.fullmatch(kind):
            raise ValueError("Invalid relationship type")
        query = ("UNWIND $rows AS row MATCH (a:CurriculumLiteral {id:row.start}),"
                 "(b:CurriculumLiteral {id:row.end}) CREATE (a)-[r:" + kind + "]->(b) SET r = row.props RETURN count(r) AS n")
        for batch in batches(rows):
            values = [{"start": e["start"], "end": e["end"], "props": {**neo_properties(e["properties"]), "id": e["id"]}} for e in batch]
            if tx.run(query, rows=values).single(strict=True)["n"] != len(values):
                raise ValueError("Missing relationship endpoints")
    tx.run("MATCH (s:CurriculumImport {project:$project}) SET s.digest=$digest, s.pdf=$pdf",
           project=MARKER, digest=digest, pdf=PDF_SHA256).consume()
    return "created"


def load_graph(session, bundle):
    validate_literal_bundle(bundle)
    # Refuse unrelated databases before making any schema changes.
    foreign = session.run("""MATCH (n) WHERE NOT n:CurriculumImport AND NOT n:CurriculumLiteral AND NOT (n:University2026 AND n.edition=$u)
        AND NOT ((n:CurriculumQueryTerm OR n:CurriculumInterviewPolicy OR n:CurriculumInterviewReference) AND n.project=$p) RETURN 1 LIMIT 1""",p=MARKER,u=ORIGINAL_SHA256).peek()
    has_data = session.run("MATCH (n) RETURN n LIMIT 1").peek()
    matching = session.run("MATCH (s:CurriculumImport {project:$p,digest:$d}) RETURN s LIMIT 1",
                           p=MARKER, d=bundle["manifest"]["bundle_sha256"]).peek()
    if foreign or has_data and not matching:
        raise ValueError("Target is occupied by a different graph")
    session.run("CREATE CONSTRAINT v3_source_identity IF NOT EXISTS FOR (n:CurriculumLiteral) REQUIRE n.id IS UNIQUE").consume()
    session.run("CREATE CONSTRAINT v3_project_identity IF NOT EXISTS FOR (n:CurriculumImport) REQUIRE n.project IS UNIQUE").consume()
    return session.execute_write(_import, bundle)


def verify_graph(session, bundle):
    """Compare all node labels, properties, edges and endpoint IDs to the snapshot."""
    expected_nodes = {n["id"]: (set(n["labels"]), neo_properties(n["properties"])) for n in bundle["nodes"]}
    expected_edges = {e["id"]: (e["start"], e["type"], e["end"], {**neo_properties(e["properties"]), "id": e["id"]}) for e in bundle["relationships"]}
    node_count, edge_count = len(expected_nodes), len(expected_edges)
    with session.begin_transaction() as tx:
        marker = tx.run("MATCH (s:CurriculumImport) RETURN s.project AS project,s.pdf AS pdf,s.digest AS digest").single(strict=True)
        if (marker["project"], marker["pdf"], marker["digest"]) != (MARKER, PDF_SHA256, bundle["manifest"]["bundle_sha256"]):
            raise ValueError("Loaded snapshot identity mismatch")
        for row in tx.run("""MATCH (n) WHERE NOT n:CurriculumImport AND NOT (n:University2026 AND n.edition=$u) AND NOT ((n:CurriculumQueryTerm OR n:CurriculumInterviewPolicy OR n:CurriculumInterviewReference) AND n.project=$p)
                           RETURN n.id AS id, labels(n) AS labels, properties(n) AS props""",p=MARKER,u=ORIGINAL_SHA256):
            if expected_nodes.pop(row["id"], None) != (set(row["labels"]), row["props"]):
                raise ValueError(f"Node mismatch {row['id']}")
        for row in tx.run("""MATCH (a)-[r]->(b) WHERE NOT (a:University2026 AND a.edition=$u AND b:University2026 AND b.edition=$u)
                          AND NOT (a:SourcePage AND type(r)='EXCERPT_OF' AND b:UniversityPage AND b.edition=$u)
                          AND NOT (a:CurriculumQueryTerm AND a.project=$p AND b:CurriculumLiteral)
                          AND NOT (a:CurriculumInterviewPolicy AND a.project=$p AND b:CurriculumInterviewReference
                                   AND b.project=$p AND type(r)='SUPPORTED_BY_INTERVIEW')
                          RETURN r.id AS id, a.id AS a, type(r) AS t,b.id AS b, properties(r) AS props""",p=MARKER,u=ORIGINAL_SHA256):
            if expected_edges.pop(row["id"], None) != (row["a"], row["t"], row["b"], row["props"]):
                raise ValueError(f"Relationship mismatch {row['id']}")
    if expected_nodes or expected_edges:
        raise ValueError("Snapshot rows missing from database")
    return {"pdf_sha256": PDF_SHA256, "bundle_sha256": marker["digest"], "nodes_verified": node_count,
            "relationships_verified": edge_count, "import_markers": 1}
