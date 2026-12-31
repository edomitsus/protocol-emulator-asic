#!/usr/bin/env python3
"""Merge the SRAM overlay into the CI config, keeping order and "//" comments.

  merge_sram_config.py [src/config.json] [src/sram/config_sram.json] > src/sram/config_merged.preview.json

The CI build (tt-gds-action -> tt_tool --harden) reads only src/config.json
(tt-support-tools project.py:489-492), so the SRAM variant becomes the CI build
by replacing src/config.json with this output and swapping zs_pmem.v for
zs_pmem_sram.v in info.yaml source_files.

Rules: a key present in both files keeps its place in the base and takes the
overlay value (a "//" note is added next to it if it sits below the template's
"DO NOT CHANGE" line). Every other overlay key, with the "//" comments in
front of it, is inserted just above that line. Both files repeat the "//"
key, so they are read as ordered pairs, not dicts.
"""
import json
import sys

MARKER = "DO NOT CHANGE ANYTHING BELOW"


def pairs(path):
    return json.load(open(path), object_pairs_hook=lambda p: p)


def dump_value(v, indent):
    if isinstance(v, list) and all(isinstance(x, tuple) and len(x) == 2 for x in v) and v:
        # nested object read as pairs
        pad = " " * (indent + 2)
        items = [f'{pad}{json.dumps(k)}: {dump_value(x, indent + 2)}' for k, x in v]
        return "{\n" + ",\n".join(items) + "\n" + " " * indent + "}"
    return json.dumps(to_plain(v))


def to_plain(v):
    if isinstance(v, list) and v and all(isinstance(x, tuple) and len(x) == 2 for x in v):
        return {k: to_plain(x) for k, x in v}
    if isinstance(v, list):
        return [to_plain(x) for x in v]
    return v


def main():
    base_path = sys.argv[1] if len(sys.argv) > 1 else "src/config.json"
    over_path = sys.argv[2] if len(sys.argv) > 2 else "src/sram/config_sram.json"
    base, over = pairs(base_path), pairs(over_path)
    marker = next(i for i, (k, v) in enumerate(base) if k == "//" and MARKER in str(v))
    base_keys = {k: i for i, (k, _) in enumerate(base) if k != "//"}

    replaced, inserted, pending = {}, [], []
    for k, v in over:
        if k == "//":
            pending.append((k, v))
            continue
        if k in base_keys:
            replaced[k] = v
            pending = []  # the overlay's comment for a replaced key would be out of place
        else:
            inserted.extend(pending + [(k, v)])
            pending = []
    inserted.extend(pending)

    out = []
    for i, (k, v) in enumerate(base):
        if i == marker:
            out.append(("//", f"--- SRAM program-memory build: merged from {over_path} by tools/merge_sram_config.py ---"))
            out.extend(inserted)
            out.append(("//", "--- end of SRAM build keys ---"))
        if k in replaced:
            if i > marker:
                out.append(("//", f"SRAM build: {k} changed from {json.dumps(to_plain(v))} to {json.dumps(to_plain(replaced[k]))} (see {over_path})"))
            out.append((k, replaced[k]))
        else:
            out.append((k, v))

    lines = [f'  {json.dumps(k)}: {dump_value(v, 2)}' for k, v in out]
    sys.stdout.write("{\n" + ",\n".join(lines) + "\n}\n")


if __name__ == "__main__":
    main()
