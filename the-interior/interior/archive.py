"""The archive: the only thing in The Interior that actually persists.

Neither AI participant remembers anything between runs. Every entry records
which *instance* wrote it (a fresh id per invocation) separately from the
*name* it signs with, so the question "is this mine?" stays open instead of
being settled by the data model.

Four kinds of entry are kept distinct:

  utterance  - a participant was invoked and spoke.
  silence    - a participant was invoked, could have spoken, and declined.
               It is recorded as "declined": whether it was *chosen* is left open.
  absence    - no computation was started: scheduled rest (no signature),
               or the named participant had no key configured.
  failure    - an invocation started but the call failed (keeps its
               instance and prompt, so provenance is not lost).
  empty      - the call succeeded and returned nothing: not an abstention,
               since no [SILENCE] was emitted.
  None of these is silence; they are recorded so they are never confused
  when the archive is read later.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

KINDS = ("utterance", "silence", "absence", "failure", "empty")
QUESTION_RE = re.compile(r"^\s*Q\d*:\s*(.+)$", re.MULTILINE)
# `re: #4.2 disputed` sets one question's status; `re: #4` acknowledges all of #4's.
MARKER_RE = re.compile(
    r"re:\s*#(\d+)(?:\.(\d+))?(?:\s+(acknowledged|answered|disputed|withdrawn))?", re.I)
STATUSES = ("open", "acknowledged", "answered", "disputed", "withdrawn")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_instance_id() -> str:
    return uuid.uuid4().hex[:12]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Entry:
    kind: str
    signature: str                 # the name the entry is signed with
    text: str = ""
    instance: str = ""             # who actually ran; empty for absence
    model: str = ""
    prompt_digest: str = ""        # hash of the full prompt: the mediation
    reason: str = ""               # for silence/absence
    replies_to: int | None = None
    at: str = field(default_factory=now)
    n: int = -1                    # assigned on append

    def questions(self) -> list[tuple[str, str]]:
        """Stable ids: the k-th question of entry n is `n.k`."""
        if self.kind != "utterance":
            return []
        return [(f"{self.n}.{k}", q) for k, q in enumerate(QUESTION_RE.findall(self.text), 1)]


class Archive:
    """Append-only JSONL log plus a store of the exact prompts used."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.log = self.root / "log.jsonl"
        self.prompts = self.root / "prompts"
        self.root.mkdir(parents=True, exist_ok=True)
        self.prompts.mkdir(exist_ok=True)
        self.log.touch(exist_ok=True)

    def entries(self) -> list[Entry]:
        out = []
        for line in self.log.read_text().splitlines():
            if line.strip():
                out.append(Entry(**json.loads(line)))
        return out

    def append(self, entry: Entry) -> Entry:
        if entry.kind not in KINDS:
            raise ValueError(f"unknown kind {entry.kind!r}")
        entry.n = len(self.entries())
        with self.log.open("a") as f:
            f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        return entry

    def store_prompt(self, prompt: str) -> str:
        """Keep every prompt verbatim: the prompt is a participant too."""
        d = digest(prompt)
        p = self.prompts / f"{d}.txt"
        if not p.exists():
            p.write_text(prompt)
        return d

    def question_status(self) -> list[dict]:
        """Every question with its latest declared status.

        Statuses are declared by participants in their own text, never
        inferred by a reader model. Only the asking signature can withdraw.
        """
        es = self.entries()
        qs = {qid: {"id": qid, "n": e.n, "signature": e.signature, "text": q,
                    "status": "open", "by": []}
              for e in es for qid, q in e.questions()}
        for e in es:
            if e.kind != "utterance":
                continue
            for n, k, status in MARKER_RE.findall(e.text):
                status = (status or "acknowledged").lower()
                targets = [f"{n}.{k}"] if k else [q for q in qs if q.split(".")[0] == n]
                for qid in targets:
                    q = qs.get(qid)
                    if not q or q["n"] >= e.n:
                        continue
                    if status == "withdrawn" and e.signature != q["signature"]:
                        continue
                    q["status"] = status
                    q["by"].append(f"#{e.n} {e.signature}: {status}")
        return list(qs.values())

    def open_questions(self) -> list[dict]:
        """Questions not declared answered or withdrawn. Nobody must answer."""
        return [q for q in self.question_status()
                if q["status"] not in ("answered", "withdrawn")]
