# WorkSwarm Persistent Memory — Tutorial Companion

## The idea in one paragraph

Most AI agents forget everything when a chat ends. **WorkSwarm** is an agent platform that fixes this by writing what it learns to plain files on your disk (under `~/.jiuwenswarm/`) and reading them back in later sessions. There are five kinds of memory: facts you ask the agent to *remember*, notes it extracts while *coding*, summaries it writes while *idle* ("dreaming"), notes a *team* of agents shares, and lessons that make a *skill* better over time. This repo does not run an agent. It gives you (1) an **inspector script** that shows what the agent has actually saved, (2) **annotated example config** that switches each kind of memory on, and (3) **tests** that check both. Use it to see, step by step, that the memory really works.

```mermaid
flowchart LR
    You([You chat with the agent]) --> Agent["Agent mode"]
    You --> Code["Code mode"]
    You --> Team["Cluster / team mode"]

    Agent -- "Remember that..." --> Mem["memory/*.md<br/>+ memory.db search index"]
    Code -- "after each turn" --> CMem["coding_memory/&lt;project&gt;/"]
    Agent & Code -- "idle, every 4 h" --> Dream["DREAMING.md<br/>consolidated_*.md"]
    Team -- "end of each round" --> TMem["TEAM_MEMORY.md"]
    Agent -- "skill used, then evolved" --> Evo["skills/&lt;name&gt;/evolutions.json"]

    Mem & CMem & Dream & TMem & Evo --> Inspect[["python src/main.py<br/>(read-only inspector)"]]
```

## What is in this repo

| Path | What it is |
|---|---|
| `src/main.py` | The inspector. Reads your WorkSwarm config and workspace, prints what each memory type holds. Never writes anything. |
| `examples/config.yaml` | Annotated config blocks that turn each memory type on. |
| `examples/sample_evolutions.json` | A sample skill-evolution file, in the real format. |
| `examples/workspace_layout.txt` | A tree of where every memory file lives. |
| `tests/smoke_test.py` | 20 offline tests (no server, no API keys). |
| `requirements.txt` | `workswarm`, `PyYAML`, `pytest`. |

## Quick start

## Prerequisites

- Python 3.11, 3.12, or 3.13 (not 3.14)
- [WorkSwarm](https://pypi.org/project/workswarm/) installed and initialized (`jiuwenswarm-init && jiuwenswarm-start`)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # installs WorkSwarm (import name: jiuwenswarm)
jiuwenswarm-init                    # one-time: creates ~/.jiuwenswarm/
jiuwenswarm-start                   # starts the service; Web UI at http://localhost:5173
pytest -q tests/smoke_test.py       # 20 passed
python src/main.py                  # inspect your memory
```

Memory is switched on in `~/.jiuwenswarm/config/config.yaml`. Copy the blocks you need from `examples/config.yaml`, then restart with `jiuwenswarm-stop && jiuwenswarm-start`. To inspect a different directory, run `JIUWENSWARM_HOME=/some/dir python src/main.py`.

## The five kinds of memory

All paths below are relative to `~/.jiuwenswarm/agent/workspace/` unless noted.

### 1. General memory — "Remember this"

**What:** facts and preferences the agent saves when you ask. Agent-mode memory is passive: it writes only when you tell it to.
**Switch:** `modes.agent.memory.enabled: true`

In an Agent-mode chat in the Web UI:

> Remember that I prefer pytest over unittest.

The agent calls its `write_memory` tool and creates a plain Markdown file:

```
memory/code_preference.md      ← "User prefers pytest over unittest."
```

Things to know:
- **The agent picks the file name.** Anything that is not `USER.md`, `MEMORY.md` or a date (`2026-11-17.md`) is saved flat as `memory/<name>.md`. The inspector lists these as *topic files*.
- `USER.md` lives one level up, in the workspace root, not in `memory/`.
- `memory/memory.db` is a SQLite **search index** over these files, so the agent can find them later with a search. It is not a second copy of your data.
- In a new chat, ask "What do I prefer for testing?" and the agent finds the note again.

### 2. Coding memory — notes taken while coding

**What:** in **Code mode**, a helper agent reads each turn after it finishes and saves anything worth keeping about you or the project.
**Switch:** `modes.code.memory.auto_coding_memory: true`

The Web UI sessions in this tutorial run in Agent mode, so run Code mode from the command line (the WorkSwarm service must be running):

```bash
cd /tmp/my_project        # ← see the lowercase-path note below
jiuwenswarm chat --mode code.normal --cwd "$PWD" --project-dir "$PWD" --session demo-1 \
  "For this project, my standing preference is that all tests use pytest with plain assert statements, and never unittest classes."
```

A few seconds after the reply, a file appears:

```
coding_memory/my_project-0639d2620860/
├── MEMORY.md                 ← index (created on every run, even if nothing is saved)
└── user_preferences.md       ← the saved memory
```

```markdown
---
name: user-preferences
description: User's coding preferences
type: user
---

## Coding Preferences
- Prefers using `pytest` with plain `assert` statements
- Avoids using `unittest` classes
```

Each file has a `name`, `description` and a `type` (`user`, `feedback`, `project` or `reference`). The helper decides what is worth saving, so a chat with nothing memorable leaves only the index.

> **Important (Linux):** use a project path made of **lowercase letters only** (for example `/tmp/my_project`, not `/home/me/_WORK_/MyProject`). In workswarm 0.2.8 the helper's sandbox and the agent's tools disagree about the folder name when the path has capitals, so every write is rejected (`Access denied … outside sandbox` in `~/.jiuwenswarm/logs/sys_operation.log`) and only the empty index is left. A symlink does not help.

### 3. Dreaming — memory made while idle

**What:** a background job that re-reads recent chats and writes summaries, like consolidating memory during sleep.
**Switch:** `memory.dreaming.agent.enabled` and `memory.dreaming.code.enabled` (each mode has its own).

- It runs every `interval_seconds` (default 14400 = 4 hours) when the agent is idle.
- It only looks at sessions with at least 4 rounds, and waits for at least 3 new sessions (or sessions older than 7 days). One short chat will not trigger it.
- Output: `memory/DREAMING.md` for Agent mode (max 50 entries), and `coding_memory/consolidated_<hash>.md` for Code mode.
- To test faster: set `interval_seconds: 3600`, or use the `DREAMING_AGENT_ENABLED`, `DREAMING_CODE_ENABLED` and `DREAMING_INTERVAL` environment variables (they override the YAML).

### 4. Team memory — notes a team shares

**What:** in **Cluster mode**, several agents work as a team. The leader writes shared notes that every member can read.
**Switch:** `modes.team.<team>.memory.enabled: true` (off by default)

- File: `~/.jiuwenswarm/.agent_teams/<team>/team-workspace/team-memory/TEAM_MEMORY.md` (or wherever `team_memory_dir` points).
- Capped at about 200 lines. Entries are tagged `[decision]`, `[lesson]`, `[member]` or `[context]`.
- Only persistent teams write it.

### 5. Skill evolution — a skill that learns

**What:** a *skill* is a reusable set of instructions (for example a currency-conversion skill). Evolution records lessons about any skill so it improves with use.
**Switch:** `react.evolution.skill_evolution: true` (`auto_save: false` means you approve each change).

How it works for any skill, in an Agent-mode chat:

1. Use the skill for several turns and give feedback (for example "always show results to 4 decimals and state the date of the data").
2. After about five turns the agent offers: "Would you like to update the Skill…?"
3. Answer yes **and tell it to use `tool_search` to load the evolution tools** (`prepare_skill_evolution`, `evolve_review_task`, `evolve_skill_experiences`). Otherwise it may just call `write_memory`, which saves an unrelated note and does not evolve anything.
4. Approve the **Skill Evolution Approval** card.

What appears on disk:

```
skills/<skill_name>/
├── SKILL.md              ← now ends with an "Evolution Experiences" index table
├── evolutions.json       ← the records
└── evolution/
    └── instructions.md   ← generated view of the records ("do not edit directly")
```

```json
{
  "skill_id": "<skill_name>",
  "entries": [{
    "id": "ev_23960307",
    "source": "user_intent",
    "change": {
      "section": "Instructions",
      "action": "append",
      "content": "…always show results to four decimal places and state the date of the data…",
      "target": "body"
    },
    "applied": false,
    "score": 0.6
  }]
}
```

`applied: false` means the lesson is recorded but not yet merged into `SKILL.md`.

## Reading the inspector

`python src/main.py` shows the switches and what exists on disk (abridged):

```
=== Memory Tier Summary ===
Tier 1 (in-session):   engine=builtin
  agent memory=ON, code memory=ON, auto_coding_memory=ON
Tier 2 (Dreaming):     agent=ON (14400s), code=ON (14400s)
Tier 3 (Team + Skill Evo): team memory[jiuwen_team]=ON, skill_evolution=ON, auto_save=False

=== Memory Files ===
  USER.md: 0 line(s)
  MEMORY.md: 10 line(s)
  DREAMING.md: not yet created
  TEAM_MEMORY.md: not yet created  (…/team-workspace/team-memory/TEAM_MEMORY.md)
  topic files (memory/*.md):
    code_preference.md  (35 B)
  memory.db (search index): present
  coding_memory/: 0 consolidated file(s), 1 project file(s)
    my_project-0639d2620860/user_preferences.md  (240 B) user-preferences [user]
      User's coding preferences

=== Skill Evolution Records ===
  <skill_name>: 1 record(s) (1 pending, 0 applied)
    evolution/: instructions.md
    SKILL.md evolution index: yes
```

"not yet created" is normal: a memory type only produces files after it has been used.

## Key config settings

| Key (in `config.yaml`) | Controls | If missing |
|---|---|---|
| `modes.agent.memory.enabled` | General memory | off |
| `modes.code.memory.enabled` | Code-mode memory tools | on |
| `modes.code.memory.auto_coding_memory` | Coding-memory helper | off |
| `memory.dreaming.agent.enabled` / `.code.enabled` | Dreaming, per mode | off |
| `modes.team.<team>.memory.enabled` | Team memory | off |
| `react.evolution.skill_evolution` | Skill evolution | off |
| `react.evolution.auto_save` | Skip the approval card | off (you approve) |
| `memory.engine` | `builtin`, `external`, `both` or `none` | `builtin` |

WorkSwarm's packaged config uses placeholders like `${MEMORY_ENGINE:-builtin}`. The inspector expands them the same way WorkSwarm does.

## Running the tests

```bash
pytest -q tests/smoke_test.py
```

The 20 tests build small fake workspaces in a temp folder, so they never touch your real `~/.jiuwenswarm/`. They cover each memory type: where files live, how switches and environment overrides are read, the real `evolutions.json` format, and that the example files stay consistent with the code.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Coding memory folder has only `MEMORY.md` | Project path has capital letters. Use an all-lowercase path (see above). |
| "Remember…" does nothing | `modes.agent.memory.enabled` is not `true`, or you did not restart after editing the config. |
| `USER.md` shows 0 lines | The agent only writes it if it chooses that file; most notes go to topic files. This is normal. |
| `DREAMING.md` never appears | Dreaming needs ≥3 new sessions of ≥4 rounds each, plus one interval. |
| "Update the skill?" ends with a plain memory note | The agent did not load the evolution tools. Ask it to use `tool_search` first. |

## Memory Documentation

Full config key reference: [Memory.md](https://github.com/openJiuwen-ai/jiuwenswarm/blob/develop/docs/en/Memory.md)

GitHub repository: [github.com/openJiuwen-ai/jiuwenswarm](https://github.com/openJiuwen-ai/jiuwenswarm)

> **Note:** in the Web UI, memory is controlled through `config.yaml`.

---
