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
  failure    - an invocation started but produced no valid result.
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

KINDS = ("utterance", "silence", "absence", "failure")
QUESTION_RE = re.compile(r"^\s*Q:\s*(.+)$", re.MULTILINE)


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

    def questions(self) -> list[str]:
        return QUESTION_RE.findall(self.text) if self.kind == "utterance" else []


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

    def open_questions(self) -> list[tuple[int, str, str]]:
        """Questions asked and not yet explicitly taken up.

        A question counts as taken up only when a later entry quotes its
        number as `re: #n`. Nobody is obliged to take one up.
        """
        es = self.entries()
        taken = {int(m) for e in es for m in re.findall(r"re:\s*#(\d+)", e.text)}
        return [(e.n, e.signature, q) for e in es if e.n not in taken
                for q in e.questions()]
