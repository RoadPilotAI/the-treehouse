import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live_smoke import child, configure, experiment, extract, probe
from treehouse import Room, Reply, RoomError


class FakeReply:
    def __init__(self, text):
        self.text = text

    def generate(self, ctx):
        return Reply(self.text, "synthetic-test-model", "synthetic-id")


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.commands = []

    def tearDown(self):
        self.temp.cleanup()

    def run_fake(self, path, *command):
        self.commands.append(command)
        room = Room(path)
        try:
            if command[0] == "post":
                room.post(command[1])
            elif command[1] == "gem":
                room.turn("gem", FakeReply("CHECK: bramble orchid\nTest two independent critiques."), "live")
            elif command[1] == "gpt":
                self.assertIn("CHECK: bramble orchid", room.context("gpt").payload())
                room.turn("gpt", FakeReply("ACK: bramble orchid\nCompare against blind baseline."), "live")
        finally:
            room.close()

    def test_cross_restart_check(self):
        self.assertTrue(experiment(self.path, self.run_fake))
        self.assertEqual([c[:2] for c in self.commands[1:]], [("reply", "gem"), ("reply", "gpt")])
        with self.assertRaises(RoomError):
            experiment(self.path, self.run_fake)

    def test_bad_first_reply_does_not_spend_second_call(self):
        def run(path, *command):
            if command[0] == "post":
                self.run_fake(path, *command)
                return
            self.commands.append(command)
            room = Room(path)
            try:
                room.turn("gem", FakeReply("No valid phrase."), "live")
            finally:
                room.close()
        with self.assertRaises(RoomError):
            experiment(self.path, run)
        self.assertEqual(len(self.commands), 2)

    def test_single_provider_probe(self):
        def run(path, *command):
            if command[0] == "post":
                self.run_fake(path, *command)
                return
            self.commands.append(command)
            self.assertEqual(command, ("reply", "gpt", "--live"))
            room = Room(path)
            try:
                room.turn("gpt", FakeReply("TREEHOUSE-OK"), "live")
            finally:
                room.close()
        self.assertTrue(probe(self.path, "gpt", run))
        self.assertEqual(len(self.commands), 2)

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fixture", "OPENAI_MODEL": "fixture-model"}, clear=True)
    def test_single_provider_config_does_not_require_other_key(self):
        configure(("gpt",))

    @patch("live_smoke.time.monotonic", side_effect=[0, 5, 7])
    @patch("live_smoke.subprocess.Popen")
    def test_visible_progress(self, popen, clock):
        popen.return_value.wait.side_effect = [subprocess.TimeoutExpired("fixture", 5), 0]
        child(self.path, "reply", "gpt", "--live")
        self.assertEqual(popen.return_value.wait.call_count, 2)

    @patch("live_smoke.time.monotonic", side_effect=[0, 91])
    @patch("live_smoke.subprocess.Popen")
    def test_local_deadline_marks_pending_uncertain(self, popen, clock):
        room = Room(self.path)
        room.post("fixture")
        room.db.execute("INSERT INTO attempts(speaker,snapshot,mode,context_hash,state,started) VALUES('gem',1,'live','hash','pending','now')")
        room.close()
        popen.return_value.wait.side_effect = [subprocess.TimeoutExpired("fixture", 5), 0]
        popen.return_value.poll.return_value = None
        with self.assertRaises(RoomError):
            child(self.path, "reply", "gem", "--live")
        popen.return_value.terminate.assert_called_once()
        room = Room(self.path)
        try:
            self.assertTrue(room.stopped())
            self.assertEqual(room.attempts()[0]["state"], "uncertain")
        finally:
            room.close()

    def test_extraction(self):
        self.assertEqual(extract("CHECK: bramble orchid\nNext.", "CHECK"), "bramble orchid")
        self.assertIsNone(extract("Not CHECK: bramble orchid", "CHECK"))
        self.assertIsNone(extract("ACK: one two three", "ACK"))


if __name__ == "__main__":
    unittest.main()
