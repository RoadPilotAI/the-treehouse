"""Automatic conversation coordinator: decides who gets the floor, never what is said.

One cycle follows one human message. Participants are asked one at a time, each seeing everything
committed so far. A cycle ends when everyone eligible has passed since the last public message, when
the opportunity limit is reached, when nobody is available, or when a new message or Stop supersedes it.
Nothing about a cycle is restored after a restart.
"""
from __future__ import annotations

import re
import threading
import time

from treehouse import HUMAN, Room, RoomError, Stale, fold_name

DEADLINE_SECONDS = 90
GENERIC_FAILURE = "The request failed locally; no automatic retry."


def addressed(text, people):
    """Ids of participants whose alias appears in the text, in order of first mention."""
    remaining, found = fold_name(text), []
    # Longest alias first, so that "Sam" does not also claim a mention of "Sam Two".
    for person in sorted(people, key=lambda p: -len(p["alias"])):
        pattern = re.compile(r"(?<!\w)" + re.escape(fold_name(person["alias"])) + r"(?!\w)")
        matches = list(pattern.finditer(remaining))
        if matches:
            found.append((matches[0].start(), person["id"]))
            remaining = pattern.sub(lambda m: "\0" * len(m.group()), remaining)
    return [pid for _, pid in sorted(found)]


def next_speaker(order, cursor, queue, author, passed, excluded):
    """Addressed participants first, then round robin after the last one asked. None ends the cycle."""
    eligible = [p for p in order if p != author and p not in passed and p not in excluded]
    if not eligible:
        return None
    for pid in queue:
        if pid in eligible:
            return pid
    start = order.index(cursor) + 1 if cursor in order else 0
    return next(p for p in order[start:] + order[:start] if p in eligible)


class Cycle:
    def __init__(self, mode, epoch, limit):
        self.mode, self.epoch, self.limit = mode, epoch, limit
        self.cancel = threading.Event()
        self.used = 0
        self.speaker = None
        self.started = 0.0
        self.outcome = ""  # "", passed, limit, stopped, unavailable, error
        self.notices = []

    @property
    def running(self):
        return not self.outcome


class Coordinator:
    def __init__(self, path, lock, make_adapter, deadline=DEADLINE_SECONDS):
        """make_adapter(participant, mode) returns an adapter, or raises RoomError if unavailable."""
        self.path, self.lock, self.make_adapter, self.deadline = path, lock, make_adapter, deadline
        self.cycle = None

    @property
    def running(self):
        return bool(self.cycle and self.cycle.running)

    def cancel(self):
        with self.lock:
            if self.running:
                self.cycle.cancel.set()
                self.cycle.outcome, self.cycle.speaker = "stopped", None

    def start(self, mode):
        """Begin the cycle for the newest human message, replacing any earlier one."""
        with self.lock:
            self.cancel()
            room = Room(self.path)
            try:
                cycle = Cycle(mode, room.epoch(), room.limit())
            finally:
                room.close()
            self.cycle = cycle
            threading.Thread(target=self._run, args=(cycle,), daemon=True).start()

    def status(self):
        with self.lock:
            c = self.cycle
            if not c:
                return None
            return {"mode": c.mode, "running": c.running, "outcome": c.outcome, "used": c.used,
                    "limit": c.limit, "speaker": c.speaker,
                    "elapsed": int(time.monotonic() - c.started) if c.speaker else 0,
                    "notices": list(c.notices)}

    def _run(self, cycle):
        try:
            outcome = self._converse(cycle)
        except Stale:
            outcome = "stopped"
        except Exception:
            outcome = "error"
            cycle.notices.append(GENERIC_FAILURE)
        with self.lock:
            cycle.speaker = None
            cycle.outcome = cycle.outcome or outcome

    def _converse(self, cycle):
        room = Room(self.path)
        try:
            with self.lock:
                order, cursor = self._rotate(room, cycle)
            passed, excluded, queue, seen = set(), set(), [], 0
            answered = False  # somebody spoke or passed, as opposed to nobody being reachable
            while True:
                with self.lock:
                    if cycle.cancel.is_set() or room.stopped() or room.epoch() != cycle.epoch:
                        return "stopped"
                    people = {p["id"]: p for p in room.participants() if p["active"]}
                    order = [p for p in order if p in people]
                    last = room.history()[-1]
                    if last["id"] != seen:  # a new public message: everyone may consider it afresh
                        seen = last["id"]
                        passed.clear()
                        named = addressed(last["text"], [p for p in people.values() if p["id"] != last["speaker"]])
                        if last["speaker"] == HUMAN:
                            queue = named
                        else:
                            queue = named + [p for p in queue if p not in named and p != last["speaker"]]
                    speaker = next_speaker(order, cursor, queue, last["speaker"], passed, excluded)
                    if speaker is None:
                        return "passed" if answered or not excluded and order else "unavailable"
                    if cycle.used >= cycle.limit:
                        return "limit"
                    person = people[speaker]
                    try:
                        adapter = self.make_adapter(person, cycle.mode)
                        attempt, ctx, _ = room.reserve(speaker, cycle.mode, cycle.epoch)
                    except Stale:
                        raise
                    except RoomError as exc:
                        excluded.add(speaker)
                        cycle.notices.append(f"{person['alias']} was skipped: {exc}")
                        room.event("skipped", speaker, str(exc))
                        continue
                    cursor = speaker
                    queue = [p for p in queue if p != speaker]
                    cycle.used += 1
                    cycle.speaker, cycle.started = speaker, time.monotonic()
                result, reason, state = self._request(cycle, adapter, ctx)
                with self.lock:
                    if cycle.cancel.is_set():
                        return "stopped"
                    cycle.speaker = None
                    if not reason:
                        try:
                            if room.commit(attempt, result, cycle.epoch) is None:
                                passed.add(speaker)
                            answered = True
                            continue
                        except Stale:
                            raise
                        except RoomError as exc:
                            reason, state = str(exc), "failed"
                        except Exception:
                            reason, state = GENERIC_FAILURE, "failed"
                    room.fail(attempt, speaker, reason, state)
                    excluded.add(speaker)
                    cycle.notices.append(f"{person['alias']} is unavailable for this exchange: {reason}")
        finally:
            room.close()

    def _rotate(self, room, cycle):
        """Each cycle's round robin starts one participant later than the previous cycle's."""
        with room.atomic():
            if room.epoch() != cycle.epoch:
                raise Stale()
            order = [p["id"] for p in room.participants() if p["active"]]
            if not order:
                cycle.notices.append("No AI participant is active.")
                return order, None
            previous = room.control("opener")
            every = [p["id"] for p in room.participants()]
            start = every.index(previous) + 1 if previous in every else 0
            opener = next(p for p in every[start:] + every[:start] if p in order)
            room.set_control("opener", opener)
        return order, order[order.index(opener) - 1]

    def _request(self, cycle, adapter, ctx):
        """Run one provider call off-thread so Stop and new messages never wait for it.

        The HTTP request itself cannot be aborted; an abandoned reply is simply never committed.
        """
        done, box = threading.Event(), {}

        def call():
            try:
                box["result"] = adapter.generate(ctx)
            except RoomError as exc:
                box["reason"] = str(exc)
            except Exception:
                box["reason"] = GENERIC_FAILURE
            done.set()

        threading.Thread(target=call, daemon=True).start()
        deadline = time.monotonic() + self.deadline
        while not done.wait(.02):
            if cycle.cancel.is_set():
                return None, "cancelled", "discarded"
            if time.monotonic() > deadline:
                return None, f"No reply within {int(self.deadline)}s; no automatic retry.", "uncertain"
        if "reason" in box:
            return None, box["reason"], "failed"
        return box["result"], "", ""


class SimulatedParticipant:
    """Offline stand-in for Simulation mode. Labelled as simulated; never presented as a provider.

    It speaks once per human message and then passes, so that a whole exchange can be rehearsed.
    """
    def generate(self, ctx):
        from treehouse import MockAdapter, Reply
        for item in reversed(ctx.history):
            if item["speaker"] == HUMAN:
                break
            if item["speaker"] == ctx.speaker:
                return Reply('{"pass": true}', "mock-v1")
        return MockAdapter().generate(ctx)
