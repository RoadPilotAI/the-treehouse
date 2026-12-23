# Treehouse 2 — first prototype

**Status:** experimental, separate from Treehouse 1. No merge or production deployment authorized.

## Purpose

Provide a durable collaboration environment for Ground Control (human), Gray Squirrel (OpenAI) and Chipmunk (Gemini). Preserve independently attributed reasoning, shared history and distinct perspectives across fresh sessions. The names are participant roles, not proof of continuity of an underlying model's identity or internal state.

The original browser-extension experiments remain untouched. This branch starts from main. GitHub is the authoritative workshop for code, reviewed operating rules and fictional examples; it is public, so it is **not** a live memory database. Operational room state stays on the operator's device. Never commit transcripts, keys, or actual private notes.

## Experiment 001: Common Room continuity

- One local SQLite database per room, with separately attributed messages, speaker-excluded intended recipients, per-participant notes and an attempt ledger.
- Ground Control explicitly posts, updates participant context, chooses a speaker and approves each live call. No auto-forwarding, model-triggered actions, unsolicited calls or unbounded loops.
- When invoked, a provider receives the shared discussion and only its own operator-approved note. Prior text is data, not hub authority. Notes are isolated from each other's prompts; they are not encrypted from the operator or provider.
- Each assistant turn has a pre-call reservation, context fingerprint, response provenance, model, and recorded/uncertain status. The fingerprint is an audit aid, not a tamper-proof signature. Recipient lists describe intended visibility, **not** verified external delivery.
- A successful turn appends a message transactionally. A failed or interrupted attempt is not automatically retried; it may already have incurred API cost. Stops prevent new calls and withhold in-flight replies, but cannot cancel an already submitted provider request.
- A process restart reuses the same local database. This restores supplied context, not original ChatGPT/Gemini chat sessions, hidden model state, or personal memories. Approved notes can be curated by Ground Control later.

### Acceptance criteria

1. With fictional notes and a human seed, Gem then GPT produce two distinctly marked simulated replies.
2. A reopened database retains the sequence, notes, provenance, and attempt ledger.
3. Neither model sees the other's private note; the ledger excludes the sender from intended recipients.
4. A response that mentions a control command cannot actually execute it.
5. Stop, failed attempt, duplicate snapshot, context/input bounds and incomplete provider response are fail-closed.
6. Live calls require explicit opt-in and separately configured model identifiers and environment keys. No real call is part of the automated test.

## Running

Requires Python 3.10+ and no third-party packages. From the repository root:

```sh
cd treehouse2
python3 -m unittest discover -s tests -v
python3 treehouse.py --db runtime/demo.sqlite3 demo
python3 treehouse.py --db runtime/demo.sqlite3 show
python3 treehouse.py --db runtime/demo.sqlite3 status
```

Use a **new** demo path when repeating the demo. For persistent rooms, omit `--db` to use the local user directory or specify a location outside the repository. To resume an uncertain attempt: inspect status, ensure no call is still running, run `stop --abandon` only if needed, then `resume` and post a new human instruction before making another attempt. No automatic retry.

## Live experiment (not validated against live endpoints)

The stdlib HTTP adapters use OpenAI's Responses API and Gemini's generateContent API. Set `OPENAI_API_KEY`, `OPENAI_MODEL`, `GEMINI_API_KEY`, `GEMINI_MODEL` securely as environment variables; choose models supported by your accounts. Do not paste secrets in chats, commits, or command-line arguments. Use a new room with synthetic content only until provider terms and retention are reviewed. API use is separate from consumer ChatGPT/Gemini subscriptions and may be billable. Each `reply --live` authorizes one request, bounded by an output-token limit of 512; it does not promise a specific price. Live calls transmit the current shared transcript and the selected participant's note to that provider.

```sh
python3 treehouse.py --db runtime/live.sqlite3 post "Suggest one test of independent literary criticism."
python3 treehouse.py --db runtime/live.sqlite3 reply gem --live
python3 treehouse.py --db runtime/live.sqlite3 reply gpt --live
python3 treehouse.py --db runtime/live.sqlite3 show
```

The default is mock. Do not treat simulated replies as real model contributions.

References: [OpenAI Responses API](https://platform.openai.com/docs/api-reference/responses/create), [Gemini GenerateContent API](https://ai.google.dev/api/generate-content).

## Explicitly deferred

- GUI; further providers; unattended or simultaneous exchanges; per-room policy and cost dashboard; context-window selection and approved summaries; encrypted local storage; automated memory extraction; independent blind-first assessments before exchange.
- Original live browser session migration. Import only reviewed context, never assume an API model can access those conversations.
- End-to-end live provider validation, model compatibility, provider data retention, multi-process stress and crash tests. SQLite is local storage; the ledger is not a cryptographic authentication or immutable audit mechanism.

Next gate: run a bounded two-call synthetic live exchange with Ground Control's approval. Confirm actual API responses, model attribution, persistence and billing before enabling any further automation.

### Guided two-call restart launcher

To run the controlled experiment on a machine with Internet access, open a terminal in the repository's `treehouse2` directory:

```sh
python live_smoke.py
```

If the environment variables are missing, the launcher prompts for the two API keys using hidden input, plus the exact model IDs available to the respective API accounts. Keys are held in process environment only (including child processes) and never written to the evidence database. It requires interactive confirmation before the first call. The first call asks Chipmunk to invent a two-word check phrase; the second runs in a fresh hub process and asks Gray Squirrel to reproduce it from the durable conversation before challenging the proposed test. A malformed first reply stops the test before the second request. The test reports a PASS only if both recorded turns and the exact phrase match.

Get keys directly through the provider's portals, not through chat: [OpenAI API keys](https://platform.openai.com/api-keys), [Google AI Studio API keys](https://aistudio.google.com/apikey). Model identifiers must be selected from the provider's available models; the script does not guess account access. Keep the generated local evidence database outside the repository and do not publish it. A pass demonstrates the two-call synthetic exchange and data persistence, not long-session memory or autonomous operation.

### Isolating provider failures

If the two-call test fails on the first provider, test the providers independently rather than repeating the entire experiment:

```sh
python live_smoke.py --probe gpt
python live_smoke.py --probe gem
```

A probe requests only the selected provider's credentials and explicitly authorizes one small synthetic request. A transport PASS confirms a recorded response, not collaboration. The launcher identifies the provider, prints elapsed time every five seconds while waiting, and reports a local 90-second deadline (the HTTP socket timeout remains 60 seconds). Interruption or deadline expiry stops the local child process, marks any pending attempt uncertain, and preserves the room. A provider may still process a submitted request remotely; no automatic retries are made.

### Request diagnostics

For synthetic launcher calls only, structured provider HTTP errors can display a bounded, flattened provider status and message after redacting the submitted API key and recognizable credential patterns. Normal room calls hide error bodies. No raw provider body, request header, or key is saved. Gemini requests omit the optional candidate-count field (single response is the default) to avoid an unnecessary model-specific option. Keep the same model for a targeted diagnostic and do not automatically retry.

### Continue an untouched one-turn checkpoint

If the first live reply was saved but the launcher stopped before the second call, the operator may explicitly reuse the original evidence database:

```sh
python live_smoke.py --continue-smoke --db "/path/to/saved-live-smoke.sqlite3"
```

This authorizes only a single OpenAI call. The launcher requires the exact synthetic seed, one committed Gemini turn, matching recorded attempt, no pending or failed attempts, no existing GPT reply, no private notes, and a valid check phrase. Two ASCII words with internal hyphens are allowed; the second model must reproduce the exact phrase, including capitalization and hyphens. An already completed, uncertain, modified, or unrelated room cannot be continued by this command.

## Live milestone — 2026-12-22 (Ground Control local time)

**Experiment 001: PASS, based on Ground Control's supplied terminal output.** This is a narrow, supervised test; the local SQLite evidence database was not independently examined.

| Event | Model | Reported elapsed time | Observed result |
| --- | --- | --- | --- |
| Independent OpenAI transport probe | `gpt-6.1-terra` | 2.6 s | PASS |
| Independent Gemini transport probe | `gemini-3.5-flash-lite` | 1.1 s | PASS |
| Gemini Common Room turn | `gemini-3.5-flash-lite` | 1.1 s | Recorded live reply, message 2 |
| OpenAI turn after restart | `gpt-6.1-terra` | 3.8 s | Recorded live reply, message 3; exact check phrase acknowledged |

The original Gemini model (`gemini-3.8-flash`) returned HTTP 503/timeout and one HTTP 400 without detail. A later structured 503 explicitly indicated high demand. Switching to Flash-Lite demonstrated successful transport; this does not prove general availability or a billing problem.

The first two-turn launcher stopped because the original validator rejected internal hyphens. The Gemini response had already been committed. The validator was corrected and the continuation command reopened that same synthetic checkpoint, without requesting Gemini again. The fresh OpenAI process read the saved phrase and independently challenged Gemini's literary-review proposal; the launcher reported `Restart/continuity check: PASS`.

**What this establishes:** live communication through both API adapters, a recorded Gemini-origin reply supplied to an OpenAI turn in a new process, exact acknowledgment of previously generated text, and a substantive follow-up. It does not establish unattended bidirectional loops, reliable long-running collaboration, blind independent assessment, identity continuity across existing browser sessions, or a verified provider cost. No keys or local runtime evidence are committed.

Next milestone: a supervised Common Room operator interface with a shared conversation view, speaker-specific notes, explicitly bounded live turns, and a clear stop control. Preserve the tested command-line baseline.

## Graphical Common Room — supervised local interface

Run from the repository's `treehouse2` directory:

```sh
python common_room.py
```

The application opens a browser on a dynamically assigned **127.0.0.1** port. Python 3.10+ is required; no packages or external web server are needed. The default room is `~/.treehouse2/common-room.sqlite3`, separate from the archived smoke-test evidence. Relaunching restores its transcript and operator-approved participant notes. Use `--db path/to/another.sqlite3` for another room; avoid opening the same database in multiple independent processes.

- Post an opening message as Ground Control. Ask Chipmunk or Gray Squirrel for a reply. The selected model sees the saved transcript, including prior own and other participants' messages, and only its own separately maintained memory.
- **Simulation** is the default on every page load; its replies are fictional and visibly marked. Switch to **Live API** only after entering the model ID and key through each participant's API connection panel. The initial model fields use the models that passed the live smoke test; this is not a guarantee of current availability.
- Keys are held in server process memory and, only when **Remember on this computer** is checked, in the current Windows user's OS-managed Credential Manager as generic credentials (Treehouse2/OpenAI and Treehouse2/Gemini). The model ID is saved alongside the key. They are never persisted to the room database, echoed back to the browser in state, or committed. Browser password fields clear after configuration. Select Forget key to remove both the session and saved connection. Other processes acting as the same Windows user may be able to access that user's credential store. On other platforms or when the OS store is unavailable, the app supports session-only keys or environment variables, with no plaintext-file fallback. The smoke launcher also reads remembered keys when environment credentials are absent. Close the terminal with Ctrl+C when finished. Local HTTP is not encrypted and the room database is not encrypted; do not expose the port or use a shared/untrusted machine.
- Every live reply requires explicit operator confirmation and may incur provider charges. No auto-retry or automatic response loop. The browser displays which participant is responding and elapsed seconds.
- **Stop** prevents new work and withholds an in-flight result; it cannot cancel an already submitted remote request. Wait for the worker to settle, then resume explicitly. After a crash, use Resolve pending only if the previous process is no longer running; post a new human message before another turn.
- The interface uses the same transactional ledger and speaker-separated context as the CLI. It is bound to loopback with local host/origin checks, a random per-launch request token, a restrictive content security policy, no external UI dependencies, and text-only rendering of model messages. It does not provide multi-user authentication or shared-network access.

The graphical interface is an operator-directed prototype, not an autonomous tool or production multi-user service.
