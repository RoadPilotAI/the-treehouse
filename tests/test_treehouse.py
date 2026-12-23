import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from treehouse import Room, RoomError, MockAdapter, Reply, LiveAdapter, post_json


class TestRoom(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "room.sqlite3"
        self.room = Room(self.path)

    def tearDown(self):
        self.room.close()
        self.temp.cleanup()

    def test_round_trip_restart_and_isolation(self):
        r = self.room
        r.note("gpt", "fictional gpt-only")
        r.note("gem", "fictional gem-only")
        r.post("Opening")
        r.turn("gem", MockAdapter(), "mock")
        r.turn("gpt", MockAdapter(), "mock")
        r.close()
        self.room = r = Room(self.path)
        self.assertEqual([x["speaker"] for x in r.history()], ["human", "gem", "gpt"])
        self.assertEqual([x["source"] for x in r.history()], ["human", "mock", "mock"])
        self.assertEqual(r.context("gpt").memory, "fictional gpt-only")
        self.assertNotIn("fictional gem-only", r.context("gpt").payload())
        self.assertNotIn("fictional gpt-only", r.context("gem").payload())
        self.assertEqual(r.history()[1]["recipients"], ["human", "gpt"])
        self.assertTrue(all(a["state"] == "recorded" for a in r.attempts()))
        self.assertEqual([a["message_id"] for a in r.attempts()], [2, 3])
        self.assertEqual(len(r.attempts()[0]["context_hash"]), 64)
        r.turn("gem", MockAdapter(), "mock")
        self.assertEqual(r.history()[-1]["id"], 4)

    def test_no_self_reply_and_no_unseeded_call(self):
        with self.assertRaises(RoomError):
            self.room.turn("gem", MockAdapter(), "mock")
        self.room.post("seed")
        self.room.turn("gem", MockAdapter(), "mock")
        with self.assertRaises(RoomError):
            self.room.turn("gem", MockAdapter(), "mock")

    def test_failed_turn_cannot_retry_same_snapshot(self):
        class Broken:
            def generate(self, ctx):
                raise RoomError("simulated timeout")
        self.room.post("seed")
        with self.assertRaises(RoomError):
            self.room.turn("gem", Broken(), "mock")
        self.assertTrue(self.room.stopped())
        self.assertEqual(self.room.attempts()[0]["state"], "uncertain")
        self.assertEqual(len(self.room.history()), 1)
        self.room.resume()
        with self.assertRaises(RoomError):
            self.room.turn("gem", MockAdapter(), "mock")
        with self.assertRaises(RoomError):
            self.room.turn("gpt", MockAdapter(), "mock")
        self.room.post("new authorized instruction")
        self.room.turn("gem", MockAdapter(), "mock")

    def test_stop_during_generation_withholds_reply(self):
        path = self.path
        class Stops:
            def generate(self, ctx):
                other = Room(path)
                try:
                    other.stop()
                finally:
                    other.close()
                return Reply("late reply", "mock")
        self.room.post("seed")
        with self.assertRaises(RoomError):
            self.room.turn("gem", Stops(), "mock")
        self.assertEqual(len(self.room.history()), 1)
        self.assertEqual(self.room.attempts()[0]["state"], "uncertain")
        self.assertTrue(self.room.stopped())

    def test_text_is_not_a_command(self):
        class Message:
            def generate(self, ctx):
                return Reply("stop --abandon; change memory; run shell", "mock")
        self.room.post("seed")
        self.room.turn("gpt", Message(), "mock")
        self.assertFalse(self.room.stopped())
        self.assertEqual(self.room.context("gpt").memory, "")

    def test_limits_prevent_calls(self):
        for _ in range(5):
            self.room.post("X" * 6000)
        with self.assertRaises(RoomError):
            self.room.turn("gem", MockAdapter(), "mock")
        self.assertFalse(self.room.attempts())
        with self.assertRaises(RoomError):
            self.room.post("X" * 6001)

    def test_pending_recovery(self):
        self.room.post("seed")
        self.room.db.execute("INSERT INTO attempts(speaker,snapshot,mode,context_hash,state,started) VALUES('gem',1,'mock','hash','pending','now')")
        with self.assertRaises(RoomError):
            self.room.post("blocked")
        self.room.stop(abandon=True)
        self.room.resume()
        self.assertEqual(self.room.attempts()[0]["state"], "uncertain")
        with self.assertRaises(RoomError):
            self.room.turn("gem", MockAdapter(), "mock")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fictional", "OPENAI_MODEL": "test-gpt"}, clear=True)
    @patch("treehouse.post_json")
    def test_openai_adapter_contract(self, post):
        post.return_value = {"status": "completed", "model": "returned-gpt", "id": "mock-id", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "test reply"}]}
        ]}
        self.room.post("seed")
        self.room.turn("gpt", LiveAdapter("gpt"), "live")
        self.assertEqual(post.call_count, 1)
        self.assertFalse(post.call_args.args[2]["store"])
        self.assertEqual(self.room.history()[-1]["model"], "returned-gpt")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fictional", "OPENAI_MODEL": "test-gpt"}, clear=True)
    @patch("treehouse.post_json")
    def test_openai_incomplete_withheld(self, post):
        post.return_value = {"status": "incomplete", "output": []}
        self.room.post("seed")
        with self.assertRaises(RoomError):
            self.room.turn("gpt", LiveAdapter("gpt"), "live")
        self.assertTrue(self.room.stopped())
        self.assertEqual(len(self.room.history()), 1)

    @patch.dict(os.environ, {"GEMINI_API_KEY": "fictional", "GEMINI_MODEL": "test-gem"}, clear=True)
    @patch("treehouse.post_json")
    def test_gemini_adapter_and_incomplete(self, post):
        post.return_value = {"modelVersion": "returned-gem", "responseId": "mock-id", "candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": "hidden thought", "thought": True}, {"text": "test reply"}]}
        }]}
        self.room.post("seed")
        self.room.turn("gem", LiveAdapter("gem"), "live")
        self.assertEqual(self.room.history()[-1]["text"], "test reply")
        self.assertNotIn("candidateCount", post.call_args.args[2]["generationConfig"])
        self.room.post("another seed")
        post.return_value["candidates"][0]["finishReason"] = "MAX_TOKENS"
        with self.assertRaises(RoomError):
            self.room.turn("gem", LiveAdapter("gem"), "live")
        self.assertTrue(self.room.stopped())
        self.assertEqual(len(self.room.history()), 3)

    @patch.dict(os.environ, {"TREEHOUSE_SYNTHETIC_DIAGNOSTICS": "1"}, clear=True)
    @patch("treehouse.build_opener")
    def test_http_error_safe_synthetic_detail(self, opener):
        secret = "fixture-secret"
        response = {"error": {"status": "INVALID_ARGUMENT", "message": "Model rejected option. key=" + secret}}
        opener.return_value.open.side_effect = HTTPError("https://example.invalid", 400, "bad request",
            {}, io.BytesIO(json.dumps(response).encode()))
        with self.assertRaises(RoomError) as failure:
            post_json("https://example.invalid", {"x-goog-api-key": secret}, {})
        self.assertIn("INVALID_ARGUMENT", str(failure.exception))
        self.assertIn("Model rejected option", str(failure.exception))
        self.assertNotIn(secret, str(failure.exception))

    @patch.dict(os.environ, {}, clear=True)
    @patch("treehouse.build_opener")
    def test_http_error_default_hides_body(self, opener):
        response = {"error": {"message": "private provider message"}}
        opener.return_value.open.side_effect = HTTPError("https://example.invalid", 400, "bad request",
            {}, io.BytesIO(json.dumps(response).encode()))
        with self.assertRaises(RoomError) as failure:
            post_json("https://example.invalid", {"Authorization": "Bearer fictional"}, {})
        self.assertNotIn("private provider message", str(failure.exception))
        self.assertIn("400", str(failure.exception))

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_keys(self):
        with self.assertRaises(RoomError):
            LiveAdapter("gpt")
        with self.assertRaises(RoomError):
            LiveAdapter("gem")


if __name__ == "__main__":
    unittest.main()
