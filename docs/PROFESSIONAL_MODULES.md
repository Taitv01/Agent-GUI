# Professional modules 02–05 (0.3.0 preview)

This is a staged desktop release, not an OS security boundary or a production multi-tenant orchestrator.

## 02 Execution safeguards
Provider processes use a runtime/provider-specific environment allowlist; unrelated inherited credentials are excluded. GLM requires a validated HTTPS base URL. Agy wildcard permission was removed in foundation; Claude/GLM no longer pre-authorize Bash. Provider-specific native permissions still apply. Custom proxy/environment setups may need adjustment. Existing CLI login files and filesystem are accessible to the user account. Native sandbox/plan modes do not establish a cross-provider OS sandbox. Use trusted repositories and a dedicated low-privilege OS account/VM. Hard timeout is explicitly opt-in for disposable general projects without data writes: --disposable-hard-timeout. It terminates the process group/tree best-effort, cannot contain escaped descendants, and never marks a timed-out operation successful. Data jobs keep soft deadline. Inspect and reconcile unknown outcomes before resume. Raw logs exist while running; known literal environment secrets are redacted after normal process exit, not guaranteed on crash, transformed secrets, prompts or arbitrary agent output. Keep logs private.
Optional GLM vault: install agent-gui[vault], configure a supported OS keyring, run agent-gui vault-migrate --confirm. JSON then stores an empty key and credential_store marker; old backups/history are not erased. Native keyring availability on Windows/Linux must be verified locally. No automatic provider credential migration.

## 03 Queue
SQLite local DB at ~/.agent_gui/queue.sqlite3. Create a new job without running it via agent-gui run --project PATH --task-file task.txt --criteria-file criteria.txt --enqueue --priority 80, or add an existing session request directory using agent-gui queue add PATH --priority 80. Review request; agent-gui queue approve ID --confirm. agent-gui queue run-next executes one approved task, not a background daemon. Atomic claim by priority/FIFO, at most one RUNNING queue task per project. Controller project lock still applies. agent-gui queue list shows status. Paused/failed tasks require reapproval. After crash, RUNNING is not automatically replayed; after manually verifying all processes stopped, use queue reconcile ID --confirm, inspect session and approve again only if safe. Direct CLI and GUI runs remain outside queue approval; never run the same workspace concurrently. Queue only coordinates local jobs, not remote repositories.

## 04 Router
Use agent-gui route inventory.json coding --prefer quality or speed. For CLI run use --router-inventory inventory.json --task-kind coding. Worker model is selected explicitly from inventory; reviewer/final remain user selected. Inventory records are operator-supplied measurements, not live account telemetry. Example:
```json
[{"provider":"codex","model":"YOUR_VERIFIED_MODEL_ID","capabilities":["coding","review"],"available":true,"quota_remaining":5,"latency_ms":1500,"quality":0.8}]
```
Example numbers are illustrative, not real benchmarks. No implicit fallback to unverified models. No token/cost accounting or live quota reservation.

## 05 Dashboard
New third Tkinter tab lists projects, queue priority, status, controller phase, dispatch usage and event tail. Create a session from Tab 01 or add an existing session, approve its scope, run next, refresh and preview routing from inventory. Runs on a worker thread. CLI can manage reconciliation. GUI has no full hard-timeout settings or queue scheduler; direct start remains unchanged. No deployment/push/merge approval enforcement inside native provider process.

## Acceptance
Offline CI exercises policy, local child timeout, queue transitions, router and mocked vault. Live CLI, native keyring, desktop rendering and sandbox isolation require local acceptance. Do not merge before reviewing compatibility and remaining risks.
