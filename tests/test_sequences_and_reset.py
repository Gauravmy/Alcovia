"""Multi-step flows: actions persist across calls and restarts, and /reset really restores everything."""

from conftest import DATA_DIR, error_code, make_api, ok


def _upcoming(api):
    return {s["session_id"]: s["start"]
            for s in ok(api.call("list_sessions", "P014", "parent", student_id="ST014", status="upcoming"))["sessions"]}


def test_reschedule_then_list_then_reset_then_list(api):
    assert _upcoming(api)["S005"] == "2026-12-29T16:30:00+05:30"

    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    assert _upcoming(api)["S005"] == "2026-12-28T17:30:00+05:30"

    assert api.reset() == {"ok": True, "data": {"reset": True}}
    assert _upcoming(api)["S005"] == "2026-12-29T16:30:00+05:30"
    assert api.actions() == []


def test_rescheduled_session_changes_sort_order(api):
    # Move S005 (29 Dec) before S067 (26 Dec 18:00).
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-24T17:00:00+05:30"))
    assert list(_upcoming(api)) == ["S005", "S067"]


def test_new_time_is_used_by_later_conflict_checks(api):
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    # S067 can no longer move onto the slot S005 now occupies...
    assert error_code(api.call("reschedule_session", "P014", "parent", session_id="S067",
                               new_datetime="2026-12-28T17:45:00+05:30")) == "invalid_request"
    # ...but S005's old slot is free again.
    assert ok(api.call("reschedule_session", "P014", "parent", session_id="S067",
                       new_datetime="2026-12-29T16:30:00+05:30"))


def test_changes_survive_a_service_restart(api, tmp_path):
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    ok(api.call("log_feedback", "P014", "parent", student_id="ST014", text="Thanks"))
    restarted = make_api(DATA_DIR, api.state_dir)
    assert _upcoming(restarted)["S005"] == "2026-12-28T17:30:00+05:30"
    assert len(restarted.actions()) == 2


def test_state_dir_env_var_and_wsgi_entry_point(tmp_path, monkeypatch):
    """Production setup: gunicorn loads app.wsgi:app, and STATE_DIR moves state off the repo."""
    import importlib

    state = tmp_path / "persistent-disk" / "state"
    monkeypatch.setenv("STATE_DIR", str(state))
    import app.wsgi
    wsgi_app = importlib.reload(app.wsgi).app
    client = wsgi_app.test_client()
    body = {"caller_id": "P014", "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}}
    assert client.post("/tools/reschedule_session", json=body).get_json()["ok"] is True
    assert (state / "sessions.json").exists() and (state / "actions_log.jsonl").read_text(encoding="utf-8")
    assert (DATA_DIR / "sessions.json").read_bytes() != (state / "sessions.json").read_bytes()


def test_reset_clears_log_and_restarts_ids(api):
    ok(api.call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="mentor_change", summary="x"))
    ok(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="y"))
    assert len(api.actions()) == 2
    api.reset()
    assert api.actions() == []
    task = ok(api.call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="mentor_change", summary="x"))
    assert task["task"]["task_id"] == "T-0001"


def test_reset_is_idempotent_and_never_touches_original_data(api):
    original = (DATA_DIR / "sessions.json").read_bytes()
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    assert (DATA_DIR / "sessions.json").read_bytes() == original  # edits go to state/, not data/
    for _ in range(3):
        assert api.reset()["ok"] is True
    assert (api.state_dir / "sessions.json").read_bytes() == original
    assert _upcoming(api)["S005"] == "2026-12-29T16:30:00+05:30"


def test_reset_restores_monthly_reschedule_allowance(api):
    for new_time in ["2026-12-27T16:00:00+05:30", "2026-12-28T16:00:00+05:30", "2026-12-28T19:00:00+05:30"]:
        ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime=new_time))
    assert error_code(api.call("reschedule_session", "P014", "parent", session_id="S005",
                               new_datetime="2026-12-27T19:00:00+05:30")) == "invalid_request"
    api.reset()
    assert ok(api.call("reschedule_session", "P014", "parent", session_id="S005",
                       new_datetime="2026-12-27T19:00:00+05:30"))


def test_reset_after_every_kind_of_action(api):
    original_state = (api.state_dir / "sessions.json").read_bytes()
    ok(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    ok(api.call("reschedule_session", "P004", "parent", session_id="S036", new_datetime="2026-12-28T16:00:00+05:30"))
    ok(api.call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="mentor_change", summary="x"))
    ok(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="y"))
    assert [a["action"] for a in api.actions()] == ["reschedule_session", "reschedule_session",
                                                     "escalate_to_coach", "log_feedback"]
    api.reset()
    assert api.actions() == []
    assert (api.state_dir / "sessions.json").read_bytes() == original_state
    assert _upcoming(api)["S005"] == "2026-12-29T16:30:00+05:30"
    s036 = next(s for s in ok(api.call("list_sessions", "P004", "parent", student_id="ST006"))["sessions"]
                if s["session_id"] == "S036")
    assert s036["start"] == "2026-12-29T18:30:00+05:30"
    # Ids start over, matching the sample responses.
    assert ok(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="y"))["feedback"]["feedback_id"] == "FB-0001"


def test_reschedule_is_rolled_back_if_the_log_cannot_be_written(api, monkeypatch):
    store = api.client.application.config["STORE"]

    def disk_full(_record):
        raise OSError("disk full")

    monkeypatch.setattr(store, "append_action", disk_full)
    response = api.client.post("/tools/reschedule_session", json={
        "caller_id": "P014", "role": "parent",
        "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}})
    assert response.status_code == 500  # an honest failure, not a fake success
    monkeypatch.undo()
    assert _upcoming(api)["S005"] == "2026-12-29T16:30:00+05:30"
    assert (api.state_dir / "sessions.json").read_bytes() == (DATA_DIR / "sessions.json").read_bytes()
    assert api.actions() == []


def test_failed_actions_mixed_with_successes_log_only_successes(api):
    ok(api.call("log_feedback", "ST010", "teen", student_id="ST010", text="good"))
    error_code(api.call("log_feedback", "ST010", "teen", student_id="ST011", text="sneaky"))
    error_code(api.call("escalate_to_coach", "P007", "parent", student_id="ST012", reason="other", summary="z"))
    error_code(api.call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-31T17:00:00+05:30"))
    ok(api.call("escalate_to_coach", "P007", "parent", student_id="ST008", reason="other", summary="z"))
    assert [(a["action"], a["student_id"]) for a in api.actions()] == [
        ("log_feedback", "ST010"), ("escalate_to_coach", "ST008")]
