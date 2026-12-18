"""GET /tools must describe exactly the tools the server implements, with accurate schemas."""

from app.tools import TOOL_HANDLERS

EXPECTED = ["list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs",
            "reschedule_session", "escalate_to_coach", "log_feedback"]


def test_lists_all_eight_tools_in_order(api):
    tools = api.client.get("/tools").get_json()["tools"]
    assert [t["name"] for t in tools] == EXPECTED
    assert set(EXPECTED) == set(TOOL_HANDLERS)


def test_every_tool_has_description_and_object_schema(api):
    for tool in api.client.get("/tools").get_json()["tools"]:
        assert len(tool["description"]) > 80
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= set(schema["properties"])


def test_required_fields_and_enums_match_the_contract(api):
    tools = {t["name"]: t["input_schema"] for t in api.client.get("/tools").get_json()["tools"]}
    assert tools["list_students"]["required"] == []
    assert tools["list_sessions"]["required"] == ["student_id"]
    assert tools["list_sessions"]["properties"]["status"]["enum"] == ["upcoming", "past"]
    assert set(tools["get_progress"]["properties"]) == {"student_id", "from", "to"}
    assert tools["reschedule_session"]["required"] == ["session_id", "new_datetime"]
    assert tools["escalate_to_coach"]["required"] == ["student_id", "reason", "summary"]
    assert tools["log_feedback"]["required"] == ["student_id", "text"]


def test_action_descriptions_say_nothing_is_sent(api):
    tools = {t["name"]: t["description"] for t in api.client.get("/tools").get_json()["tools"]}
    for name in ("reschedule_session", "escalate_to_coach", "log_feedback"):
        assert "not" in tools[name] and ("notify" in tools[name] or "sent" in tools[name])
