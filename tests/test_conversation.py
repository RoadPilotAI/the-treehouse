"""Acceptance scenarios for the shared conversation, using scripted providers only (no API calls)."""
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from common_room import CommonRoom
from coordinator import addressed, next_speaker
from treehouse import Context, LiveAdapter, Reply, Room, RoomError, parse_pass

PASS = '{"pass": true}'


class Script:
    """Scripted stand-in for both providers. Each participant id consumes its own list of replies.

    A step may be a string, an exception to raise, or a callable(ctx) returning a string.
    An exhausted list passes.
    """
    def __init__(self, **steps):
        self.steps = {k: list(v) for k, v in steps.items()}
        self.calls = []

    def live(self, speaker, *, key, model, provider):
        script = self

        class Adapter:
            def generate(self, ctx):
                script.calls.append(ctx)
                queue = script.steps.get(speaker, [])
                step = queue.pop(0) if queue else PASS
                if callable(step):
                    step = step(ctx)
                if isinstance(step, BaseException):
                    raise step
                return Reply(step, model, "scripted")
        return Adapter()

    @property
    def speakers(self):
        return [c.speaker for c in self.calls]


class Vault:
    available = True

    def __init__(self):
        self.values = {}

    def load(self, name):
        return self.values.get(name)

    def save(self, name, key, model):
        self.values[name] = (key, model)

    def delete(self, name):
        self.values.pop(name, None)


def settle(app):
    end = time.monotonic() + 5
    while app.coordinator.running:
        if time.monotonic() > end:
            raise AssertionError("conversation did not settle")
        time.sleep(.01)


class Base(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "room.sqlite3"
        self.vault = Vault()
        self.releases = []

    def tearDown(self):
        for event in self.releases:
            event.set()
        time.sleep(.05)
        self.env.stop()
        self.tmp.cleanup()

    def open(self, script, connect=("gem", "gpt"), **kwargs):
        app = CommonRoom(self.path, live_factory=script.live, store=self.vault, **kwargs)
        for pid in connect:
            app.action({"action": "configure", "speaker": pid, "key": "key-" + pid,
                        "model": "model-" + pid, "remember": True})
        return app

    def send(self, app, text, wait=True, **extra):
        app.action({"action": "send", "text": text, "mode": "live", "confirm_live": True, **extra})
        if wait:
            settle(app)

    def said(self, app):
        return [(m["speaker"], m["text"]) for m in app.state()["messages"]]

    def rows(self, sql):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def blocker(self, reply):
        started, release = threading.Event(), threading.Event()
        self.releases.append(release)

        def step(ctx):
            started.set()
            release.wait(5)
            return reply
        return step, started, release


class Scenarios(Base):
    def test_01_general_question_both_contribute_with_latest_transcript(self):
        script = Script(gem=["Tea."], gpt=["Coffee."])
        app = self.open(script)
        self.send(app, "What should we drink?")
        self.assertEqual(self.said(app), [("human", "What should we drink?"), ("gem", "Tea."), ("gpt", "Coffee.")])
        self.assertIn("Tea.", script.calls[1].payload())

    def test_02_one_participant_challenges_another_without_the_human(self):
        script = Script(gem=["It is safe.", "Fair point."], gpt=["Chipmunk, I disagree: untested."])
        app = self.open(script)
        self.send(app, "Is it safe?")
        self.assertEqual([s for s, _ in self.said(app)], ["human", "gem", "gpt", "gem"])
        self.assertEqual(app.state()["cycle"]["outcome"], "passed")

    def test_03_direct_address_goes_first_and_others_may_still_join(self):
        script = Script(gpt=["Yes?"], gem=["One thing to add."])
        app = self.open(script)
        self.send(app, "Grey Squirrel, what do you think?")
        self.assertEqual(script.speakers[:2], ["gpt", "gem"])
        self.assertEqual([s for s, _ in self.said(app)], ["human", "gpt", "gem"])

    def test_04_one_responds_while_the_other_passes(self):
        script = Script(gem=["Only me."], gpt=[PASS])
        app = self.open(script)
        self.send(app, "Anyone?")
        self.assertEqual(self.said(app), [("human", "Anyone?"), ("gem", "Only me.")])
        self.assertEqual(script.speakers, ["gem", "gpt"])

    def test_05_all_pass_and_the_conversation_ends(self):
        script = Script()
        app = self.open(script)
        self.send(app, "Nothing to see.")
        self.assertEqual(len(self.said(app)), 1)
        self.assertEqual(script.speakers, ["gem", "gpt"])
        self.assertEqual(app.state()["cycle"]["outcome"], "passed")
        self.assertEqual(self.rows("SELECT kind FROM events"), [("pass",), ("pass",)])
        self.assertNotIn("pass", json.dumps(app.state()["messages"]))

    def test_06_human_interrupts_and_the_stale_reply_is_dropped(self):
        step, started, release = self.blocker("STALE")
        script = Script(gem=[step, "Answering the new one."])
        app = self.open(script)
        self.send(app, "First", wait=False)
        self.assertTrue(started.wait(2))
        self.send(app, "Chipmunk, second")
        release.set()
        time.sleep(.1)
        self.assertEqual(self.said(app), [("human", "First"), ("human", "Chipmunk, second"),
                                          ("gem", "Answering the new one.")])
        self.assertEqual(self.rows("SELECT state FROM attempts ORDER BY id LIMIT 1"), [("discarded",)])

    def test_07_stop_halts_further_contributions(self):
        step, started, release = self.blocker("late")
        script = Script(gem=[step], gpt=["never"])
        app = self.open(script)
        self.send(app, "Go", wait=False)
        self.assertTrue(started.wait(2))
        app.action({"action": "stop"})
        release.set()
        time.sleep(.1)
        self.assertEqual(len(self.said(app)), 1)
        self.assertEqual(script.speakers, ["gem"])
        self.send(app, "Carry on")  # a new message starts a new cycle without a separate Resume
        self.assertEqual(self.said(app)[-1], ("gpt", "never"))

    def test_08_limit_stops_an_endless_exchange_and_is_configurable(self):
        script = Script(gem=["more"] * 40, gpt=["more"] * 40)
        app = self.open(script)
        self.send(app, "Argue")
        self.assertEqual(len(script.calls), 6)
        self.assertEqual(app.state()["cycle"]["outcome"], "limit")
        app.action({"action": "limit", "value": 2})
        self.send(app, "Again")
        self.assertEqual(len(script.calls), 8)
        for bad in (0, 51, "6", True):
            with self.assertRaises(RoomError):
                app.action({"action": "limit", "value": bad})

    def test_08b_passes_count_towards_the_limit(self):
        script = Script()
        app = self.open(script)
        app.action({"action": "limit", "value": 1})
        self.send(app, "Hello")
        self.assertEqual(len(script.calls), 1)
        self.assertEqual(app.state()["cycle"]["outcome"], "limit")

    def test_09_one_provider_fails_while_another_continues(self):
        script = Script(gem=[RoomError("Provider HTTP 503; no automatic retry.")], gpt=["Still here."])
        app = self.open(script)
        self.send(app, "Hello")
        self.assertEqual(self.said(app), [("human", "Hello"), ("gpt", "Still here.")])
        self.assertEqual(script.speakers, ["gem", "gpt"])  # not retried within the exchange
        self.assertIn("503", app.state()["cycle"]["notices"][0])
        self.assertFalse(app.state()["stopped"])

    def test_09b_timeout_and_unconfigured_participants(self):
        step, _, _ = self.blocker("too late")
        script = Script(gem=[step], gpt=["On time."])
        app = self.open(script, deadline=.2)
        self.send(app, "Hello")
        self.assertEqual(self.said(app)[-1], ("gpt", "On time."))
        self.assertIn("No reply within", app.state()["cycle"]["notices"][0])
        app.action({"action": "disconnect", "speaker": "gem"})
        app.action({"action": "disconnect", "speaker": "gpt"})
        self.send(app, "Anyone?")
        self.assertEqual(app.state()["cycle"]["outcome"], "unavailable")
        self.assertEqual(app.state()["cycle"]["used"], 0)

    def test_10_renaming_and_adding_participants(self):
        script = Script(gpt=["Acorn here."], p3=["Third voice."])
        app = self.open(script)
        app.action({"action": "participant", "speaker": "gpt", "alias": "Acorn", "provider": "openai",
                    "instructions": "Be brief.", "active": True})
        app.action({"action": "add_participant", "alias": "Badger", "provider": "gemini"})
        app.action({"action": "configure", "speaker": "p3", "key": "key-p3", "model": "model-p3"})
        self.send(app, "Acorn, hello")
        self.assertEqual(script.speakers[0], "gpt")
        self.assertEqual([s for s, _ in self.said(app)], ["human", "gpt", "p3"])
        first = script.calls[0]
        self.assertIn("Your name in this room is Acorn", first.instructions())
        self.assertIn("Be brief.", first.instructions())
        self.assertIn("pass", first.instructions())
        self.assertNotIn("Be brief.", script.calls[1].instructions() + script.calls[1].payload())
        with self.assertRaises(RoomError):
            app.action({"action": "add_participant", "alias": "acorn", "provider": "openai"})

    def test_10b_inactive_participants_are_not_asked(self):
        script = Script()
        app = self.open(script)
        app.action({"action": "participant", "speaker": "gem", "alias": "Chipmunk", "provider": "gemini",
                    "instructions": "", "active": False})
        self.send(app, "Chipmunk?")
        self.assertEqual(script.speakers, ["gpt"])

    def test_10c_a_key_never_follows_a_participant_to_another_provider(self):
        app = self.open(Script())
        app.action({"action": "participant", "speaker": "gpt", "alias": "Gray Squirrel", "provider": "gemini",
                    "instructions": "", "active": True})
        self.assertFalse(app.state()["participants"][1]["configured"])
        self.assertNotIn("gpt", self.vault.values)
        restarted = CommonRoom(self.path, live_factory=Script().live, store=self.vault)
        self.assertFalse(restarted.state()["participants"][1]["configured"])

    def test_11_restart_keeps_everything_and_restarts_nothing(self):
        script = Script(gem=["Kept."])
        app = self.open(script)
        app.action({"action": "note", "speaker": "gem", "text": "private"})
        app.action({"action": "limit", "value": 4})
        app.action({"action": "participant", "speaker": "gem", "alias": "Hazel", "provider": "gemini",
                    "instructions": "Short.", "active": True})
        self.send(app, "Remember this", client_id="abc")
        before = app.state()
        after_script = Script(gem=["SHOULD NOT RUN"])
        resumed = CommonRoom(self.path, live_factory=after_script.live, store=self.vault)
        after = resumed.state()
        for key in ("messages", "participants", "limit"):
            self.assertEqual(before[key], after[key])
        self.assertIsNone(after["cycle"])
        self.send(resumed, "Remember this", client_id="abc")  # a re-sent request is recorded once
        self.assertEqual(len(resumed.state()["messages"]), len(before["messages"]))
        self.assertEqual(after_script.calls, [])
        self.assertNotIn(b"key-gem", self.path.read_bytes())

    def test_12_simulation_is_labelled_and_never_calls_a_provider(self):
        script = Script()
        app = self.open(script)
        app.action({"action": "send", "text": "Rehearse", "mode": "mock"})
        settle(app)
        replies = app.state()["messages"][1:]
        self.assertEqual(len(replies), 2)
        for message in replies:
            self.assertEqual((message["source"], message["provider"], message["model"]), ("mock", "", "mock-v1"))
            self.assertTrue(message["text"].startswith("[SIMULATED]"))
        self.assertEqual(script.calls, [])


class Claude(Base):
    def test_claude_joins_the_room_through_the_messages_api(self):
        app = CommonRoom(self.path, store=self.vault)
        app.action({"action": "add_participant", "alias": "Claude", "provider": "anthropic"})
        app.action({"action": "configure", "speaker": "p3", "key": "fixture-claude-key",
                    "model": "claude-sonnet-5-6", "remember": True})
        answer = {"id": "msg_1", "model": "claude-sonnet-5-6", "stop_reason": "end_turn",
                  "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Hello from Claude."}]}
        with patch("treehouse.post_json", return_value=answer) as post:
            app.action({"action": "send", "text": "Claude, are you there?", "mode": "live", "confirm_live": True})
            settle(app)
        url, headers, body = post.call_args_list[0].args
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(headers["x-api-key"], "fixture-claude-key")
        self.assertIn("Your name in this room is Claude", body["system"])
        last = app.state()["messages"][-1]
        self.assertEqual((last["name"], last["text"], last["provider"]), ("Claude", "Hello from Claude.", "anthropic"))
        self.assertNotIn(b"fixture-claude-key", self.path.read_bytes())

    def test_truncated_or_refused_reply_is_withheld(self):
        for reason in ("max_tokens", "refusal"):
            adapter = LiveAdapter("p3", key="k", model="claude-sonnet-5-6", provider="anthropic")
            with patch("treehouse.post_json", return_value={"stop_reason": reason, "content": []}):
                with self.assertRaises(RoomError):
                    adapter.generate(Context("p3", "", ()))


class Rules(Base):
    def test_pass_decision_is_strict(self):
        for text in (PASS, '```json\n{"pass": true}\n```', ' {"pass":true} '):
            self.assertTrue(parse_pass(text), text)
        for text in ("pass", '{"pass": "yes"}', 'I would reply {"pass": true}', "[1]"):
            self.assertFalse(parse_pass(text), text)

    def test_addressing_uses_whole_names(self):
        people = [{"id": "a", "alias": "Sam"}, {"id": "b", "alias": "Sam Two"}]
        self.assertEqual(addressed("Sam Two and then sam?", people), ["b", "a"])
        self.assertEqual(addressed("Samuel", people), [])

    def test_opening_turn_rotates(self):
        script = Script()
        app = self.open(script)
        for text in ("one", "two", "three"):
            self.send(app, text)
        self.assertEqual(script.speakers, ["gem", "gpt", "gpt", "gem", "gem", "gpt"])

    def test_author_is_not_asked_to_answer_itself(self):
        self.assertIsNone(next_speaker(["a"], None, [], "a", set(), set()))

    def test_stop_leaves_nothing_pending_so_resume_works(self):
        step, started, _ = self.blocker("late")
        app = self.open(Script(gem=[step]))
        self.send(app, "Go", wait=False)
        self.assertTrue(started.wait(2))
        app.action({"action": "stop"})
        app.action({"action": "resume"})
        self.assertFalse(app.state()["stopped"])
        self.assertEqual(self.rows("SELECT state FROM attempts"), [("discarded",)])

    def test_rejected_settings_keep_the_saved_key(self):
        app = self.open(Script())
        with self.assertRaises(RoomError):
            app.action({"action": "participant", "speaker": "gem", "alias": "Grey Squirrel", "provider": "openai",
                        "instructions": "", "active": True})
        self.assertIn("gem", self.vault.values)
        self.assertTrue(app.state()["participants"][0]["configured"])

    def test_a_reply_followed_by_a_failure_is_not_reported_as_no_response(self):
        app = self.open(Script(gem=["Here."], gpt=[RoomError("down")]))
        self.send(app, "Hello")
        self.assertEqual(app.state()["cycle"]["outcome"], "passed")

    def test_long_transcript_is_windowed_not_refused(self):
        script = Script()
        app = self.open(script)
        for _ in range(6):
            self.send(app, "x" * 5000)
        ctx = script.calls[-1]
        self.assertGreater(ctx.omitted, 0)
        self.assertLessEqual(len(ctx.payload()), 24000)
        self.assertEqual(ctx.history[-1]["id"], 6)

    def test_original_database_is_upgraded_without_losing_anything(self):
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE messages (id INTEGER PRIMARY KEY, speaker TEXT NOT NULL, text TEXT NOT NULL,
              source TEXT NOT NULL, model TEXT NOT NULL, provider_id TEXT NOT NULL,
              recipients TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE notes (id INTEGER PRIMARY KEY, speaker TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL);
            INSERT INTO messages VALUES (1,'human','old','human','','','[]','t1'),(2,'gem','reply','live','m','r','[]','t2');
            INSERT INTO notes VALUES (1,'gem','old note','t');
        """)
        db.commit()
        db.close()
        self.vault.values = {"gem": ("key-gem", "saved-model")}
        state = CommonRoom(self.path, live_factory=Script().live, store=self.vault).state()
        self.assertEqual([(m["name"], m["text"], m["provider"]) for m in state["messages"]],
                         [("Ground Control", "old", ""), ("Chipmunk", "reply", "gemini")])
        chipmunk = state["participants"][0]
        self.assertEqual((chipmunk["note"], chipmunk["model"], chipmunk["configured"]),
                         ("old note", "saved-model", True))


if __name__ == "__main__":
    unittest.main()
