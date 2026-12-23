"""Run the approved synthetic, two-call Treehouse restart experiment locally."""
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import warnings
from datetime import datetime, timezone

from treehouse import LiveAdapter, Room, RoomError

SCRIPT = Path(__file__).with_name("treehouse.py").resolve()
PROVIDERS = {"gpt": ("OPENAI", "Gray Squirrel (OpenAI)"), "gem": ("GEMINI", "Chipmunk (Gemini)")}
HEARTBEAT_SECONDS = 5
REQUEST_DEADLINE_SECONDS = 90
SEED = (
    "Chipmunk: invent exactly two unusual ASCII words as a check phrase. "
    "On your first line write CHECK: followed by the two words. "
    "Then propose one practical test of independent literary criticism, under 40 words. "
    "Gray Squirrel: on your subsequent turn, reproduce Chipmunk's exact two words "
    "on your first line (ACK: followed by those words). Then challenge the proposed "
    "test in under 40 words. Do not invent or simulate the other's reply."
)


def extract(text, prefix):
    match = re.search(r"(?m)^" + re.escape(prefix) + r":[ \t]*([A-Za-z]+ [A-Za-z]+)[ \t]*\r?$", text)
    return match.group(1) if match else None


def read_history(path):
    room = Room(path)
    try:
        return room.history(), room.attempts()
    finally:
        room.close()


def child(path, *command):
    argv = [sys.executable, "-u", str(SCRIPT), "--db", str(path), *command]
    if command[0] != "reply" or "--live" not in command:
        subprocess.run(argv, check=True)
        return
    _, label = PROVIDERS[command[1]]
    print(f"Requesting one response from {label}...", flush=True)
    started = time.monotonic()
    process = subprocess.Popen(argv, env={**os.environ, "TREEHOUSE_SYNTHETIC_DIAGNOSTICS": "1"})
    try:
        while True:
            try:
                code = process.wait(timeout=HEARTBEAT_SECONDS)
            except subprocess.TimeoutExpired:
                elapsed = int(time.monotonic() - started)
                print(f"  Waiting for {label}: {elapsed}s", flush=True)
                if elapsed >= REQUEST_DEADLINE_SECONDS:
                    raise RoomError(f"{label} exceeded the local {REQUEST_DEADLINE_SECONDS}s deadline.")
                continue
            if code:
                raise subprocess.CalledProcessError(code, argv)
            print(f"{label} finished in {time.monotonic() - started:.1f}s.", flush=True)
            return
    except (KeyboardInterrupt, RoomError):
        # Reap the child before marking uncertain. The remote provider may still process the request.
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if path.exists():
            room = Room(path)
            try:
                room.stop(abandon=True)
            finally:
                room.close()
        raise


def probe(path, speaker, run=child):
    """One tiny synthetic request; not a continuity or cross-provider test."""
    if path.exists():
        raise RoomError("Choose a new database path. No existing room will be overwritten.")
    run(path, "post", "Connection test. Respond with only TREEHOUSE-OK.")
    run(path, "reply", speaker, "--live")
    history, attempts = read_history(path)
    passed = (
        len(history) == 2 and history[-1]["speaker"] == speaker
        and history[-1]["source"] == "live"
        and len(attempts) == 1 and attempts[0]["state"] == "recorded"
        and attempts[0]["message_id"] == history[-1]["id"]
    )
    print(f"\n{PROVIDERS[speaker][1]} transport check:", "PASS" if passed else "NOT VERIFIED")
    if passed:
        print("Returned model:", history[-1]["model"])
    print("Local evidence database:", path)
    return passed


def experiment(path, run=child):
    """Each CLI invocation is a new process; the DB is their only room state."""
    if path.exists():
        raise RoomError("Choose a new database path. No existing room will be overwritten.")
    run(path, "post", SEED)
    run(path, "reply", "gem", "--live")
    history, attempts = read_history(path)
    if (len(history) != 2 or history[-1]["speaker"] != "gem"
            or history[-1]["source"] != "live" or len(attempts) != 1
            or attempts[0]["state"] != "recorded"):
        raise RoomError("Gemini turn not verified in ledger; no second call made.")
    phrase = extract(history[-1]["text"], "CHECK")
    if not phrase:
        raise RoomError("Gemini did not follow the check-phrase format; no second call made.")
    print("\nRestart checkpoint: recorded Gemini response; launching a fresh hub process.", flush=True)
    run(path, "reply", "gpt", "--live")
    history, attempts = read_history(path)
    passed = (
        len(history) == 3
        and [x["speaker"] for x in history] == ["human", "gem", "gpt"]
        and [x["source"] for x in history] == ["human", "live", "live"]
        and len(attempts) == 2
        and all(a["state"] == "recorded" for a in attempts)
        and [a["snapshot"] for a in attempts] == [1, 2]
        and [a["message_id"] for a in attempts] == [2, 3]
        and extract(history[-1]["text"], "ACK") == phrase
    )
    print("\nRestart/continuity check:", "PASS" if passed else "NOT VERIFIED")
    for item in history[1:]:
        print(f"  {item['speaker']}: {item['model']} (message {item['id']})")
    print("Local evidence database:", path)
    return passed


def configure(speakers=("gpt", "gem")):
    for speaker in speakers:
        name, _ = PROVIDERS[speaker]
        key = name + "_API_KEY"
        model = name + "_MODEL"
        if not os.environ.get(key, "").strip():
            if not sys.stdin.isatty():
                raise RoomError(f"Set {key} securely or run the launcher in an interactive terminal.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                try:
                    os.environ[key] = getpass.getpass(f"{name} API key (hidden): ").strip()
                except getpass.GetPassWarning:
                    raise RoomError("Hidden input unavailable. Set the key securely in the environment.") from None
        if not os.environ.get(model, "").strip():
            if not sys.stdin.isatty():
                raise RoomError(f"Set {model} before running non-interactively.")
            os.environ[model] = input(f"{name} API model ID: ").strip()
    # Complete requested local configuration checks before any potentially billable request.
    for speaker in speakers:
        LiveAdapter(speaker)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--probe", choices=tuple(PROVIDERS),
                        help="make one synthetic request to only the selected provider")
    args = parser.parse_args()
    path = args.db or (Path.home() / ".treehouse2" /
                       f"live-smoke-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.sqlite3")
    path = path.expanduser().resolve()
    if path.exists():
        print("Choose a fresh evidence database.", file=sys.stderr)
        return 1
    try:
        if args.probe:
            configure((args.probe,))
            print(f"This sends a synthetic prompt to {PROVIDERS[args.probe][1]}.")
            print("Maximum: one potentially billable call, no retries. No real personal notes are included.")
        else:
            configure()
            print("This sends a synthetic prompt, then its reply, to two external AI APIs.")
            print("Maximum: two potentially billable calls, no retries. No real personal notes are included.")
        if not sys.stdin.isatty() or input("Run this test? [type YES]: ").strip() != "YES":
            print("Cancelled before any provider call.")
            return 1
        passed = probe(path, args.probe) if args.probe else experiment(path)
        return 0 if passed else 1
    except (RoomError, subprocess.CalledProcessError, EOFError, KeyboardInterrupt) as exc:
        # Child failures print their local diagnostic; never print environment or key values.
        if isinstance(exc, RoomError):
            print(f"Treehouse test stopped: {exc}", file=sys.stderr)
        else:
            print("Treehouse test stopped; no automatic retries.", file=sys.stderr)
        if path.exists():
            print("Local partial evidence:", path)
        return 1


if __name__ == "__main__":
    sys.exit(main())
