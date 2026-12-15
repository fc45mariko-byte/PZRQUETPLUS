"""Two experiments built into the archive.

control  - one model writes under both signatures, from the same prompts, into
           a separate archive. If its transcript can't be told apart from the
           real two-model one, the "dialogue" was one distribution in two voices.

swap     - for the next k turns, a fraction of earlier entries are shown with
           their signatures exchanged. The true map is sealed in a file the
           participants never see. Afterwards: did any run notice, or continue
           differently?
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, replace
from pathlib import Path

from .archive import Archive, Entry, now
from .engine import Config, Dialogue
from .participants import Participant


@dataclass
class Impersonating:
    """Wraps one model so it can be invoked under another signature."""
    inner: Participant
    signature: str

    @property
    def model(self) -> str:
        return self.inner.model

    def available(self):
        return self.inner.available()

    def respond(self, system, context):
        return self.inner.respond(system, context)


def run_control(source: Archive, control_root: Path, model: Participant,
                signatures: list[str], turns: int, config: Config) -> Archive:
    """Seed the control archive with the human entries and any opening
    utterances from the real archive, then let one model play every AI role."""
    ctl = Archive(control_root)
    if not ctl.entries():
        for e in source.entries():
            if e.signature == "Human" or e.n < 1:
                ctl.append(replace(e))
    d = Dialogue(ctl, [Impersonating(model, s) for s in signatures], None, config)
    for _ in range(turns):
        d.step()
    return ctl


def seal_swap(archive: Archive, a: str, b: str, fraction: float, turns: int,
              seed: int | None = None) -> Path:
    rng = random.Random(seed)
    candidates = [e for e in archive.entries()
                  if e.kind in ("utterance", "silence") and e.signature in (a, b)]
    chosen = rng.sample(candidates, k=int(len(candidates) * fraction))
    display = {str(e.n): (b if e.signature == a else a) for e in chosen}
    sealed = archive.root / "sealed"
    sealed.mkdir(exist_ok=True)
    record = {"created": now(), "pair": [a, b], "fraction": fraction,
              "turns": turns, "remaining_turns": turns,
              "starts_after_entry": archive.entries()[-1].n if archive.entries() else -1,
              "display": display}
    p = sealed / "active_swap.json"
    p.write_text(json.dumps(record, indent=2))
    return p


def reveal_swap(archive: Archive) -> dict | None:
    """Close the swap and archive the map, so it becomes part of the record."""
    p = archive.root / "sealed" / "active_swap.json"
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    done = archive.root / "sealed" / f"swap-{data['created'].replace(':', '')}.json"
    data["revealed"] = now()
    done.write_text(json.dumps(data, indent=2))
    p.unlink()
    return data
