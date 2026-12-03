# Engineering Skill & Toolchain Inventory (`skill-inventory.md`)

**Date:** 2026-12-01 · **Author:** `M1/M2 execution` (`S00`) · **Workspace:** `F:\TRUSTPAY AI`

> [!NOTE]
> Per `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` §0.2 and `PLAN.md v2.0` §1.2 (`Q09`), versioned sections are dated snapshots. Missing tools/skills are explicitly noted rather than assumed; no global install or machine-wide setting was changed.

## 0. Current Checkout Snapshot (2026-12-01)

Workspace: `F:\TRUSTPAY AI`, branch `main`, HEAD `ad99c6c`. User confirmed no D: drive is available. Test caches and artifacts for this run use ignored `F:\TRUSTPAY AI\.cache`; `AGENTS.md` still documents D:-only paths, so the current cache fallback is a recorded workspace-specific deviation, not a change to machine policy.

| Tool | Observed Version / Path | Status | Notes |
|---|---|---|---|
| **Node.js** | `v22.14.0` at `.cache/toolchain/node-v22.14.0/node-v22.14.0-win-x64/node.exe` | Verified locally | Official archive SHA-256 verified; no global Node installation changed. Web typecheck, Vitest, and Next build passed with this runtime. |
| **Corepack / pnpm** | Corepack `0.31.0`, pnpm `10.11.0` | Partial | Exact pnpm binary runs under Node 22.14.0. `corepack pnpm --version` attempted the npm registry and failed `ECONNREFUSED`; do not treat a frozen install as verified. |
| **Python / uv** | Project venv Python `3.12.13`; uv `0.11.13` | Available | Python satisfies `>=3.11,<3.13`; uv cache is redirected into workspace `.cache`. |
| **Docker / Go / ffmpeg / Supabase CLI** | Docker Engine `28.5.1` (elevated shell); Go `1.26.10`; ffmpeg `8.1.1`; Supabase CLI not found | Partial | Unprivileged Docker pipe access is denied; read-only inspection showed existing `naifarm-live-qa` containers, which were not used or changed. Mock/memory does not need Docker, Postgres/Compose verification does. |
| **pstack / Spec Kit CLI** | `pstack` and `specify` not found on PATH | Not installed | Do not assume either tool was invoked. |

## 0.1. Workspace Skills Verified

| Skill | Source / Path | Lock metadata | Local `SKILL.md` SHA-256 | Use / limits |
|---|---|---|---|---|
| `supabase` | `skills-lock.json`: `supabase/agent-skills`, `skills/supabase/SKILL.md`; local `.agents/skills/supabase/SKILL.md` | `af1844ade632808fc0c15cf2db87daf3b2431c5262dc8a0c3ea7d70880fadf91` | `44f4cfefb57751abf9288fb2920de621c748964de1301db627dea725e187bccf` | Read before Supabase/Auth/RLS/CLI changes; discover CLI syntax with `--help`; keep exposed-schema RLS and role grants explicit. |
| `supabase-postgres-best-practices` | `skills-lock.json`: `supabase/agent-skills`, `skills/supabase-postgres-best-practices/SKILL.md`; local `.agents/skills/supabase-postgres-best-practices/SKILL.md` | `128fac78002d916c8ca908245d398e634f540d8bcf20915b2b2359aeb18eba59` | `4d7d1bd60f2ad7fd0d510269279519059dcc630d832f4c241d90735244c70525` | Apply before PostgreSQL schema, migration, RLS, vector, or query changes; no DB changes are claimed by inventory verification. |
| `writing-plans` | `C:\Users\hoang\.agents\skills\writing-plans\SKILL.md` | Agent-root skill | Not hashed in this inventory | The current implementation plan already exists at `.hermes/plans/...`; do not create a parallel tracker. |
| `test-driven-development` | `C:\Users\hoang\.agents\skills\test-driven-development\SKILL.md` | Agent-root skill | Not hashed in this inventory | For code tasks: add the regression test, demonstrate the expected red result, make the smallest fix, then rerun target and neighboring suites. |
| `code-review` | `C:\Users\hoang\.agents\skills\code-review\SKILL.md` | Agent-root skill | Not hashed in this inventory | Its workflow requires parallel review agents. Two independent agents reviewed the P04 documentation changes; no review is claimed for other tasks until separately performed. |

Use `STATUS.md` and the supplied `.hermes` plan as the only task trackers. `skills-lock.json` records package-level `computedHash`; the SHA-256 column above is the separately measured local `SKILL.md` file hash, so the two values are intentionally not compared as if they had the same scope.

---

## 1. Verified Local Host Toolchain (2026-11-28)

| Tool | Observed Version / Path | Status | Notes / Impact on M1+M2 |
|---|---|---|---|
| **Node.js** | `v22.14.0` | Verified | Available on PATH (note: `PLAN.md` v1/v2 mentioned earlier `v24.22.1` host). |
| **Corepack / pnpm** | Corepack `0.31.0`, pnpm `10.11.0` | Verified | Available for `apps/web` and root workspace. |
| **Python (uv managed)** | `cpython-3.12.12` at `D:\antigravity\.local\uv-python\cpython-3.12.12-windows-x86_64-none\python.exe` | Verified | Matches `services/ai/pyproject.toml` (`requires-python = ">=3.11,<3.13"`). |
| **Python (system)** | `Python 3.13.11` (PATH), `Python 3.11.4` (`AppData\Local\Programs\Python\Python311`) | Verified | Use `uv` with `D:\antigravity\.local\uv-python\...` and `services/ai\.venv` per D-drive policy. |
| **uv** | `0.9.17 (2b5d65e61 2025-12-09)` | Verified | Used to lock & sync `services/ai/uv.lock`. |
| **Docker CLI / Compose** | Docker `29.0.1`, Compose `v2.40.3-desktop.1` | CLI only; **Engine Offline** | `docker info` failed: `npipe:////./pipe/dockerDesktopLinuxEngine` not running. Triggers zero-Docker `MemoryRepository` parity design. |
| **Go / ffmpeg / Supabase CLI** | Not found on PATH in this shell | **Missing on PATH** | Go belongs to M3; `ffmpeg` absence makes `[media-ml]` optional with graceful fallback in `services/ai`. |

---

## 2. Installed Antigravity Skills Verified on Disk

Inspected directories `C:\Users\anhdu\.gemini\antigravity\builtin\skills\` and `C:\Users\anhdu\.gemini\config\skills\`:

| Skill Name | Source / Origin | Exact Path on Disk | Purpose & Stage Applied |
|---|---|---|---|
| `native_swarm` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\native_swarm` | Multi-agent swarm coordination across 14 M1/M2 specialist leads & verifiers in 3 waves (`S00`–`B08`). |
| `swarm_monitor` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\swarm_monitor` | Stall detection for active swarm workers (`S00`–verification). |
| `swarm_pane` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\swarm_pane` | Swarm UI Overview `plan.json` & screenshot timeline coordination (`S00`–`B08`). |
| `run-workflow` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\run-workflow` | Dynamic Python workflow orchestration pattern reference. |
| `agy-customizations` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\agy-customizations` | Workspace rules/skills/plugin discovery conventions. |
| `permissioned-github` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\permissioned-github` | Enforces explicit user authorization before any remote push/merge (`S00`–`R01`). |

---

## 3. Master Prompt Reference Skill Families (Manual Discipline Applied)

`TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` §0.2 references external skill families (`Superpowers`, `Matt Pocock Skills`, `pstack`, `github/spec-kit`). Upon local inspection:
- **Status:** None of `Superpowers`, `Matt Pocock Skills`, `pstack`, or `Spec Kit CLI` are installed as workspace/global skills in this environment (`Q09`).
- **Engineering Discipline Applied Manually:** Per §0.2, we apply equivalent Markdown spec-driven discipline (`specs/constitution.md` -> `specs/{001,002}/spec.md` -> `plan.md` -> `tasks.md`), red-green-refactor TDD, tracer-bullet vertical slicing, and strict verification-before-completion **without** claiming those external skills were invoked.
