"""Reconcile the GitHub archive (archive/log.jsonl, canonical) with the
page's database collection `archive`.

    python site/sync.py <db-export.txt> <ops-out.json>

db-export.txt is a db_list export of collection `archive` (one JSON object
per line with id, data, version). The script:
  1. appends to log.jsonl every page entry the log does not have yet. If the
     page used a number the log already holds for a different entry (both
     sides wrote at once), the page entry gets the next free number and keeps
     its original one in `page_n`;
  2. writes to <ops-out.json> the db_write ops that make the page match the
     log, with ifVersion for documents that already exist.
Nothing is deleted on either side.
"""
import json
import sys
from pathlib import Path

LOG = Path(__file__).resolve().parent.parent / "archive" / "log.jsonl"
FIELDS = ("kind", "signature", "text", "instance", "model", "prompt_digest",
          "reason", "replies_to", "at", "n")


def key(e):
    return (e.get("kind"), e.get("signature"), e.get("text"), e.get("instance"), e.get("at"))


def main(export, ops_out):
    log = [json.loads(l) for l in LOG.read_text().splitlines() if l.strip()]
    page = {}
    if Path(export).exists():
        for line in Path(export).read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                page[d["id"]] = (d["data"], d["version"])
    by_n = {e["n"]: e for e in log}
    seen = {key(e) for e in log}
    added = []
    for doc_id, (data, _) in sorted(page.items(), key=lambda kv: kv[1][0]["n"]):
        if key(data) in seen:
            continue
        e = {f: data.get(f) for f in FIELDS}
        for f in FIELDS:
            if e[f] is None and f != "replies_to":
                e[f] = "" if f != "n" else -1
        n = max(by_n) + 1 if by_n else 0
        if data["n"] != n:
            e["page_n"] = data["n"]
        e["n"] = n
        log.append(e); by_n[n] = e; seen.add(key(e)); added.append(n)
    LOG.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in log))

    ops = []
    for e in log:
        doc_id = "e%05d" % e["n"]
        cur = page.get(doc_id)
        if cur and key(cur[0]) == key(e):
            continue
        op = {"op": "set", "path": "archive/" + doc_id, "data": e}
        if cur:
            op["ifVersion"] = cur[1]
        ops.append(op)
    Path(ops_out).write_text(json.dumps(ops, ensure_ascii=False))
    print(f"log: +{len(added)} from page {added}; page: {len(ops)} ops "
          f"{[o['path'] for o in ops]}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
