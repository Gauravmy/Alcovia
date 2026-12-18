# Alcovia assistant tool layer

A Flask HTTP service that provides the eight assistant tools from [ASSIGNMENT.md](ASSIGNMENT.md): `list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`, `reschedule_session`, `escalate_to_coach` and `log_feedback`. It also provides `GET /tools` (descriptions and JSON schemas) and `POST /reset`. It reads `data/` directly; there is no database and no secrets are needed. Live: https://alcovia-3s3o.onrender.com/tools

```bash
pip install -r requirements.txt      # Python 3.11+
python -m app                        # http://127.0.0.1:8000  (HOST, PORT, STATE_DIR env vars)
python -m pytest                     # 166 tests
```
**Deploy** (Render or any Linux host). Build: `pip install -r requirements.txt`. Start: `gunicorn "app.wsgi:app" --bind 0.0.0.0:$PORT --workers 1 --threads 4`. Keep a single worker, because state is held in memory per process. Mutable state (`sessions.json` and `actions_log.jsonl`) lives in `STATE_DIR` (default `state/`) and is created from `data/` on start. `data/` is never written. Without a persistent disk, state resets on each redeploy.

**Code:** `server.py` (HTTP only), `auth.py` (every access rule), `validation.py` and `tool_specs.py` (one schema, both served and enforced), `tools.py`, `faq_search.py`, `timeutil.py`, `store.py`.

## What I found in the data, and what I did
- **Sessions.** S057 is duplicated, so it's returned once; duplicates that conflict are dropped. S007 and S008 are in UTC, so times are compared as instants and shown in IST. S006 is still "scheduled" but in the past, so it's listed as past and can't be moved. S009 is cancelled, so it's not in "upcoming".
- **`internal_note`** contains private remarks (S012) and a prompt injection (S010). It is never returned to anyone; only `summary_for_family` is returned, as `summary`.
- **Progress logs.** Day-first dates like `17/12/2026` are parsed as DD/MM. `st003` is normalised to ST003. `logged_by` is not returned.
- **Roadmaps.** ST015 has no roadmap, so the result is `not_found`, not an empty plan. ST002's "prototype done" contradicts a later log (L057), so that milestone gets a `status_note`.
- **FAQs.** F002/F017 and F003/F018 are old and new answers to the same questions; only the newest is shown. F020 and F021 are internal and go to coaches only. A query with no match returns `[]`, never a guess.
- **People.** P007 is linked only to ST008, so the brief's P007→ST012 example is refused.

## Authorization
The caller must exist for the claimed role, otherwise `forbidden`. A teen sees only themself. A parent or coach needs a link that **both** sides of the data agree on. Every tool that touches a student checks access before reading or writing anything. `list_students` searches only the caller's own students. Unknown args are rejected. Errors never reveal another family's details. A missing required argument gives `needs_clarification`; I never pick a child for a parent.

## Time, scheduling and actions
- **Time.** "Now" is `meta.json` (2026-12-21 10:00 IST), never the system clock. "Upcoming" means a scheduled session that starts after now. `get_progress` `from` and `to` are inclusive.
- **Reschedule rules from the FAQs:** at least 12 hours' notice, at most 3 reschedules per student per month, and no sessions from 30 Dec to 3 Jan.
- **My assumptions:** the notice also applies to the new time; the month is the calendar month of now; only scheduled sessions can move; there must be no overlap with the student's or the mentor's other sessions; times must carry an offset (otherwise `needs_clarification`).
- **Actions.** All three are validated fully before any write. Only successes are appended to `actions_log.jsonl`. A reschedule is rolled back if its log write fails. The coach always comes from the student's record. Nothing is sent to anyone, and the tool descriptions tell the model so. `POST /reset` restores the sessions and empties the log, and repeating it is safe.
- **Responses.** Every response in the contract format is HTTP 200, since the contract carries the outcome in the body.

## Limitations
- The scheduling rules are hard-coded from the FAQ text.
- FAQ search is keyword-based with a small synonym list.
- Returning `not_found` vs `forbidden` reveals whether an ID exists, though nothing about it.
- State is single-process, and an unexpected I/O fault returns a plain HTTP 500.
