#!/usr/bin/env python3
"""Check an intent file against wic2005-intent.yang, with yanglint, before anything touches the network.

    python3 validate.py intent.yaml                     # exit 0 if valid, 1 if not
    python3 validate.py intent.yaml --emit-json x.json  # also write the JSON that was checked

The RULES live in your YANG module, not here. This script only translates intent.yaml into the
JSON encoding of your model (RFC 7951) and asks yanglint. Keep it that way: a rule checked in
Python instead of YANG doesn't count.

Week 8 assignment starter: finish to_json(). Run it in the yanglab container (pip install pyyaml).
"""
import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

HERE = pathlib.Path(__file__).resolve().parent
MODULE = HERE / "wic2005-intent.yang"


def to_json(intent):
    """intent.yaml's structure -> RFC 7951 JSON for wic2005-intent.yang.

    Values are copied across exactly as they are, even wrong ones: a VLAN 4095 in the YAML reaches
    yanglint as 4095, so the YANG model is what rejects it. Nothing is checked or defaulted here.
    A key that is missing in the YAML is left out of the JSON, so the model can complain about it.
    """
    out = {}
    if "student_id_last4" in intent:
        out["wic2005-intent:student-id-last4"] = intent["student_id_last4"]

    if intent.get("vlans") is not None:
        out["wic2005-intent:vlans"] = {"vlan": [_copy(v, ("id", "name")) for v in intent["vlans"]]}

    if intent.get("acl") is not None:
        out["wic2005-intent:acl"] = {
            "entry": [_copy(e, ("description", "action", "src", "dst", "protocol", "port"))
                      for e in intent["acl"]]
        }
    return out


def _copy(item, keys):
    """The listed keys of one YAML mapping, only those that are present, values untouched."""
    if not isinstance(item, dict):
        return item  # not a mapping: pass it on, yanglint will reject it
    return {k: item[k] for k in keys if k in item}


def validate(path, emit=None):
    """(ok, message). Writes the JSON to `emit` first, valid or not, when asked to."""
    try:
        intent = yaml.safe_load(pathlib.Path(path).read_text()) or {}
    except (OSError, yaml.YAMLError) as e:
        return False, f"can't read {path}: {e}"
    if not isinstance(intent, dict):
        return False, f"{path} isn't a YAML mapping"
    data = json.dumps(to_json(intent), indent=2)
    if emit:
        pathlib.Path(emit).write_text(data + "\n")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(data)
    try:
        p = subprocess.run(["yanglint", "-t", "config", str(MODULE), f.name], capture_output=True, text=True)
    finally:
        pathlib.Path(f.name).unlink()
    lines = [line for line in (p.stdout + p.stderr).splitlines() if not line.startswith("YANGLINT[E]")]
    return p.returncode == 0, "\n".join(lines).strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("intent")
    ap.add_argument("--emit-json", metavar="FILE")
    a = ap.parse_args()
    ok, msg = validate(a.intent, a.emit_json)
    if ok:
        print(f"VALID: {a.intent} matches {MODULE.name}")
        return 0
    print(f"INVALID: {a.intent}")
    print(msg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
