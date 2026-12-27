# Treehouse Browser Room (prototype)

A separate, no-API workspace for ordinary ChatGPT conversations. It uses the Common Room's design but does not access its SQLite database, provider adapters, or API keys. It does not embed, scrape, automate, or sign into ChatGPT. A normal browser tab is opened by clicking a link; the operator chooses Instant and manually copies and pastes each message. ChatGPT availability and account limits still apply.

## Run

From the repository root on Python 3.10+:

```powershell
python browser_room.py
```

The default local address is http://127.0.0.1:8766. Use the same port and browser profile each time: the transcript, participant settings, prepared prompts and completed rounds are retained in browser localStorage. No server-side database is opened or changed. Export JSON before clearing browser data or switching profiles. LocalStorage is not encrypted and is not a secure record store. Do not enter secrets or sensitive material. The export contains all pasted replies, including withheld material from stopped independent rounds. Do not commit exports into a public repository.

## Common Room

1. Open a new normal ChatGPT tab for each participant and select Instant. Copy that conversation URL from the address bar after creating a conversation, then enter it under the participant's settings. Distinct conversation URLs are required if links are saved. Aliases and roles may be changed before a round begins.
2. Post the task using Send. Each participant gets one speaking opportunity.
3. Click Prepare prompt for the first participant, check the text, copy it, and paste it into that participant's chat. After the response arrives, copy it back to the room and Record reply, or Record pass.
4. Prepare subsequent participants after recording each previous reply, so they see the latest transcript. Prepared prompts are frozen for audit, not silently updated. To start another exchange, send a new message.
5. Stop cancels unfinished turns. A pasted reply is a deliberately operator-imported record, not a provider-authenticated live message.

## Independent round

Choose Independent round, submit a self-contained task, and use fresh separate ChatGPT conversations. Use the same model and disable personalization or memory where feasible. The prompts are identical and exclude prior transcript and assigned roles. Pasted replies are not published to the shared transcript until all participants answer or pass. Stopping early keeps the partial blind replies out of the transcript but retains them in the local audit record. This helps avoid initial anchoring, but cannot enforce independent browser contexts or verify account/model settings. The operator must avoid leaking responses between sessions. It is not a substitute for Canopy's full controlled protocol.

## Limitations

This prototype does not provide autonomous conversation or automated model calls. There is no programmatic extraction of output, browser scripting, page embedding, account rotation or limit bypass. External conversations are accessed in ordinary separate tabs. The local server serves only fixed static assets and uses a restrictive content policy; the only data transfer to ChatGPT is what the operator chooses to paste.

A stable origin (browser profile + host + port) is required for local persistence. Use one Browser Room tab at a time; changes from another room tab cause the current tab to become read-only until reload. Export is the backup mechanism. No import or automatic synchronization in this prototype.

## Tests

```
node --test tests/test_browser_state.mjs
python -m unittest discover -s tests -p test_browser_room.py
```

These tests make no model calls.
