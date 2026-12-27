# the-treehouse
A project, a place, where collaboration happens and friendships grow.

## Treehouse Common Room

A private, local web app where you and several independent AI participants share one conversation.
You send a message; the participants take turns, each seeing everything said so far, and each decides
whether to speak or pass.

### Run

Python 3.10 or newer, no third-party packages.

```
python common_room.py
```

It opens a browser page served from `127.0.0.1` only. History is stored in
`~/.treehouse2/common-room.sqlite3` (`--db` chooses another file).

### Using the room

- **Send** (or Ctrl+Enter). You can send again while the participants are still talking; the new message
  takes priority and any reply still on its way is dropped.
- **Stop** halts the exchange. Your next message starts a new one.
- **Address someone by name** ("Chipmunk, what do you think?") and they are asked first. Others may still join in.
- **AI turns per message** caps how many times participants are asked after each of your messages,
  passes and failures included. Default 6, range 1-50.
- **Simulation** makes no API calls and labels every reply as simulated.
- **Live API** asks for approval once per page load. After that, every message can make several billable requests.

### Participants

Each card has its own display name, provider, instructions, active switch, API key, model and private memory.
*Add participant* brings in another one (up to 8). Chipmunk and Gray Squirrel are only the starting names.

Providers are OpenAI, Gemini and Anthropic (Claude). For Claude, choose *Anthropic (Claude)* and paste an API
key from the Claude Console under *API connection*. API use is billed separately from a claude.ai plan.

Changing a participant's provider removes its saved key, so a key is never sent to the wrong company.

Keys are held in memory unless you tick *Remember*, which uses Windows Credential Manager. On other
systems keys are session-only. The environment variables `OPENAI_API_KEY`, `OPENAI_MODEL`, `GEMINI_API_KEY`
and `GEMINI_MODEL` apply to the two original participants while they keep their original provider.

### Tests

```
python -m unittest discover -s tests
```

All tests use scripted or mocked providers and make no API calls. `live_smoke.py` is separate and does
make billable calls, after asking.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the coordinator works and its limitations.

## Browser Room (no API calls)

Run `python browser_room.py` for a manual multi-tab workspace using ordinary ChatGPT sessions. It keeps the existing Common Room separate and does not automate ChatGPT or read its pages. See [Browser Room instructions](docs/BROWSER_ROOM.md).
