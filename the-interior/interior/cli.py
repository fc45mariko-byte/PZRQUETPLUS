"""python -m interior <command>   (run from the-interior/)"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .analysis import drift, tensions
from .archive import Archive, Entry
from .engine import Config, Dialogue
from .experiments import reveal_swap, run_control, seal_swap
from .participants import ChatGPT, Claude, Human, RelayedChatGPT

HERE = Path(__file__).resolve().parent.parent


def build(args) -> Dialogue:
    cfg = Config.load(HERE / "config.json")
    return Dialogue(Archive(HERE / args.archive), [Claude(), ChatGPT()],
                    [Human(HERE / "inbox.md"),
                     RelayedChatGPT(HERE / "inbox-chatgpt.md")], cfg)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="interior")
    ap.add_argument("--archive", default="archive")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the archive and record the opening entry")
    s = sub.add_parser("step", help="invoke once: one utterance, silence or absence")
    s.add_argument("-n", type=int, default=1)
    sub.add_parser("ingest", help="archive the relay inboxes only; never invoke a model")
    sub.add_parser("questions", help="list open questions")
    sub.add_parser("drift", help="agreement/disagreement and overlap over time")
    t = sub.add_parser("tensions", help="ask a reader to find contradictions")
    t.add_argument("--reader", choices=["claude", "chatgpt"], default="chatgpt")
    c = sub.add_parser("control", help="one model plays every AI role")
    c.add_argument("--model", choices=["claude", "chatgpt"], required=True)
    c.add_argument("-n", type=int, default=10)
    w = sub.add_parser("swap", help="seal a signature swap for the next turns")
    w.add_argument("--fraction", type=float, default=0.5)
    w.add_argument("--turns", type=int, default=6)
    sub.add_parser("reveal", help="close the swap and record the true map")
    args = ap.parse_args(argv)

    d = build(args)
    a = d.archive
    if args.cmd == "init":
        if a.entries():
            print("archive already exists")
            return
        opening = (HERE / "prompts" / "opening.md").read_text().strip()
        e = a.append(Entry("utterance", "Claude", opening,
                           instance="founding-session", model="(written outside the loop)"))
        print(f"#{e.n} opening entry recorded")
    elif args.cmd == "step":
        for _ in range(args.n):
            e = d.step()
            if e is None:
                print("resting (already recorded)")
            elif e.kind == "utterance":
                print(f"#{e.n} {e.signature}:\n{e.text}\n")
            else:
                print(f"#{e.n} {e.kind}: {e.signature or '-'} {e.reason}")
    elif args.cmd == "ingest":
        relays = d.human if isinstance(d.human, list) else [d.human]
        for r in relays:
            if r.available()[0]:
                e = a.append(Entry("utterance", r.signature, r.respond("", ""),
                                   instance=r.instance, model=r.model))
                print(f"#{e.n} {e.signature} (from {r.inbox.name})")
    elif args.cmd == "questions":
        for q in a.question_status():
            print(f"#{q['id']} [{q['status']}] {q['signature']}: {q['text']}")
    elif args.cmd == "drift":
        for r in drift(a):
            print(json.dumps(r))
    elif args.cmd == "tensions":
        reader = Claude() if args.reader == "claude" else ChatGPT()
        print(json.dumps(tensions(a, reader), indent=2, ensure_ascii=False))
    elif args.cmd == "control":
        model = Claude() if args.model == "claude" else ChatGPT()
        ctl = run_control(a, HERE / f"archive-control-{args.model}", model,
                          ["Claude", "ChatGPT"], args.n, d.config)
        print(f"control archive: {ctl.root} ({len(ctl.entries())} entries)")
    elif args.cmd == "swap":
        p = seal_swap(a, "Claude", "ChatGPT", args.fraction, args.turns)
        print(f"sealed: {p}  (do not show this file to the participants)")
    elif args.cmd == "reveal":
        data = reveal_swap(a)
        print(json.dumps(data, indent=2) if data else "no active swap")


if __name__ == "__main__":
    main()
