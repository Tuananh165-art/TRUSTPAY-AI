# Engineering Skill & Toolchain Inventory (`skill-inventory.md`)

**Date:** 2026-11-28 · **Author:** `specs-docs-lead` (`S00`) · **Workspace:** `d:\1.Cong_Viec\thi\TRUSTPAY-AI`

> [!NOTE]
> Per `TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` §0.2 and `PLAN.md v2.0` §1.2 (`Q09`), this inventory records ONLY tools, binaries, and skills directly verified on this workspace on `2026-11-28`. Missing tools/skills are explicitly noted rather than assumed.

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
| `native_swarm` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\native_swarm` | Multi-agent swarm coordination across `contracts-lead`, `ai-core-llm-lead`, `db-storage-lead`, `specs-docs-lead` (`S00`–`B08`). |
| `swarm_monitor` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\swarm_monitor` | Stall detection for active swarm workers (`S00`–integration). |
| `swarm_narrator` / `swarm_pane` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\swarm_narrator` | Swarm progress narration and UI pane state (`S00`). |
| `run-workflow` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\run-workflow` | Dynamic Python workflow orchestration pattern reference. |
| `agy-customizations` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\agy-customizations` | Workspace rules/skills/plugin discovery conventions. |
| `permissioned-github` | Antigravity Builtin | `C:\Users\anhdu\.gemini\antigravity\builtin\skills\permissioned-github` | Enforces explicit user authorization before any remote push/merge (`S00`–`R01`). |

---

## 3. Master Prompt Reference Skill Families (Manual Discipline Applied)

`TRUSTPAY_AI_MASTER_PROMPT_CODEX.md` §0.2 references external skill families (`Superpowers`, `Matt Pocock Skills`, `pstack`, `github/spec-kit`). Upon local inspection:
- **Status:** None of `Superpowers`, `Matt Pocock Skills`, `pstack`, or `Spec Kit CLI` are installed as workspace/global skills in this environment (`Q09`).
- **Engineering Discipline Applied Manually:** Per §0.2, we apply equivalent Markdown spec-driven discipline (`specs/constitution.md` -> `specs/{001,002}/spec.md` -> `plan.md` -> `tasks.md`), red-green-refactor TDD, tracer-bullet vertical slicing, and strict verification-before-completion **without** claiming those external skills were invoked.
