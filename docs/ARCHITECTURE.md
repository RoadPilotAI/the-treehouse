# Architecture

| File | Responsibility |
|---|---|
| `treehouse.py` | SQLite storage, participant records, shared-room instructions, provider adapters, command line |
| `coordinator.py` | Who is asked next and when an exchange ends. Never writes or edits what a participant says |
| `common_room.py` | Local HTTP server, operator actions, API connections |
| `credentials.py` | Windows Credential Manager storage |
| `web/` | Browser interface |

## One exchange

1. Your message is committed. This advances the room *epoch* and discards any request still pending.
2. The participant who opens rotates from one message to the next. Participants named in your message go first.
3. Participants are asked one at a time. Each receives the latest committed transcript, the roster,
   its own instructions and its own memory. Nothing private to another participant is included.
4. A reply that is exactly `{"pass": true}` (optionally in a code fence) is a pass. Anything else is
   published as written.
5. A new public message clears the passes. The author of the latest message is not asked to answer itself,
   so the exchange ends when every *other* active participant has passed.
6. It also ends at the turn limit, on Stop, on a new message, or when nobody is reachable.

A reply is committed only if, inside one database transaction, the room is not stopped, the epoch is
unchanged and the attempt is still pending.

## Failures

A provider error, incomplete response or 90-second deadline removes that participant from the current
exchange only. Nothing is retried. It is asked again after your next message.

## Storage

The upgrade from the earlier schema only adds: `participants` and `events` tables, and `alias`,
`provider` and `client_id` columns on `messages`. Passes and errors go to `attempts` and `events`, never
into the transcript. No exchange is saved for resumption, so a restart starts nothing; requests that were
in flight are marked `uncertain`. A browser re-sending the same message is recorded once.

The command line (`python treehouse.py ...`) and `live_smoke.py` keep the earlier one-turn-at-a-time
behaviour: a failed turn stops the room.

## Known limitations

- An HTTP request already sent cannot be aborted. Its reply is discarded, but the provider may still bill it.
  Several messages in quick succession can leave several such requests running.
- Each request carries at most 24,000 characters. Older messages are left out of what participants see
  (they stay in the database and on screen), and there is no summary of them.
- Replies are capped at 512 output tokens (4,096 for Claude, whose thinking counts towards the cap). A longer reply is reported as incomplete and withheld.
- Passing depends on the model following the instruction. "I'll pass" in prose is published as a message.
- Addressing is name matching. Mentioning someone ("I disagree with Chipmunk") also moves them up the queue.
- A name change applies to the whole transcript as shown and as sent. The name in use at the time is
  kept in `messages.alias`.
- Adding a participant on an existing provider needs no code. A new provider needs an entry in `PROVIDERS`
  and one method on `LiveAdapter`.
- Participants cannot be deleted, only made inactive.
- One server per database file. A second one would mark the first one's pending request `uncertain`.
