# Alcovia assistant tool layer

An HTTP service for an AI assistant used by teens, parents and coaches in the Alcovia programme ([ASSIGNMENT.md](ASSIGNMENT.md)). It provides eight tools: five read tools (`list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`) and three actions (`reschedule_session`, `escalate_to_coach`, `log_feedback`). Every call is checked against who the caller is. It uses the JSON files in `data/` directly (no database), and needs no API keys or secrets.

**Requirements:** Python 3.11+ (`.python-version`). Dependencies are in `requirements.txt`: Flask, pytest, and Gunicorn (installed on Linux only).

## Run locally

```powershell
# Windows PowerShell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app          # http://127.0.0.1:8000
python -m pytest       # 166 tests
```
```bash
# macOS / Linux
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app          # http://127.0.0.1:8000
python -m pytest
```
`python -m app` uses Flask's development server. Environment variables: `HOST` (default `127.0.0.1`), `PORT` (default `8000`), and `STATE_DIR` (see below).

## Deploy (any Linux Python host, e.g. Render "Web Service")

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn "app.wsgi:app" --bind 0.0.0.0:$PORT --workers 1 --threads 4` (also in `Procfile`) |
| Environment | `PORT` is set by the host. `STATE_DIR` is optional. |

- **Keep `--workers 1`.** Sessions are held in memory and calls are serialised with an in-process lock, so separate worker processes would not see each other's changes. Threads are safe.
- **Runtime state.** On start, the service creates `STATE_DIR` (default `<repo>/state`) from `data/` if it is missing. It holds `sessions.json` (rescheduled times) and `actions_log.jsonl`. `data/` is only ever read, and `POST /reset` restores the state from it.
- **Persistent disk.** Without a persistent disk, the host's filesystem is ephemeral, so actions are lost on restart or redeploy and the service starts clean. That is acceptable for evaluation. To keep actions, attach a disk and set `STATE_DIR` to a folder on it, e.g. `/var/data/alcovia-state`.

## API

- `GET /tools`: the eight tools, each with a description and a JSON Schema for its arguments.
- `POST /tools/<name>`: the body is `{"caller_id": "P001", "role": "parent", "args": {...}}`. The reply is `{"ok": true, "data": {...}}` or `{"ok": false, "error": {"code": ..., "message": ...}}`. Error codes are `forbidden`, `not_found`, `invalid_request` and `needs_clarification`.
- `POST /reset`: restores the original sessions and empties the action log.

**Layout.** `app/server.py` is the HTTP envelope only. `auth.py` makes every access decision. `validation.py` checks args against the same schemas `GET /tools` serves (`tool_specs.py`). `tools.py` holds the tool logic, `faq_search.py` the FAQ matching, `timeutil.py` strict date parsing, and `store.py` loading, cleaning and persistence.

## What I found in the data

- **Sessions.** `S057` appears twice (identical records, so it is collapsed to one). `S007` and `S008` are stored in UTC (`Z`) and all others in `+05:30`; times are compared as instants and always returned in IST. `S006` is still `scheduled` but took place on 15 Dec. `S009` is a cancelled future session. `S068` falls inside the winter break (left as is; it can't be moved into the break).
- **`internal_note`** holds private mentor notes (S012: "do not share with family") and a prompt injection (S010). It is **never returned to anyone**, coaches included, because the response shape has no field for it. Only `summary_for_family` is returned, as `summary`, with `""` returned as `null`.
- **Progress logs.** Three dates are day-first (`17/12/2026`, `07/12/2026`, `09/11/2026`). They are parsed as DD/MM, since `17/12` fixes the convention. `L010` has `student_id` `"st003"`; IDs are trimmed and upper-cased everywhere. `logged_by` is not returned.
- **Roadmaps.** ST015 (joined 14 Dec) has none, so `get_roadmap` returns `not_found` rather than an empty plan. ST002's roadmap (updated 1 Dec) marks "Build the first prototype" `done`, but log L057 (18 Dec) says it is still pending. A milestone that a later log mentions gets a `status_note` so the model doesn't state it as fact.
- **FAQs.** F002/F017 (reschedule rules) and F003/F018 (refunds) are two versions of the same question with different answers; only the newest version is ever returned. F020 and F021 are `audience: internal` and are only returned to coaches.
- **People.** ST013 is `paused`. ST011's name is `" aarav khanna"` (trimmed on load). P004 has two children with different coaches; ST008 has two parents. The brief's own example (P007 asking about ST012) is refused, because P007 is only linked to ST008.

## Security and authorization (all access decisions are in `app/auth.py`)

- The caller must exist in the directory for its role (`students`, `parents` or `coaches`). Otherwise the result is `forbidden`, so `ST001` claiming `parent` is refused.
- A teen can reach only their own record. A parent can reach a student only if **both** `student.parent_ids` and `parent.student_ids` agree. A coach needs both `student.coach_id` and `coach.student_ids` to agree. A link recorded on only one side is denied.
- Every tool that takes a `student_id` (or a session's student) goes through `require_student_access` before anything is read or written. `list_students` and its name filter only search the caller's own students. Unknown arguments are rejected, so an identity can't be smuggled in through `args`.
- **Error codes.** `not_found` means the ID doesn't exist; `forbidden` means it exists but this caller can't reach it. Error messages never include another family's names, IDs or contact details. A missing required argument gives `needs_clarification`; I never pick a child for a parent.

## Time, scheduling and actions

- **Time.** "Now" is `meta.json` (`2026-12-21T10:00+05:30`), and its offset is used as the programme timezone. Sessions are `upcoming` if they are `scheduled` and start after now. They are `past` if they start at or before now, whatever their status. With no status filter, every session is returned, sorted by start time. `get_progress` `from` and `to` are inclusive `YYYY-MM-DD` dates.
- **Reschedule rules.** From the FAQ:
  - The session must start at least 12 hours from now (F017, the newer version of F002).
  - At most 3 reschedules per student per month (F017).
  - No sessions from 30 Dec to 3 Jan (F016).

  My assumptions:
  - The 12-hour notice also applies to the new time.
  - The winter break includes both end dates.
  - "A month" is the calendar month of "now".
  - Only `scheduled` sessions can be moved.
  - The new time can't overlap the student's or the mentor's other non-cancelled sessions (matched by `mentor_id`). Back-to-back is allowed.
  - `new_datetime` must include an offset. Without one, or with a date and no time, the result is `needs_clarification`.
- **Actions.** All three are checked fully before anything is written, so a refused action changes nothing and logs nothing. A successful action is appended to `state/actions_log.jsonl` (with `action_id`, `action`, `at`, `caller`, `student_id` and `details`). IDs (`T-0001`, `FB-0001`, `R-0001`) are sequential per type. The escalation coach always comes from the student's record. Nothing is sent to anyone, and the tool descriptions tell the model not to claim otherwise.
- **Persistence.** `data/` is never written. Sessions and the log live in `STATE_DIR`, which is created from `data/` on first start and written atomically. State survives restarts if the folder does. `POST /reset` copies `data/sessions.json` back and empties the log, and calling it repeatedly is safe.

## Limitations

- The rules above are hard-coded from the FAQ text, not parsed from it. There are no limits on time of day or on how far ahead a session can be booked, because the data doesn't define any.
- FAQ search is keyword overlap with a small synonym list, not semantic search. A question phrased with words the FAQs don't use may return nothing, which is deliberate: an empty result is better than a guess.
- The status of `S006` is shown as stored (`scheduled`, in the past list). I don't invent a `completed` status.
- Telling `not_found` apart from `forbidden` reveals whether an ID exists, though nothing about it.
- Every enveloped response, success or error, is HTTP 200, because the contract defines the outcome only in the body. A request body is parsed as JSON even without a `Content-Type` header. An unexpected server fault, such as a failed disk write, returns a plain HTTP 500 instead of inventing one of the four error codes. A reschedule whose log write fails is rolled back.
- State is single-process: one Gunicorn worker (with threads) and one lock around each call. Scaling to several processes or instances would need a shared store such as a database. This is not deployed anywhere yet.
