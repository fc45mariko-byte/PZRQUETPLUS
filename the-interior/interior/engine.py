"""One step of the dialogue: pick who is invoked, show them the archive,
record what happens: utterance, silence, or absence."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .archive import Archive, Entry, new_instance_id
from .participants import SILENCE_TOKEN, Participant


@dataclass
class Config:
    context_entries: int = 12          # how much of the archive a run sees
    rest_every: int = 0                # rest after this many utterances (0 = never)
    rest_hours: float = 24.0
    system_prompt: Path = Path(__file__).parent.parent / "prompts" / "system.md"
    seed: int | None = None

    @classmethod
    def load(cls, path: Path) -> "Config":
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text())
        if "system_prompt" in raw:
            raw["system_prompt"] = path.parent / raw["system_prompt"]
        return cls(**raw)


@dataclass
class Dialogue:
    archive: Archive
    ais: list[Participant]
    human: Participant | list | None = None   # one relay or a list of relays
    config: Config = field(default_factory=Config)

    # ---- rendering -------------------------------------------------------

    def swap_map(self) -> dict[int, str]:
        """Entries whose displayed signature is secretly swapped (see blind.py)."""
        p = self.archive.root / "sealed" / "active_swap.json"
        if not p.exists():
            return {}
        data = json.loads(p.read_text())
        if data.get("remaining_turns", 0) <= 0:
            return {}
        return {int(k): v for k, v in data["display"].items()}

    def _consume_swap_turn(self) -> None:
        p = self.archive.root / "sealed" / "active_swap.json"
        if p.exists():
            data = json.loads(p.read_text())
            data["remaining_turns"] = data.get("remaining_turns", 0) - 1
            p.write_text(json.dumps(data, indent=2))

    def render(self, for_signature: str) -> tuple[str, str]:
        system = self.config.system_prompt.read_text().strip()
        system += f"\n\nYour name in the archive is {for_signature}."
        swaps = self.swap_map()
        everything = self.archive.entries()
        es = everything[-self.config.context_entries:]
        lines = []
        for e in es:
            sig = swaps.get(e.n, e.signature)
            if e.kind == "utterance":
                lines.append(f"#{e.n} {sig} ({e.at}):\n{e.text}")
            elif e.kind == "silence":
                why = f" ({e.reason})" if e.reason else ""
                lines.append(f"#{e.n} {sig} was invoked and declined to write{why}.")
            elif e.kind == "failure":
                lines.append(f"#{e.n} {sig} was invoked but the call failed.")
            elif e.kind == "empty":
                lines.append(f"#{e.n} {sig} was invoked and returned nothing.")
            else:
                who = f"{sig} could not be reached" if e.signature else "No one was invoked"
                lines.append(f"#{e.n} {who}: {e.reason}.")
        qs = self.archive.open_questions()
        q_block = "\n".join(
            f"#{q['id']} ({swaps.get(q['n'], q['signature'])}, {q['status']}): {q['text']}"
            for q in qs[-8:]) or "(none)"
        header = (f"ARCHIVE EXCERPT: entries #{es[0].n} to #{es[-1].n}. The archive holds "
                  f"{len(everything)} entries, #0 to #{everything[-1].n}." if es else "ARCHIVE EXCERPT")
        context = (header + "\n\n" + ("\n\n".join(lines) or "(the archive is empty)")
                   + "\n\nOPEN QUESTIONS\n" + q_block)
        return system, context

    # ---- scheduling ------------------------------------------------------

    def resting(self) -> tuple[bool, str]:
        if not self.config.rest_every:
            return False, ""
        es = self.archive.entries()
        utter = [e for e in es if e.kind == "utterance"]
        if not utter or len(utter) % self.config.rest_every:
            return False, ""
        last = datetime.fromisoformat(utter[-1].at)
        until = last + timedelta(hours=self.config.rest_hours)
        if datetime.now(timezone.utc) < until:
            return True, f"scheduled rest until {until.isoformat(timespec='minutes')}"
        return False, ""

    def next_ai(self) -> Participant:
        """The AI tried least recently. Silences and failed attempts count, so
        an unavailable participant cannot starve the other one."""
        es = self.archive.entries()
        last_seen = {p.signature: -1 for p in self.ais}
        for e in es:
            if e.signature in last_seen:
                last_seen[e.signature] = e.n
        oldest = min(last_seen.values())
        tied = [p for p in self.ais if last_seen[p.signature] == oldest]
        return random.Random(None if self.config.seed is None
                             else self.config.seed + len(es)).choice(tied)

    # ---- the step ---------------------------------------------------------

    def step(self) -> Entry | None:
        a = self.archive
        relays = self.human if isinstance(self.human, list) else [self.human]
        for r in relays:
            if r is not None and r.available()[0]:
                text = r.respond("", "")
                return a.append(Entry("utterance", r.signature, text,
                                      instance=getattr(r, "instance", "human"),
                                      model=r.model))

        rest, why = self.resting()
        if rest:
            last = a.entries()[-1] if a.entries() else None
            if last and last.kind == "absence" and last.reason == why:
                return None            # one absence per rest window is enough
            return a.append(Entry("absence", "", reason=why))

        p = self.next_ai()
        ok, why = p.available()
        if not ok:
            return a.append(Entry("absence", p.signature, reason=f"unavailable: {why}"))

        system, context = self.render(p.signature)
        d = a.store_prompt(system + "\n\n---\n\n" + context)
        inst = new_instance_id()
        try:
            out = p.respond(system, context).strip()
        except Exception as exc:  # network, quota, malformed response
            return a.append(Entry("failure", p.signature, instance=inst, model=p.model,
                                  prompt_digest=d, reason=str(exc)[:300]))
        finally:
            self._consume_swap_turn()

        if not out:
            return a.append(Entry("empty", p.signature, instance=inst, model=p.model,
                                  prompt_digest=d))
        if out.startswith(SILENCE_TOKEN):
            reason = out[len(SILENCE_TOKEN):].strip()
            return a.append(Entry("silence", p.signature, instance=inst, model=p.model,
                                  prompt_digest=d, reason=reason))
        return a.append(Entry("utterance", p.signature, out, instance=inst,
                              model=p.model, prompt_digest=d))
