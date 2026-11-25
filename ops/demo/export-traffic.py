"""Export observed questions and replies from both private environment ledgers."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


def export(root, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    counts = {}
    with TemporaryDirectory(dir=destination.parent) as temporary:
        output = Path(temporary) / "traffic.sqlite3"
        with closing(sqlite3.connect(output)) as dst, dst:
            dst.execute("CREATE TABLE snapshot (environment TEXT PRIMARY KEY, utc TEXT, records INTEGER)")
            for environment in ("public", "development"):
                folder = root / environment
                uri = (folder / "traffic.sqlite3").resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=5)) as src, src:
                    schema = src.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='requests'").fetchone()[0]
                    if not counts:
                        dst.execute(schema)
                    for row in src.execute("SELECT * FROM requests"):
                        dst.execute("INSERT INTO requests VALUES (" + ",".join("?" for _ in row) + ")", row)
                for log in folder.glob("*.jsonl"):
                    # A recovered regular DB row may already be newer than a fallback checkpoint.
                    for line in log.read_bytes().splitlines():
                        row = json.loads(line)
                        if row["environment"] != environment:
                            raise ValueError("Unrelated fallback record")
                        existing = dst.execute("SELECT finished_utc FROM requests WHERE id=?",(row["id"],)).fetchone()
                        if existing and existing[0]:
                            continue
                        known = {c[1] for c in dst.execute("PRAGMA table_info(requests)")}
                        if not row.keys() <= known:
                            raise ValueError("Unknown record fields")
                        fields = ",".join(row)
                        values = ",".join("?" for _ in row)
                        updates = ",".join(f"{k}=excluded.{k}" for k in row if k != "id")
                        dst.execute(f"INSERT INTO requests ({fields}) VALUES ({values}) ON CONFLICT(id) DO UPDATE SET {updates}",
                                    tuple(row.values()))
                counts[environment] = dst.execute("SELECT count(*) FROM requests WHERE environment=?",(environment,)).fetchone()[0]
                dst.execute("INSERT INTO snapshot VALUES (?,?,?)",(environment, datetime.now(timezone.utc).isoformat(),counts[environment]))
            dst.execute("CREATE INDEX question_lookup ON requests(question,environment,received_utc)")
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Invalid traffic export")
        output.replace(destination)
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path);parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    print(json.dumps(export(args.root,args.destination)))
