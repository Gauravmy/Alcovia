"""HTTP layer: parse the envelope, authenticate, validate, dispatch. No business rules here.

Every enveloped response uses HTTP 200: the contract carries the outcome in `ok` and
`error.code` only, so clients that treat non-2xx as a transport failure still work.
"""

import os
from pathlib import Path

from flask import Flask, jsonify, request

from .auth import authenticate
from .errors import INVALID_REQUEST, NOT_FOUND, ToolError
from .store import DataStore
from .tool_specs import TOOL_SPECS, TOOL_SPECS_BY_NAME
from .tools import TOOL_HANDLERS
from .validation import validate_args

REPO_ROOT = Path(__file__).resolve().parent.parent


def _error(code: str, message: str):
    return jsonify(ToolError(code, message).to_envelope())


def create_app(data_dir: Path | None = None, state_dir: Path | None = None) -> Flask:
    app = Flask(__name__)
    app.json.sort_keys = False
    # STATE_DIR lets a host point mutable state at a persistent disk; data/ is only ever read.
    state_dir = state_dir or Path(os.environ.get("STATE_DIR") or REPO_ROOT / "state")
    store = DataStore(data_dir or REPO_ROOT / "data", state_dir)
    app.config["STORE"] = store

    @app.get("/tools")
    def describe_tools():
        return jsonify({"tools": TOOL_SPECS})

    @app.post("/reset")
    def reset():
        store.reset()
        return jsonify({"ok": True, "data": {"reset": True}})

    @app.post("/tools/<tool_name>")
    def call_tool(tool_name: str):
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return _error(NOT_FOUND, f"Unknown tool '{tool_name}'. GET /tools lists the available tools.")
        # force=True: accept a JSON body even when the client omits the Content-Type header.
        body = request.get_json(force=True, silent=True)
        if not isinstance(body, dict):
            return _error(INVALID_REQUEST, "Body must be a JSON object with caller_id, role and args.")
        try:
            with store.lock:  # one tool call at a time: reads never see a half-applied action
                caller = authenticate(store, body.get("caller_id"), body.get("role"))
                args = validate_args(TOOL_SPECS_BY_NAME[tool_name], body.get("args"))
                data = handler(store, caller, args)
        except ToolError as exc:
            return jsonify(exc.to_envelope())
        return jsonify({"ok": True, "data": data})

    @app.errorhandler(404)
    def unknown_route(_exc):
        return _error(NOT_FOUND, "Unknown endpoint. Use GET /tools, POST /tools/<tool_name> or POST /reset.")

    @app.errorhandler(405)
    def wrong_method(_exc):
        return _error(INVALID_REQUEST, "Wrong HTTP method. Tools are called with POST; GET /tools lists them.")

    return app
