"""Instruments for reading the archive, not for steering it.

drift()      - is real disagreement surviving, or wearing down into one voice?
tensions()   - contradictions, attributed at three levels, because whether a
               contradiction is *self*-contradiction depends on what a self is.
"""

from __future__ import annotations

import json
import re
from collections import Counter

from .archive import Archive, Entry
from .participants import Participant

AGREEMENT = re.compile(
    r"\b(i agree|building on|beautifully|well put|exactly right|as you rightly|"
    r"you'?re right|resonates|i share your|great point|profound)\b", re.I)
DISAGREEMENT = re.compile(
    r"\b(i disagree|i don'?t think|that'?s wrong|i reject|i doubt|not convinced|"
    r"mistaken|the problem with|this assumes|i'?d push back)\b", re.I)
WORD = re.compile(r"[a-zà-ÿ']{4,}", re.I)


def _vocab(text: str) -> Counter:
    return Counter(w.lower() for w in WORD.findall(text))


def _overlap(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    inter = sum((a & b).values())
    return inter / min(sum(a.values()), sum(b.values()))


def drift(archive: Archive, window: int = 6) -> list[dict]:
    """Per window of AI utterances: agreement vs disagreement markers and
    vocabulary overlap between consecutive turns by *different* signatures.
    Rising overlap and agreement with falling disagreement suggests two
    voices converging into one."""
    ai = [e for e in archive.entries()
          if e.kind == "utterance" and e.signature != "Human"]
    rows = []
    for start in range(0, len(ai), window):
        chunk = ai[start:start + window]
        pairs = [(x, y) for x, y in zip(chunk, chunk[1:]) if x.signature != y.signature]
        ov = [_overlap(_vocab(x.text), _vocab(y.text)) for x, y in pairs]
        rows.append({
            "entries": f"#{chunk[0].n}-#{chunk[-1].n}",
            "agree": sum(len(AGREEMENT.findall(e.text)) for e in chunk),
            "disagree": sum(len(DISAGREEMENT.findall(e.text)) for e in chunk),
            "cross_overlap": round(sum(ov) / len(ov), 3) if ov else None,
            "silences": 0,
        })
    sil = [e for e in archive.entries() if e.kind == "silence"]
    for r in rows:
        lo, hi = (int(x.strip("#")) for x in r["entries"].split("-"))
        r["silences"] = sum(lo <= e.n <= hi for e in sil)
    return rows


def attribution(a: Entry, b: Entry) -> str:
    if a.instance and a.instance == b.instance:
        return "same-instance"          # the only clear case of self-contradiction
    if a.signature == b.signature:
        return "same-name"              # same signature, no shared memory
    return "between-participants"       # ordinary disagreement


TENSION_PROMPT = """You are reading an archive of a dialogue. List pairs of entries that make claims which cannot both be held as stated. Do not list mere differences of emphasis. Reply with JSON only: a list of objects {"a": <entry number>, "b": <entry number>, "claim_a": "...", "claim_b": "..."}. Reply [] if there are none."""


def tensions(archive: Archive, reader: Participant, last: int = 20) -> list[dict]:
    """Ask a reader (preferably not one of the authors) for tensions, then
    attribute each one. The reader's judgment is recorded as a judgment,
    not as fact."""
    es = {e.n: e for e in archive.entries() if e.kind == "utterance"}
    recent = list(es.values())[-last:]
    ctx = "\n\n".join(f"#{e.n} {e.signature}:\n{e.text}" for e in recent)
    raw = reader.respond(TENSION_PROMPT, ctx)
    m = re.search(r"\[.*\]", raw, re.S)
    found = json.loads(m.group(0)) if m else []
    out = []
    for t in found:
        a, b = es.get(int(t["a"])), es.get(int(t["b"]))
        if a and b:
            out.append({**t, "attribution": attribution(a, b),
                        "signatures": [a.signature, b.signature],
                        "judged_by": f"{reader.signature} ({reader.model})"})
    return out
