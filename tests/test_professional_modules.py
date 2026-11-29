import json
import os
import sys
import time
import pytest

from automation.review_loop import adapters
from automation.review_loop.core import create_job
from automation.review_loop.task_queue import TaskQueue
from automation.review_loop.router import route
from automation.review_loop.security import scoped_environment, validate_https_endpoint, redact


def session(root, name):
    root.mkdir(exist_ok=True)
    return create_job(root, name, [], agents={"worker":"codex","reviewer":"none","final":"none"})


def test_queue_approval_priority_and_same_project(tmp_path):
    store = TaskQueue(tmp_path / "queue.db")
    p = tmp_path / "one"
    a = store.add(session(p, "low"), 10)
    b = store.add(session(p, "high"), 90)
    c = store.add(session(tmp_path / "two", "middle"), 50)
    assert store.claim() is None
    for i in (a,b,c):
        store.approve(i)
    assert store.claim()["id"] == b
    assert store.claim()["id"] == c
    assert store.claim() is None
    store.finish(b, "PAUSED")
    assert store.claim()["id"] == a
    store.finish(a, "READY_FOR_REVIEW")
    store.approve(b)
    assert store.claim()["id"] == b


def test_queue_tamper_and_reconciliation(tmp_path):
    store = TaskQueue(tmp_path / "queue.db")
    folder = session(tmp_path / "one", "original")
    i = store.add(folder)
    store.approve(i)
    request = folder / "request.json"
    request.write_text(request.read_text(encoding="utf8") + " ", encoding="utf8")
    assert store.run_next()["status"] == "NEEDS_ATTENTION"
    with pytest.raises(ValueError):
        store.approve(i)


def test_queue_run_next_persists_result(tmp_path):
    store = TaskQueue(tmp_path / "queue.db")
    i = store.add(session(tmp_path / "one", "task"))
    store.approve(i)
    class Fake:
        def __init__(self, folder, notify): pass
        def run(self): return "READY_FOR_REVIEW"
    assert store.run_next(controller_factory=Fake) == {"id": i, "status": "READY_FOR_REVIEW"}
    assert store.list()[0]["status"] == "READY_FOR_REVIEW"


def test_router_eligibility_and_order():
    base = dict(capabilities=["coding"], available=True, quota_remaining=2, latency_ms=100, quality=.8)
    inv = [dict(base, provider="codex", model="a"),
           dict(base, provider="glm", model="b", latency_ms=10, quality=.7),
           dict(base, provider="agy", model="c", quota_remaining=0, quality=1)]
    assert route(inv, "coding")["provider"] == "codex"
    assert route(inv, "coding", "speed")["provider"] == "glm"
    with pytest.raises(ValueError):
        route(inv, "review")
    with pytest.raises(ValueError):
        route([dict(inv[0], latency_ms=float("nan"))], "coding")


def test_security_filters_unrelated_secrets():
    env = scoped_environment("codex", {"PATH":"/bin","OPENAI_API_KEY":"a",
        "ANTHROPIC_API_KEY":"b","AWS_SECRET_ACCESS_KEY":"c","GITHUB_TOKEN":"d"})
    assert env == {"PATH":"/bin","OPENAI_API_KEY":"a"}
    assert redact("token=long-secret", ["long-secret"]) == "token=[REDACTED]"
    for endpoint in ["http://example.com", "https://user:pw@example.com", "https://example.com?a=b"]:
        with pytest.raises(ValueError):
            validate_https_endpoint(endpoint)


def test_hard_timeout_real_child(tmp_path, monkeypatch):
    monkeypatch.setattr(adapters, "provider_env", lambda _: dict(os.environ))
    runner = adapters.ProcessRunner(hard_timeout=True)
    start = time.monotonic()
    with pytest.raises(RuntimeError, match="Hard timeout"):
        runner.run([sys.executable, "-c", "import time; time.sleep(30)"], "", tmp_path,
                   tmp_path/"turn", minutes=.005, provider="codex")
    assert time.monotonic()-start < 20


def test_hard_timeout_data_prohibited(tmp_path):
    with pytest.raises(ValueError):
        create_job(tmp_path, "task", ["test"], allow_data=True, hard_timeout=True)


def test_vault_migration_not_plaintext(tmp_path, monkeypatch):
    path = tmp_path / "providers.json"
    monkeypatch.setattr(adapters, "SETTINGS_PATH", path)
    vault = {}
    monkeypatch.setattr(adapters, "vault_set", lambda secret: vault.update(key=secret))
    monkeypatch.setattr(adapters, "vault_get", lambda: vault.get("key",""))
    adapters.save_provider_settings({"glm":{"api_key":"test-secret","credential_store":"keyring"}})
    assert "test-secret" not in path.read_text()
    assert adapters.load_provider_settings()["glm"]["api_key"] == "test-secret"


def test_reconcile_interrupted_session(tmp_path):
    store = TaskQueue(tmp_path / "queue.db")
    folder = session(tmp_path / "one", "original")
    i = store.add(folder)
    store.approve(i)
    assert store.claim()["id"] == i
    path = folder / "state.json"
    state = json.loads(path.read_text(encoding="utf8"))
    state["status"] = "RUNNING"
    state["pid"] = os.getpid()
    path.write_text(json.dumps(state), encoding="utf8")
    with pytest.raises(RuntimeError, match="PID"):
        store.reconcile(i)
    state["pid"] = None
    path.write_text(json.dumps(state), encoding="utf8")
    assert store.reconcile(i) == "NEEDS_ATTENTION"
    assert json.loads(path.read_text(encoding="utf8"))["status"] == "NEEDS_ATTENTION"
    store.approve(i)
    assert store.claim()["id"] == i


def test_enqueue_cli_never_dispatches(tmp_path, monkeypatch, capsys):
    from automation.review_loop import __main__ as cli, task_queue
    project = tmp_path / "project"
    project.mkdir()
    task = tmp_path / "task.txt"
    task.write_text("test", encoding="utf8")
    store = TaskQueue(tmp_path / "queue.db")
    monkeypatch.setattr(task_queue, "TaskQueue", lambda: store)
    monkeypatch.setattr(sys, "argv", ["agent-gui", "run", "--project", str(project),
                                      "--task-file", str(task), "--reviewer", "none",
                                      "--final", "none", "--enqueue", "--priority", "99"])
    assert cli.main() == 0
    assert store.list()[0]["status"] == "PENDING_APPROVAL"
    assert store.list()[0]["priority"] == 99
    assert store.claim() is None
