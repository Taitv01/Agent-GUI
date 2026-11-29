# Agent-GUI 2.0 — foundation audit

Base: c32b08057e522fb96ae17c825ad1c1c564ef9bf3. This is the first hardening increment (package 0.2.0), not a production-ready 2.0 release.

| Finding | Severity | Status |
|---|---|---|
| Controller loads state before acquiring project lock; a stale controller can repeat a completed job | High | Reload request/state under OS lock |
| Unlimited failed dispatches across resumes | High | Persistent reservation and configurable call budget |
| Agy worker automatically allowed command(*) | High | Remove wildcard; actual native CLI policy must be verified |
| Provider settings stored as plaintext; temporary file previously used predictable name | High | Unique temp and restrictive POSIX file mode; Windows ACL / credential vault outstanding |
| CLI deadline is soft, and native subprocesses may hang indefinitely | High | Outstanding; do not forcibly terminate data transactions without explicit design |
| Provider permissions do not establish an OS sandbox; reviewer writes to general code are not independently detected | High | Outstanding |
| Agents inherit environment and may read local secrets; raw stdout/stderr can contain sensitive content | High | Outstanding; use trusted workspaces and scoped credentials |
| Results/evidence paths can be self-reported, state lives inside agent workspace | High | Schema validation improved; evidence verification and external state storage outstanding |
| Ping treated BLOCKED as healthy | Medium | Fixed |
| No portable automated CI | Medium | Linux/Windows × Python 3.10/3.13 |
| No multi-project queue, cost tracking or parallel DAG | Medium | Future increments |

## Operating model

Existing Tkinter GUI and CLI retain Worker → Reviewer → Final and resume behavior. New sessions have a default budget of 30 agent dispatches (CLI flag --max-agent-calls 1..100). A reservation is persisted before invocation; unsuccessful and interrupted attempts count. A legacy session starts at zero for new dispatches; historic usage cannot be reconstructed. Exhaustion is terminal LIMIT_REACHED; inspect the session and create a new job to extend. The budget counts calls, not tokens, money or provider-side retries. Attempt timing/status are persisted in state.json; DISPATCHED with no finish means unknown outcome, not proof of completion. No automatic replay is guaranteed safe after a crash.

The soft deadline remains unchanged for data transaction safety. Native provider permissions and prompts are not a security boundary. Do not run against untrusted repositories or with unrestricted credentials. Keep logs private. Provider settings are still plaintext; Unix temporary files use owner-only permissions, Windows depends on account ACLs. Agy may now require explicit CLI permissions or report blocked instead of auto-executing shell commands.

## Next acceptance gates

1. Verify Windows desktop and each installed live CLI with user-authorized accounts.
2. Isolate agent worktrees, environment and durable controller storage; read-only reviewer enforcement and evidence hashes.
3. Design explicit cancellation (process tree, transaction recovery) and bounded deadline, separate from safe pause.
4. Persistent project queue, dependency graph, resource budgets and structured provider usage.
5. Human approval gate for deployment, push/merge, destructive commands and external side effects.

CI uses fake agents and does not validate provider API compatibility, real billing or interactive GUI rendering.
