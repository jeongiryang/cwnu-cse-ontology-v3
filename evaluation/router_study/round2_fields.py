"""Compare the previous and new adapters and the base head on the same unseen catalogue intents."""
import argparse
import hashlib
import json
from pathlib import Path

import torch
from safetensors.torch import load_file

from curriculum.field_labels import FIELDS, PROMPT_SHA
from lab.distilled.field_student import FieldStudent


def run(bank, base, old, new, out):
    rows = [r for r in json.loads(bank.read_bytes()) if r.get("source_id")]
    assert len(rows) == 132
    student = FieldStudent(base)
    measurements = {}
    for mode, asset in (("basic", None), ("previous", old), ("distilled", new)):
        if asset:
            metadata = json.loads((asset / "training.json").read_bytes())
            weight = asset / "columns.safetensors"
            assert hashlib.sha256(weight.read_bytes()).hexdigest() == metadata["adapter_sha256"]
            assert metadata["prompt_sha256"] == PROMPT_SHA
            assert all(hashlib.sha256((base / key).read_bytes()).hexdigest() == sha
                       for key, sha in metadata["base_weights"].items())
            state = load_file(str(weight))
            assert set(state) == set(student.trainable)
            with torch.no_grad():
                for name, value in state.items():
                    student.trainable[name].copy_(value)
        # Use the same single-request default decoding as the live sidecar.
        with torch.inference_mode():
            measures = []
            for row in rows:
                label, confidence = student.predict(row["question"], asset is not None)
                measures.append(dict(id=row["id"], expected=row["target"], label=label, confidence=confidence,
                                     correct=label == row["target"], fields=FIELDS[label]))
        measurements[mode] = measures
    with out.open("x", encoding="utf8") as f:
        json.dump(measurements, f, ensure_ascii=False, indent=2)
    print({k:sum(r["correct"] for r in v) for k,v in measurements.items()}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("bank", "base", "old", "new", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    run(args.bank, args.base, args.old, args.new, args.output)
