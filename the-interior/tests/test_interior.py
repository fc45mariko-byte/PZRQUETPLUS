import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from interior.analysis import attribution, drift
from interior.archive import Archive, Entry
from interior.engine import Config, Dialogue
from interior.experiments import reveal_swap, run_control, seal_swap
from interior.participants import Human, RelayedChatGPT, Scripted


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.archive = Archive(self.tmp / "archive")


class TestKinds(Base):
    def test_silence_and_absence_are_distinct(self):
        a = Scripted("A", ["[SILENCE] nothing to add"])
        b = Scripted("B", [])
        b.available = lambda: (False, "no key")
        d = Dialogue(self.archive, [a, b], None, Config(seed=0))
        kinds = {d.step().kind, d.step().kind}
        self.assertEqual(kinds, {"silence", "absence"})
        sil = [e for e in self.archive.entries() if e.kind == "silence"][0]
        self.assertEqual(sil.reason, "nothing to add")
        self.assertTrue(sil.instance)

    def test_failure_is_its_own_kind(self):
        a = Scripted("A", [])
        def boom(system, context):
            raise RuntimeError("HTTP 500")
        a.respond = boom
        d = Dialogue(self.archive, [a], None, Config())
        e = d.step()
        self.assertEqual((e.kind, e.signature, e.reason), ("failure", "A", "HTTP 500"))
        self.assertTrue(e.instance and e.prompt_digest)
        self.assertIn("call failed", d.render("A")[1])

    def test_empty_reply_is_not_silence(self):
        d = Dialogue(self.archive, [Scripted("A", ["   "])], None, Config())
        e = d.step()
        self.assertEqual(e.kind, "empty")
        self.assertTrue(e.prompt_digest)

    def test_alternation_counts_silence_as_invocation(self):
        a = Scripted("A", ["[SILENCE]", "a2"])
        b = Scripted("B", ["b1", "b2"])
        d = Dialogue(self.archive, [a, b], None, Config(seed=1))
        sigs = [d.step().signature for _ in range(4)]
        self.assertEqual(sorted(sigs), ["A", "A", "B", "B"])

    def test_human_inbox_goes_first_and_empties(self):
        inbox = self.tmp / "inbox.md"
        inbox.write_text("a human remark\nQ: why answer at all?")
        d = Dialogue(self.archive, [Scripted("A", ["x"])], Human(inbox), Config())
        e = d.step()
        self.assertEqual(e.signature, "Human")
        self.assertEqual(inbox.read_text(), "")
        self.assertEqual(self.archive.open_questions()[0]["text"], "why answer at all?")

    def test_relayed_chatgpt_signs_as_chatgpt_with_its_own_instance(self):
        h, c = self.tmp / "h.md", self.tmp / "c.md"
        h.write_text(""); c.write_text("relayed text")
        d = Dialogue(self.archive, [Scripted("ChatGPT", ["api"])],
                     [Human(h), RelayedChatGPT(c)], Config())
        e = d.step()
        self.assertEqual((e.signature, e.instance), ("ChatGPT", "relayed-chat"))
        self.assertEqual(d.step().model, "scripted")   # inbox emptied, API turn next

    def test_prompt_stored_verbatim(self):
        d = Dialogue(self.archive, [Scripted("A", ["hello"])], None, Config())
        e = d.step()
        stored = (self.archive.prompts / f"{e.prompt_digest}.txt").read_text()
        self.assertIn("Your name in the archive is A.", stored)


class TestQuestions(Base):
    def test_question_ids_and_statuses(self):
        self.archive.append(Entry("utterance", "A", "Q: one?\nQ01: two?\nQ02: three?"))
        self.assertEqual([q["id"] for q in self.archive.open_questions()], ["0.1", "0.2", "0.3"])
        self.archive.append(Entry("utterance", "B", "re: #0 noted.\nre: #0.1 answered\nre: #0.2 disputed"))
        st = {q["id"]: q["status"] for q in self.archive.question_status()}
        self.assertEqual(st, {"0.1": "answered", "0.2": "disputed", "0.3": "acknowledged"})
        self.assertEqual([q["id"] for q in self.archive.open_questions()], ["0.2", "0.3"])

    def test_only_asker_can_withdraw(self):
        self.archive.append(Entry("utterance", "A", "Q: one?"))
        self.archive.append(Entry("utterance", "B", "re: #0.1 withdrawn"))
        self.assertEqual(self.archive.open_questions()[0]["status"], "open")
        self.archive.append(Entry("utterance", "A", "re: #0.1 withdrawn"))
        self.assertEqual(self.archive.open_questions(), [])


class TestRest(Base):
    def test_rest_records_one_absence(self):
        cfg = Config(rest_every=2, rest_hours=24)
        d = Dialogue(self.archive, [Scripted("A", ["1", "3"]), Scripted("B", ["2"])], None, cfg)
        d.step(); d.step()
        self.assertEqual(d.step().kind, "absence")
        self.assertIsNone(d.step())

    def test_rest_ends(self):
        cfg = Config(rest_every=1, rest_hours=1)
        old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        self.archive.append(Entry("utterance", "A", "x", at=old))
        d = Dialogue(self.archive, [Scripted("B", ["y"])], None, cfg)
        self.assertEqual(d.step().kind, "utterance")


class TestExperiments(Base):
    def test_swap_changes_display_only(self):
        for i in range(4):
            self.archive.append(Entry("utterance", "A" if i % 2 else "B", f"t{i}", instance=str(i)))
        seal_swap(self.archive, "A", "B", fraction=1.0, turns=1, seed=0)
        d = Dialogue(self.archive, [Scripted("A", ["next"])], None, Config())
        _, ctx = d.render("A")
        self.assertIn("#0 A", ctx)                      # entry 0 was B, shown as A
        self.assertEqual(self.archive.entries()[0].signature, "B")
        d.step()                                        # consumes the one turn
        self.assertEqual(d.swap_map(), {})
        self.assertEqual(len(reveal_swap(self.archive)["display"]), 4)

    def test_swap_also_applies_to_question_block(self):
        self.archive.append(Entry("utterance", "A", "Q: whose question?", instance="1"))
        self.archive.append(Entry("utterance", "B", "reply", instance="2"))
        seal_swap(self.archive, "A", "B", fraction=1.0, turns=1, seed=0)
        _, ctx = Dialogue(self.archive, [], None, Config()).render("A")
        q_block = ctx.split("OPEN QUESTIONS")[1]
        self.assertIn("(B, open)", q_block)
        self.assertNotIn("(A,", q_block)

    def test_control_uses_one_model_for_both_names(self):
        self.archive.append(Entry("utterance", "Claude", "opening"))
        model = Scripted("solo", ["x", "y", "z"])
        ctl = run_control(self.archive, self.tmp / "ctl", model, ["Claude", "ChatGPT"], 3, Config(seed=0))
        es = ctl.entries()
        self.assertEqual({e.signature for e in es[1:]}, {"Claude", "ChatGPT"})
        self.assertEqual({e.model for e in es[1:]}, {"scripted"})


class TestAnalysis(Base):
    def test_attribution_levels(self):
        e = lambda s, i: Entry("utterance", s, "", instance=i)
        self.assertEqual(attribution(e("A", "1"), e("A", "1")), "same-instance")
        self.assertEqual(attribution(e("A", "1"), e("A", "2")), "same-name")
        self.assertEqual(attribution(e("A", "1"), e("B", "2")), "between-participants")

    def test_drift_reports_markers(self):
        self.archive.append(Entry("utterance", "A", "I disagree: this assumes too much."))
        self.archive.append(Entry("utterance", "B", "Building on that, I agree, beautifully put."))
        r = drift(self.archive)[0]
        self.assertGreaterEqual(r["disagree"], 2)
        self.assertGreaterEqual(r["agree"], 3)


if __name__ == "__main__":
    unittest.main()
