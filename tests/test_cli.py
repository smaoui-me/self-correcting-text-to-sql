"""Exercise the CLI consumer with actual LangGraph stream events, offline."""
import sys

import pytest
from langchain_core.messages import AIMessage

import main as cli


@pytest.mark.parametrize("replies, expected", [
    ([RuntimeError("provider unavailable")], "The model request failed"),
    (["SELECT Missing FROM Customer", RuntimeError("provider unavailable")],
     "The model request failed"),
    (["SELECT 1", "The answer is 1."], "The answer is 1."),
])
def test_cli_stream_handles_provider_failure_and_success(monkeypatch, capsys, database, replies, expected):
    class ScriptedModel:
        def __init__(self):
            self.replies = iter(replies)

        def invoke(self, messages):
            reply = next(self.replies)
            if isinstance(reply, Exception):
                raise reply
            return AIMessage(content=reply)

    monkeypatch.setattr(sys, "argv", ["main.py", "--question", "Return one", "--no-cache"])
    monkeypatch.setattr(cli, "configure_console", lambda: None)
    monkeypatch.setattr(cli.Settings, "load", lambda: cli.Settings(database.path))
    monkeypatch.setattr(cli, "create_llm", lambda settings: ScriptedModel())

    assert cli.main() == 0
    output = capsys.readouterr().out
    assert "[execute_sql]" in output
    assert expected in output


def test_accepted_answer_bypasses_model_and_retrieval(monkeypatch, capsys, tmp_path, database):
    calls = []

    class ScriptedModel:
        def invoke(self, messages):
            calls.append(messages)
            reply = "SELECT 1" if len(calls) == 1 else "The answer is 1."
            return AIMessage(content=reply)

    settings = cli.Settings(database.path, cache_path=tmp_path / "accepted.sqlite3")
    monkeypatch.setattr(cli, "configure_console", lambda: None)
    monkeypatch.setattr(cli.Settings, "load", lambda: settings)
    monkeypatch.setattr(cli, "create_llm", lambda configured: ScriptedModel())
    monkeypatch.setattr(sys, "argv", ["main.py", "--question", "Return one", "--accept"])
    assert cli.main() == 0
    assert len(calls) == 2
    assert "[cache_saved]" in capsys.readouterr().out

    def unexpected(*args, **kwargs):
        raise AssertionError("A cache hit must not construct provider-backed components")

    monkeypatch.setattr(cli, "create_llm", unexpected)
    monkeypatch.setattr(cli, "create_schema_retriever", unexpected)
    monkeypatch.setattr(sys, "argv", ["main.py", "--question", "  Return   one "])
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert "[cache_hit]" in output
    assert "The answer is 1." in output
    assert "[retrieve_schema]" not in output


def test_interactive_accept_command_populates_cache(monkeypatch, capsys, tmp_path, database):
    calls = []
    inputs = iter(["Return one", "accept", "Return one", "quit"])

    class ScriptedModel:
        def invoke(self, messages):
            calls.append(messages)
            return AIMessage(content="SELECT 1" if len(calls) == 1 else "One.")

    settings = cli.Settings(database.path, cache_path=tmp_path / "interactive.sqlite3")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    monkeypatch.setattr(cli, "configure_console", lambda: None)
    monkeypatch.setattr(cli.Settings, "load", lambda: settings)
    monkeypatch.setattr(cli, "create_llm", lambda configured: ScriptedModel())
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert len(calls) == 2
    assert "[cache_saved]" in output
    assert "[cache_hit]" in output
