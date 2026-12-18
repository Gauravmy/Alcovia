import json
import shutil
from pathlib import Path

import pytest

from app.server import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class Api:
    """Thin helper so tests read like the calls a model would make."""

    def __init__(self, client, state_dir: Path):
        self.client = client
        self.state_dir = state_dir

    def call(self, tool: str, caller_id: str, role: str, **args):
        return self.raw(tool, {"caller_id": caller_id, "role": role, "args": args})

    def raw(self, tool: str, body):
        response = self.client.post(f"/tools/{tool}", json=body)
        # The contract carries the outcome in the body only; every enveloped reply is HTTP 200.
        assert response.status_code == 200, response.status_code
        return response.get_json()

    def reset(self):
        return self.client.post("/reset").get_json()

    def actions(self) -> list[dict]:
        text = (self.state_dir / "actions_log.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def ok(response) -> dict:
    assert response["ok"] is True, response
    return response["data"]


def error_code(response) -> str:
    assert response["ok"] is False, response
    assert set(response["error"]) == {"code", "message"}
    return response["error"]["code"]


@pytest.fixture
def api(tmp_path):
    state_dir = tmp_path / "state"
    app = create_app(data_dir=DATA_DIR, state_dir=state_dir)
    return Api(app.test_client(), state_dir)


@pytest.fixture
def messy_data(tmp_path):
    """A copy of the real data that tests can edit to simulate broken records."""
    target = tmp_path / "data"
    shutil.copytree(DATA_DIR, target)
    return target


def make_api(data_dir: Path, state_dir: Path) -> Api:
    return Api(create_app(data_dir=data_dir, state_dir=state_dir).test_client(), state_dir)


def edit_json(path: Path, mutate) -> None:
    records = json.loads(path.read_text(encoding="utf-8"))
    records = mutate(records) or records
    path.write_text(json.dumps(records, indent=2), encoding="utf-8")
