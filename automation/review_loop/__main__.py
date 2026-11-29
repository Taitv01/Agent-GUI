import argparse
import json
from pathlib import Path
from .adapters import PROVIDERS, cli_health, ping_provider
from .core import Controller, create_job


def main():
    p = argparse.ArgumentParser(description="Agent GUI: điều phối Agy · Codex · Claude · GLM · Gemini.")
    sub = p.add_subparsers(dest="command")
    doc = sub.add_parser("doctor", help="Kiểm tra các Agent CLI / cấu hình")
    doc.add_argument("--ping", action="store_true", help="Gửi yêu cầu kiểm tra kết nối thật tới từng Agent")
    run = sub.add_parser("run")
    run.add_argument("--project", type=Path, default=Path.cwd())
    run.add_argument("--task-file", type=Path, required=True)
    run.add_argument("--criteria-file", type=Path, default=None)
    run.add_argument("--worker", default="agy", choices=list(PROVIDERS))
    run.add_argument("--reviewer", default="codex", choices=["none"] + list(PROVIDERS))
    run.add_argument("--final", default="claude", choices=["none"] + list(PROVIDERS))
    run.add_argument("--max-rounds", type=int, default=3)
    run.add_argument("--milestone", default="M5")
    run.add_argument("--allow-data-writes", action="store_true")
    run.add_argument("--minutes", type=int, default=90)
    run.add_argument("--max-agent-calls", type=int, default=30, help="Ngân sách lượt gọi Agent, gồm lượt lỗi/retry (1–100)")
    for name in ["resume", "pause", "status"]:
        sub.add_parser(name).add_argument("folder", type=Path)
    run.add_argument("--disposable-hard-timeout", action="store_true", help="Explicitly confirm disposable code-only workspace; force stop on deadline")
    run.add_argument("--router-inventory", type=Path)
    run.add_argument("--task-kind")
    run.add_argument("--enqueue", action="store_true", help="Create session and queue it without running")
    run.add_argument("--priority", type=int, default=50)
    run.add_argument("--prefer", choices=["quality", "speed"], default="quality")
    route_cmd = sub.add_parser("route")
    route_cmd.add_argument("inventory", type=Path)
    route_cmd.add_argument("kind")
    route_cmd.add_argument("--prefer", choices=["quality", "speed"], default="quality")
    vault = sub.add_parser("vault-migrate", help="Move saved GLM key to configured OS keyring")
    vault.add_argument("--confirm", action="store_true", required=True)
    q = sub.add_parser("queue")
    q.add_argument("--db", type=Path, default=None)
    qs = q.add_subparsers(dest="action", required=True)
    add = qs.add_parser("add")
    add.add_argument("folder", type=Path)
    add.add_argument("--priority", type=int, default=50)
    qs.add_parser("list")
    qs.add_parser("run-next")
    for action in ("approve", "reconcile"):
        cmd = qs.add_parser(action)
        cmd.add_argument("id", type=int)
        cmd.add_argument("--confirm", action="store_true", required=True)
    args = p.parse_args()
    if args.command == "vault-migrate":
        from .adapters import load_provider_settings, save_provider_settings
        cfg = load_provider_settings()
        if not cfg["glm"].get("api_key"):
            p.error("No saved GLM key to migrate")
        cfg["glm"]["credential_store"] = "keyring"
        save_provider_settings(cfg)
        print("GLM credential migrated; old backups/history are not erased.")
        return 0
    if args.command == "route":
        from .router import route
        print(json.dumps(route(json.loads(args.inventory.read_text(encoding="utf-8")), args.kind, args.prefer), ensure_ascii=False))
        return 0
    if args.command == "queue":
        from .task_queue import TaskQueue, DEFAULT_DB
        queue = TaskQueue(args.db or DEFAULT_DB)
        if args.action == "add":
            result = queue.add(args.folder, args.priority)
        elif args.action == "list":
            result = queue.list()
        elif args.action == "approve":
            queue.approve(args.id)
            result = "QUEUED"
        elif args.action == "reconcile":
            result = queue.reconcile(args.id)
        else:
            result = queue.run_next(lambda msg: print(msg, flush=True))
        print(json.dumps(result, ensure_ascii=False))
        return 2 if isinstance(result, dict) and result.get("status") != "READY_FOR_REVIEW" else 0
    if not args.command:
        from .gui import main as gui
        return gui()
    if args.command == "doctor":
        ok = True
        for name in PROVIDERS:
            try:
                path, note = cli_health(name)
                print(f"{name}: {path} — {note}")
                if args.ping:
                    p_ok, p_msg = ping_provider(name)
                    ok = ok and p_ok
                    print(f"   ping {name}: {p_msg}")
            except FileNotFoundError as e:
                print(e)
                ok = False
        return 0 if ok else 1
    if args.command == "pause":
        (args.folder / "pause.request").write_text("user requested pause", encoding="utf-8")
        print("Sẽ dừng sau lượt hiện tại; không cắt giao dịch dữ liệu.")
        return 0
    if args.command == "status":
        print((args.folder / "state.json").read_text(encoding="utf-8"))
        return 0
    if args.command == "run":
        criteria = (
            [s.strip() for s in args.criteria_file.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
            if args.criteria_file
            else []
        )
        agents = {"worker": args.worker, "reviewer": args.reviewer, "final": args.final}
        models = {}
        if args.router_inventory:
            from .router import route
            if not args.task_kind:
                p.error("--router-inventory requires --task-kind")
            selected = route(json.loads(args.router_inventory.read_text(encoding="utf-8")), args.task_kind, args.prefer)
            agents["worker"] = selected["provider"]
            models["worker"] = selected["model"]
            print(json.dumps(selected, ensure_ascii=False))
        folder = create_job(args.project, args.task_file.read_text(encoding="utf-8-sig"),
                            criteria, args.max_rounds, args.allow_data_writes,
                            args.milestone, models=models, minutes=args.minutes, agents=agents, max_agent_calls=args.max_agent_calls,
                            hard_timeout=args.disposable_hard_timeout)
        print(f"Phiên: {folder}", flush=True)
        if args.enqueue:
            from .task_queue import TaskQueue
            task_id = TaskQueue().add(folder, args.priority)
            print(json.dumps({"id": task_id, "status": "PENDING_APPROVAL", "folder": str(folder)}, ensure_ascii=False))
            return 0
    else:
        folder = args.folder
    result = Controller(folder, lambda msg: print(msg, flush=True)).run()
    print(json.dumps({"status": result, "folder": str(folder)}, ensure_ascii=False))
    return 0 if result == "READY_FOR_REVIEW" else 2


if __name__ == "__main__":
    raise SystemExit(main())
