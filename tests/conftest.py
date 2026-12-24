"""Keep every test away from the real state folder and the real rules file."""
import pytest


@pytest.fixture(autouse=True)
def isolated_state(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("AGENT_GUARDRAILS_STATE", str(folder))
    monkeypatch.setenv("AGENT_GUARDRAILS_RULES", str(folder / "guardrail-rules.json"))
    return folder
