"""Regression tests: no real CLI, credentials or model calls."""
import json
import os
from pathlib import Path

import pytest

from automation.review_loop import adapters
from automation.review_loop.core import Controller, create_job

WORKER = {"status": "COMPLETED", "summary": "done", "changed_files": [],
          "tests": [], "evidence_paths": [], "blockers": []}


class Runner:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def agent(self, role, prompt, project, folder, model="", minutes=90):
        self.calls += 1
        if self.fail:
            raise RuntimeError("offline")
        return dict(WORKER)


def job(tmp_path, limit=30):
    return create_job(tmp_path, "task", [], agents={"worker": "agy", "reviewer": "none",
                      "final": "none"}, max_agent_calls=limit)


def test_stale_controller_does_not_repeat_completed_work(tmp_path):
    folder = job(tmp_path)
    runner = Runner()
    a, b = Controller(folder, runner=runner), Controller(folder, runner=runner)
    assert a.run() == "READY_FOR_REVIEW"
    assert b.run() == "READY_FOR_REVIEW"
    assert runner.calls == 1
    assert b.state["agent_calls"] == 1


def test_failed_attempt_consumes_persistent_budget(tmp_path):
    folder = job(tmp_path, 1)
    runner = Runner(fail=True)
    assert Controller(folder, runner=runner).run() == "NEEDS_ATTENTION"
    state = json.loads((folder / "state.json").read_text(encoding="utf8"))
    assert state["agent_calls"] == 1
    assert state["agent_attempts"][0]["status"] == "FAILED"
    runner.fail = False
    assert Controller(folder, runner=runner).run() == "LIMIT_REACHED"
    assert runner.calls == 1


def test_invalid_worker_result_not_registered(tmp_path):
    folder = job(tmp_path)
    runner = Runner()
    runner.agent = lambda *a, **kw: {"status": "COMPLETED"}
    controller = Controller(folder, runner=runner)
    assert controller.run() == "NEEDS_ATTENTION"
    assert controller.state["results"] == {}
    assert controller.state["agent_calls"] == 1


def test_budget_validation(tmp_path):
    for bad in [0, 101, True, 1.5]:
        with pytest.raises(ValueError):
            job(tmp_path, bad)


def test_agy_worker_no_wildcard_auto_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters, "executable", lambda name: name)
    monkeypatch.setattr(adapters, "SETTINGS_PATH", tmp_path / "providers.json")
    command = adapters.commands("worker", tmp_path / "turn", tmp_path, provider="agy")
    assert "command(*)" not in " ".join(command)


def test_settings_replaced_with_restrictive_file(tmp_path, monkeypatch):
    target = tmp_path / "providers.json"
    monkeypatch.setattr(adapters, "SETTINGS_PATH", target)
    adapters.save_provider_settings({"glm": {"api_key": "fake-key"}})
    assert json.loads(target.read_text())["glm"]["api_key"] == "fake-key"
    if os.name != "nt":
        assert target.stat().st_mode & 0o077 == 0
    assert list(tmp_path.iterdir()) == [target]


def test_ping_rejects_blocked_response(monkeypatch):
    monkeypatch.setattr(adapters.ProcessRunner, "agent", lambda *a, **kw:
                        dict(WORKER, status="BLOCKED", blockers=["offline"]))
    assert adapters.ping_provider("agy")[0] is False
