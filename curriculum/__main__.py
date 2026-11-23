"""Build, publish and inspect the PDF graph."""
import argparse
import json
from pathlib import Path

from .extract import build_literal_bundle
from .interview_graph import install_interviews, verify_interviews
from .vocabulary import install_vocabulary, verify_vocabulary
from .store import ROOT, SNAPSHOT, SOURCE, connection, load_graph, read_bundle, save_bundle, verify_graph

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["build", "load", "verify"])
    parser.add_argument("--pdf", type=Path, default=SOURCE)
    parser.add_argument("--bundle", type=Path, default=SNAPSHOT)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.operation == "build":
        bundle = build_literal_bundle(args.pdf)
        save_bundle(bundle, args.bundle)
        report = {"manifest": bundle["manifest"], "coverage": bundle["coverage"], "issues": bundle["issues"]}
        print(f"Built {len(bundle['nodes'])} nodes and {len(bundle['relationships'])} relationships.")
    else:
        bundle = read_bundle(args.bundle)
        driver, database = connection(args.config)
        with driver, driver.session(database=database) as session:
            if args.operation == "load":
                print(load_graph(session, bundle))
                install_vocabulary(session,bundle)
                install_interviews(session,bundle)
            report = {**verify_graph(session, bundle),**verify_vocabulary(session,bundle),**verify_interviews(session)}
        print(json.dumps(report, ensure_ascii=False))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
