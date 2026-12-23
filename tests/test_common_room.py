import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from common_room import CommonRoom, LocalServer
from treehouse import Reply, Room, RoomError
from credentials import SessionOnlyStore


def wait_idle(app):
    deadline = time.monotonic() + 3
    while app.coordinator.running:
        if time.monotonic() > deadline:
            raise AssertionError("Worker did not settle")
        time.sleep(.01)


class CapturedAdapter:
    def __init__(self, speaker, *, key, model, provider):
        if not key or not model:
            raise RoomError("Configuration missing")
        self.speaker, self.model = speaker, model

    def generate(self, ctx):
        return Reply(f"fixture:{ctx.memory}", self.model, "fixture-id")


class FakeVault:
    available=True
    def __init__(self):
        self.values={}
    def load(self,speaker):
        return self.values.get(speaker)
    def save(self,speaker,key,model):
        self.values[speaker]=(key,model)
    def delete(self,speaker):
        self.values.pop(speaker,None)


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "room.sqlite3"

    def tearDown(self):
        self.tmp.cleanup()

    @patch.dict(os.environ, {}, clear=True)
    def test_mock_exchange_and_restart(self):
        app = CommonRoom(self.path)
        app.action({"action": "note", "speaker": "gem", "text": "Gem-only"})
        app.action({"action": "note", "speaker": "gpt", "text": "GPT-only"})
        app.action({"action": "send", "text": "Opening", "mode": "mock"})
        wait_idle(app)
        state = CommonRoom(self.path).state()
        self.assertEqual([m["speaker"] for m in state["messages"]], ["human", "gem", "gpt"])
        self.assertEqual([m["source"] for m in state["messages"]], ["human", "mock", "mock"])
        self.assertEqual(state["participants"][0]["note"], "Gem-only")
        app.action({"action": "note", "speaker": "gem", "text": ""})
        self.assertEqual(app.state()["participants"][0]["note"], "")

    @patch.dict(os.environ, {}, clear=True)
    def test_live_confirmation_config_isolation_and_no_key_echo(self):
        app = CommonRoom(self.path, live_factory=CapturedAdapter)
        app.action({"action": "configure", "speaker": "gpt", "key": "fixture-secret", "model": "fixture-model"})
        app.action({"action": "note", "speaker": "gpt", "text": "Own note"})
        app.action({"action": "note", "speaker": "gem", "text": "Other note"})
        with self.assertRaises(RoomError):
            app.action({"action": "send", "text": "Opening", "mode": "live"})
        self.assertEqual(app.state()["messages"], [])
        self.assertNotIn("fixture-secret", json.dumps(app.state()))
        app.action({"action": "send", "text": "Opening", "mode": "live", "confirm_live": True})
        wait_idle(app)
        self.assertEqual(app.state()["messages"][-1]["text"], "fixture:Own note")
        self.assertEqual(app.state()["messages"][-1]["source"], "live")
        app.action({"action": "disconnect", "speaker": "gpt"})
        self.assertFalse(app.state()["participants"][1]["configured"])

    @patch.dict(os.environ, {}, clear=True)
    def test_remembered_key_restored_and_forgotten_without_database_secret(self):
        vault=FakeVault()
        app=CommonRoom(self.path,live_factory=CapturedAdapter,store=vault)
        app.action({"action":"configure","speaker":"gem","key":"fixture-secret","model":"fixture-model","remember":True})
        self.assertTrue(app.state()["participants"][0]["remembered"])
        resumed=CommonRoom(self.path,live_factory=CapturedAdapter,store=vault)
        self.assertTrue(resumed.state()["participants"][0]["configured"])
        self.assertEqual(resumed.state()["participants"][0]["model"],"fixture-model")
        self.assertNotIn("fixture-secret",json.dumps(resumed.state()))
        self.assertNotIn(b"fixture-secret",self.path.read_bytes())
        resumed.action({"action":"disconnect","speaker":"gem"})
        self.assertFalse(CommonRoom(self.path,live_factory=CapturedAdapter,store=vault).state()["participants"][0]["configured"])

    @patch.dict(os.environ, {}, clear=True)
    def test_unavailable_secure_store_does_not_fallback(self):
        app=CommonRoom(self.path,live_factory=CapturedAdapter,store=SessionOnlyStore())
        with self.assertRaises(RoomError):
            app.action({"action":"configure","speaker":"gpt","key":"fixture-key","model":"fixture-model","remember":True})
        self.assertFalse(app.state()["participants"][1]["configured"])

    def test_stop_in_flight_withholds_reply(self):
        started, release = threading.Event(), threading.Event()
        class Blocking:
            def generate(self, ctx):
                started.set()
                release.wait(3)
                return Reply("late reply","mock")
        app = CommonRoom(self.path, mock_factory=Blocking)
        app.action({"action":"send", "text":"Opening", "mode":"mock"})
        self.assertTrue(started.wait(2))
        app.action({"action":"stop"})
        self.assertFalse(app.coordinator.running)
        release.set()
        time.sleep(.1)
        state = app.state()
        self.assertTrue(state["stopped"])
        self.assertEqual(len(state["messages"]),1)

    def test_orphaned_request_is_not_resumed_on_restart(self):
        room=Room(self.path)
        room.post("Opening")
        room.db.execute("INSERT INTO attempts(speaker,snapshot,mode,context_hash,state,started) VALUES('gem',1,'mock','hash','pending','now')")
        room.close()
        app=CommonRoom(self.path)
        self.assertFalse(app.coordinator.running)
        self.assertEqual(len(app.state()["messages"]),1)
        room=Room(self.path)
        self.assertEqual(room.attempts()[0]["state"],"uncertain")
        room.close()


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = CommonRoom(Path(self.tmp.name) / "web.sqlite3")
        self.server = LocalServer(self.app)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.tmp.cleanup()

    def test_host_token_origin_and_state(self):
        origin=self.server.origin
        with urlopen(origin) as response:
            html=response.read().decode()
            self.assertIn(self.server.token,html)
            self.assertIn("frame-ancestors 'none'",response.headers["Content-Security-Policy"])
            self.assertEqual(response.headers["Cache-Control"],"no-store")
        with self.assertRaises(HTTPError) as exc:
            urlopen(origin+"/api/state")
        self.assertEqual(exc.exception.code,403)
        headers={"X-Treehouse-Token":self.server.token,"Content-Type":"application/json","Origin":"https://example.invalid"}
        data=json.dumps({"action":"send","text":"test","mode":"mock"}).encode()
        with self.assertRaises(HTTPError) as exc:
            urlopen(Request(origin+"/api/action",data=data,headers=headers))
        self.assertEqual(exc.exception.code,403)
        headers["Origin"]=origin
        with urlopen(Request(origin+"/api/action",data=data,headers=headers)) as response:
            self.assertEqual(response.status,200)
        with urlopen(Request(origin+"/api/state",headers={"X-Treehouse-Token":self.server.token})) as response:
            self.assertEqual(json.load(response)["messages"][0]["text"],"test")
        with self.assertRaises(HTTPError) as exc:
            urlopen(Request(origin,headers={"Host":"example.invalid"}))
        self.assertEqual(exc.exception.code,403)


if __name__=="__main__":
    unittest.main()
