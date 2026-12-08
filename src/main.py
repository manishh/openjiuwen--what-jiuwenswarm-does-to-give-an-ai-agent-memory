#!/usr/bin/env python3
"""
WorkSwarm Persistent Memory — verification utility.

Reads ~/.jiuwenswarm/config/config.yaml and the workspace files produced by
all three memory write channels to confirm everything is active after a
`jiuwenswarm-start` session.

Usage:
  python src/main.py

Environment variables (all optional):
  JIUWENSWARM_HOME          Override the default ~/.jiuwenswarm/ root.
  MEMORY_ENGINE             Used where config.yaml has engine: ${MEMORY_ENGINE:-builtin}.
  MEMORY_EXTERNAL_PROVIDER  External memory provider name (e.g. mem0).
  EMBED_API_KEY             API key for the embedding endpoint.
  EMBED_API_BASE            Base URL for the embedding endpoint.
  EMBED_MODEL               Embedding model name.
  DREAMING_AGENT_ENABLED    Runtime override for dreaming.agent.enabled.
  DREAMING_CODE_ENABLED     Runtime override for dreaming.code.enabled.
  DREAMING_INTERVAL         Runtime override for both interval_seconds.

Where things live (checked against workswarm 0.2.8 source):
  <ws> = $JIUWENSWARM_HOME/agent/workspace
  <ws>/USER.md                      developer profile (workspace root!)
  <ws>/memory/MEMORY.md             long-term facts
  <ws>/memory/<topic>.md            free-named files the agent writes
  <ws>/memory/daily_memory/*.md     daily logs
  <ws>/memory/DREAMING.md           agent-mode Dreaming output (max 50 entries)
  <ws>/memory/memory.db             SQLite search index over the files above
  <ws>/coding_memory/               code-mode memory (<project>-<hash>/ from
                                    auto_coding_memory; consolidated_*.md from
                                    code-mode Dreaming)
  <home>/.agent_teams/<team>/team-workspace/team-memory/TEAM_MEMORY.md
                                    (or modes.team.<team>.memory.team_memory_dir)
  <ws>/skills/<skill>/evolutions.json   scored records (applied=false until merged)
  <ws>/skills/<skill>/evolution/*.md    per-section view generated from it

In the Web UI, memory is controlled through config.yaml keys, which this
script checks.

Reference:
  https://github.com/openJiuwen-ai/jiuwenswarm/blob/develop/docs/en/Memory.md
"""

import json
import os
import pathlib
import re
import sys
from typing import Any

import yaml  # PyPI: PyYAML

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
# JIUWENSWARM_HOME lets CI or the reviewer point at a fixture directory
# without touching the real ~/.jiuwenswarm/ installation.
_DEFAULT_HOME = pathlib.Path.home() / ".jiuwenswarm"
JIUWENSWARM_HOME = pathlib.Path(os.environ.get("JIUWENSWARM_HOME", _DEFAULT_HOME))

CONFIG_PATH = JIUWENSWARM_HOME / "config" / "config.yaml"
WORKSPACE = JIUWENSWARM_HOME / "agent" / "workspace"
MEMORY_DIR = WORKSPACE / "memory"
CODING_MEMORY_DIR = WORKSPACE / "coding_memory"
SKILLS_DIR = WORKSPACE / "skills"
TEAMS_DIR = JIUWENSWARM_HOME / ".agent_teams"
DEFAULT_TEAM = "jiuwen_team"

# Files in memory/ that are not free-named "topic" files.
_RESERVED_MEMORY_FILES = {"MEMORY.md", "USER.md", "DREAMING.md", "TEAM_MEMORY.md"}


# ---------------------------------------------------------------------------
# Public functions (also imported by the smoke test)
# ---------------------------------------------------------------------------

_ENV_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand_env(value: Any) -> Any:
    """Expand ${VAR} / ${VAR:-default} placeholders, as WorkSwarm does.

    The packaged config.yaml contains e.g. ``engine: ${MEMORY_ENGINE:-builtin}``;
    reading it raw would show the placeholder instead of the effective value.
    Unset or empty variables fall back to the default (or "").
    """
    if isinstance(value, str):
        return _ENV_PLACEHOLDER.sub(
            lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), value
        )
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    return value


def _truthy(value: Any, default: bool = False) -> bool:
    """YAML bool, or the strings true/1/yes (e.g. from an expanded env var)."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


def load_config(config_path: pathlib.Path) -> dict[str, Any]:
    """Load the YAML config at *config_path* with env placeholders expanded.

    Raises FileNotFoundError if the file does not exist so the caller can
    surface a clear error message instead of an AttributeError later.
    """
    with open(config_path, encoding="utf-8") as fh:
        return _expand_env(yaml.safe_load(fh) or {})


def _mode_memory(config: dict[str, Any], mode: str) -> dict[str, Any]:
    node = ((config.get("modes") or {}).get(mode) or {}).get("memory") or {}
    return node if isinstance(node, dict) else {}


def _team_memory_cfg(config: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    teams = (config.get("modes") or {}).get("team") or {}
    name = DEFAULT_TEAM if DEFAULT_TEAM in teams else next(iter(teams), DEFAULT_TEAM)
    node = ((teams.get(name) or {}).get("memory")) or {}
    return name, (node if isinstance(node, dict) else {})


def team_memory_file(config: dict[str, Any], teams_dir: pathlib.Path = TEAMS_DIR) -> pathlib.Path:
    """Path of TEAM_MEMORY.md for the configured team.

    modes.<team>.memory.team_memory_dir when set, otherwise the default
    <teams_dir>/<team>/team-workspace/team-memory/ (agent_teams/paths.py).
    """
    name, node = _team_memory_cfg(config)
    configured = node.get("team_memory_dir")
    base = (
        pathlib.Path(str(configured)).expanduser()
        if configured
        else teams_dir / name / "team-workspace" / "team-memory"
    )
    return base / "TEAM_MEMORY.md"


def _dreaming_enabled(mode: str, node: dict[str, Any]) -> bool:
    env = os.environ.get(f"DREAMING_{mode.upper()}_ENABLED")
    if env is not None:
        return env.lower() in ("true", "1", "yes")
    return _truthy(node.get("enabled"), False)


def _dreaming_interval(node: dict[str, Any]) -> int:
    raw = os.environ.get("DREAMING_INTERVAL", node.get("interval_seconds", 14400))
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return 14400


def check_memory_tier_keys(config: dict[str, Any]) -> dict[str, Any]:
    """Extract the values that govern all three memory tiers.

    Returns a flat dict suitable for assertions in the smoke test.

    Config keys (verified in workswarm 0.2.8):
      memory.engine
      modes.agent.memory.enabled          master switch, agent mode (fallback False; packaged config sets true)
      modes.code.memory.enabled           master switch, code mode  (default True)
      modes.code.memory.auto_coding_memory  extraction sub-agent    (default False)
      memory.dreaming.agent.enabled / interval_seconds   (default off, 14400)
      memory.dreaming.code.enabled  / interval_seconds   (default off, 14400)
      modes.team.<team>.memory.enabled    team memory (default False)
      react.evolution.skill_evolution     (default False)
      react.evolution.auto_save           (default False)
    """
    memory = config.get("memory") or {}
    dreaming = memory.get("dreaming") or {}
    agent_dream = dreaming.get("agent") or {}
    code_dream = dreaming.get("code") or {}
    react = config.get("react") or {}
    evolution = react.get("evolution") or {}
    team_name, team_mem = _team_memory_cfg(config)

    return {
        "engine": memory.get("engine", "builtin"),
        # Tier 1: in-session writes. Master switches live in YAML.
        "memory_agent_enabled": _truthy(_mode_memory(config, "agent").get("enabled"), False),
        "memory_code_enabled": _truthy(_mode_memory(config, "code").get("enabled"), True),
        "auto_coding_memory": _truthy(_mode_memory(config, "code").get("auto_coding_memory"), False),
        # Tier 2: Dreaming sleep-time consolidation daemon (per mode).
        # Env vars win over YAML, exactly as in the Dreaming daemon.
        "dreaming_agent_enabled": _dreaming_enabled("agent", agent_dream),
        "dreaming_agent_interval": _dreaming_interval(agent_dream),
        "dreaming_code_enabled": _dreaming_enabled("code", code_dream),
        "dreaming_code_interval": _dreaming_interval(code_dream),
        # Tier 3: Cluster-mode team memory + Skill Self-Evolution.
        "team_name": team_name,
        "team_memory_enabled": _truthy(team_mem.get("enabled"), False),
        "skill_evolution": _truthy(evolution.get("skill_evolution"), False),
        # auto_save=False means evolution approvals need a user click.
        "auto_save": _truthy(evolution.get("auto_save"), False),
    }


def parse_evolutions(evolutions_path: pathlib.Path) -> list[dict[str, Any]]:
    """Return the entries of an evolutions.json file.

    On-disk format (openjiuwen EvolutionLog / EvolutionRecord):
      {"skill_id": str, "version": str, "updated_at": str,
       "entries": [ {id, source, timestamp, context,
                     change: {section, action, content, target, ...},
                     applied, score, usage_stats?, skill_version?, summary?} ]}

    A bare JSON array of entries is also accepted. Entries are returned
    as-is, unrenamed.
    """
    data = json.loads(evolutions_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        entries = data.get("entries", [])
    else:
        entries = data
    if not isinstance(entries, list):
        raise ValueError(
            f"{evolutions_path}: expected an 'entries' array, got {type(entries).__name__}"
        )
    return entries


def inspect_memory_files(
    memory_dir: pathlib.Path,
    workspace_dir: pathlib.Path | None = None,
    team_memory_path: pathlib.Path | None = None,
) -> dict[str, int | None]:
    """Return {name: line_count} for each known memory file (None = not created).

    *workspace_dir* defaults to the parent of *memory_dir*; USER.md lives
    there, not in memory/. *team_memory_path* is where TEAM_MEMORY.md is
    expected (see team_memory_file); when omitted it is not reported.
    """
    ws = workspace_dir if workspace_dir is not None else memory_dir.parent
    targets: dict[str, pathlib.Path] = {
        "USER.md": ws / "USER.md",
        "MEMORY.md": memory_dir / "MEMORY.md",
        "DREAMING.md": memory_dir / "DREAMING.md",
    }
    if team_memory_path is not None:
        targets["TEAM_MEMORY.md"] = team_memory_path
    result: dict[str, int | None] = {}
    for name, fpath in targets.items():
        result[name] = (
            len(fpath.read_text(encoding="utf-8").splitlines()) if fpath.exists() else None
        )
    return result


def list_topic_files(memory_dir: pathlib.Path) -> list[str]:
    """Free-named memory files the agent wrote (e.g. instrument.md).

    openjiuwen stores any name other than USER.md / MEMORY.md / YYYY-MM-DD.md
    flat as memory/<basename>, so any other *.md here is a topic file.
    """
    if not memory_dir.exists():
        return []
    return sorted(
        p.name for p in memory_dir.glob("*.md")
        if p.is_file() and p.name not in _RESERVED_MEMORY_FILES
    )


def inspect_coding_memory(coding_dir: pathlib.Path) -> dict[str, int] | None:
    """Count coding-memory files, or None if the directory doesn't exist.

    consolidated_*.md  — code-mode Dreaming output (directly in coding_dir)
    project files      — auto_coding_memory output under <project>-<hash>/,
                         excluding each project's MEMORY.md index, which the
                         extractor creates on every run even when it saves nothing.
    """
    if not coding_dir.exists():
        return None
    consolidated = len(list(coding_dir.glob("consolidated_*.md")))
    project = sum(
        1 for p in coding_dir.rglob("*.md")   # skips the hidden .workspace marker
        if p.is_file()
        and p.name != "MEMORY.md"
        and not (p.parent == coding_dir and p.name.startswith("consolidated_"))
    )
    return {"consolidated": consolidated, "project_files": project}


def _read_frontmatter(path: pathlib.Path) -> dict[str, str]:
    """Parse the simple `key: value` frontmatter used by coding-memory files."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta


def list_coding_memory_files(coding_dir: pathlib.Path) -> list[dict[str, Any]]:
    """Describe every coding-memory file (index files excluded).

    Each item: {location, file, size, name, type, description}. *location* is
    the <project>-<hash> folder, or "(root)" for files directly in
    coding_memory/ (consolidated_*.md from Dreaming, or files the agent wrote
    there itself).
    """
    if not coding_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(coding_dir.rglob("*.md")):
        if p.name == "MEMORY.md":
            continue
        rel = p.relative_to(coding_dir)
        meta = _read_frontmatter(p)
        items.append({
            "location": rel.parts[0] if len(rel.parts) > 1 else "(root)",
            "file": p.name,
            "size": p.stat().st_size,
            "name": meta.get("name", ""),
            "type": meta.get("type", ""),
            "description": meta.get("description", ""),
        })
    return items


def _fmt_size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


def inspect_skills(skills_dir: pathlib.Path) -> dict[str, int]:
    """Return {skill_name: evolution_count} for every skill with an evolutions.json.

    Location: <workspace>/skills/<skill_name>/evolutions.json
    """
    result: dict[str, int] = {}
    if not skills_dir.exists():
        return result
    for skill_path in sorted(skills_dir.iterdir()):
        evo_file = skill_path / "evolutions.json"
        if evo_file.is_file():
            try:
                result[skill_path.name] = len(parse_evolutions(evo_file))
            except (json.JSONDecodeError, ValueError) as exc:
                print(f"  Warning: could not parse {evo_file}: {exc}", file=sys.stderr)
    return result


def summarize_skill_evolution(skill_dir: pathlib.Path) -> dict[str, Any] | None:
    """Describe one skill's evolution state, or None if it has no evolutions.json.

    Returns {total, pending, applied, projection_files, indexed}:
      pending / applied  entries with applied == False / True. New records start
                         pending; mark_records_applied sets applied when they are
                         merged into SKILL.md (Skills page > Rebuild Skill).
      projection_files   evolution/*.md files WorkSwarm generates per section
                         from evolutions.json ("do not edit directly").
      indexed            SKILL.md contains the <!-- evolution-index-start --> block
                         that points the agent at those files.
    """
    evo_file = skill_dir / "evolutions.json"
    if not evo_file.is_file():
        return None
    entries = parse_evolutions(evo_file)
    applied = sum(1 for e in entries if e.get("applied") is True)
    evo_dir = skill_dir / "evolution"
    projections = sorted(p.name for p in evo_dir.glob("*.md")) if evo_dir.is_dir() else []
    skill_md = skill_dir / "SKILL.md"
    indexed = skill_md.is_file() and "<!-- evolution-index-start -->" in skill_md.read_text(
        encoding="utf-8", errors="replace"
    )
    return {
        "total": len(entries),
        "pending": len(entries) - applied,
        "applied": applied,
        "projection_files": projections,
        "indexed": indexed,
    }


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def _onoff(flag: bool) -> str:
    return "ON" if flag else "OFF"


def _print_tier_summary(tiers: dict[str, Any]) -> None:
    """Print a human-readable summary of the three memory tier states."""
    print("=== Memory Tier Summary ===")
    print(f"Tier 1 (in-session):   engine={tiers['engine']}")
    print(
        f"  agent memory={_onoff(tiers['memory_agent_enabled'])}, "
        f"code memory={_onoff(tiers['memory_code_enabled'])}, "
        f"auto_coding_memory={_onoff(tiers['auto_coding_memory'])}"
    )
    print("  Set modes.agent.memory.enabled / modes.code.memory.enabled /")
    print("  modes.code.memory.auto_coding_memory in config.yaml, then restart.")
    print(
        f"Tier 2 (Dreaming):     "
        f"agent={_onoff(tiers['dreaming_agent_enabled'])} "
        f"({tiers['dreaming_agent_interval']}s), "
        f"code={_onoff(tiers['dreaming_code_enabled'])} "
        f"({tiers['dreaming_code_interval']}s)"
    )
    print("  Set memory.dreaming.agent/code.enabled: true (each mode is separate).")
    print(
        f"Tier 3 (Team + Skill Evo): "
        f"team memory[{tiers['team_name']}]={_onoff(tiers['team_memory_enabled'])}, "
        f"skill_evolution={_onoff(tiers['skill_evolution'])}, "
        f"auto_save={tiers['auto_save']}"
    )
    print("  Set modes.team.<team>.memory.enabled and react.evolution.skill_evolution: true.")
    print("  Evolve: ask the agent to run a skill evolution (it must load the")
    print("  evolution tools via tool_search); merge with Skills > Rebuild Skill.")


def main() -> int:
    """Verify memory configuration and report workspace state."""
    if not CONFIG_PATH.exists():
        print(
            f"Config not found at {CONFIG_PATH}.\n"
            "Run jiuwenswarm-init to create it, then jiuwenswarm-start to boot the server.",
            file=sys.stderr,
        )
        return 1

    try:
        config = load_config(CONFIG_PATH)
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to load config: {exc}", file=sys.stderr)
        return 1

    tiers = check_memory_tier_keys(config)
    _print_tier_summary(tiers)

    # --- Workspace: memory files ---
    print("\n=== Memory Files ===")
    team_path = team_memory_file(config)
    mem_files = inspect_memory_files(MEMORY_DIR, WORKSPACE, team_path)
    for filename, line_count in mem_files.items():
        where = f"  ({team_path})" if filename == "TEAM_MEMORY.md" else ""
        status = "not yet created" if line_count is None else f"{line_count} line(s)"
        print(f"  {filename}: {status}{where}")
    topics = list_topic_files(MEMORY_DIR)
    if topics:
        print("  topic files (memory/*.md):")
        for name in topics:
            print(f"    {name}  ({_fmt_size((MEMORY_DIR / name).stat().st_size)})")
    else:
        print("  topic files (memory/*.md): none yet")
    db = MEMORY_DIR / "memory.db"
    print(f"  memory.db (search index): {'present' if db.exists() else 'not yet created'}")

    coding = inspect_coding_memory(CODING_MEMORY_DIR)
    if coding is None:
        print("  coding_memory/: not yet created")
    else:
        print(
            f"  coding_memory/: {coding['consolidated']} consolidated file(s), "
            f"{coding['project_files']} project file(s)"
        )
        for item in list_coding_memory_files(CODING_MEMORY_DIR):
            label = item["name"] or item["file"]
            kind = f" [{item['type']}]" if item["type"] else ""
            print(f"    {item['location']}/{item['file']}  ({_fmt_size(item['size'])}) {label}{kind}")
            if item["description"]:
                print(f"      {item['description']}")

    # --- Workspace: skill evolution records ---
    print("\n=== Skill Evolution Records ===")
    skill_counts = inspect_skills(SKILLS_DIR)
    if not skill_counts:
        print(
            "  No evolutions.json files found.\n"
            "  Enable react.evolution.skill_evolution: true and use a Skill to populate them."
        )
    else:
        for skill_name, count in skill_counts.items():
            info = summarize_skill_evolution(SKILLS_DIR / skill_name) or {}
            print(
                f"  {skill_name}: {count} record(s) "
                f"({info.get('pending', count)} pending, {info.get('applied', 0)} applied)"
            )
            if info.get("projection_files"):
                print(f"    evolution/: {', '.join(info['projection_files'])}")
            print(f"    SKILL.md evolution index: {'yes' if info.get('indexed') else 'no'}")
            entries = parse_evolutions(SKILLS_DIR / skill_name / "evolutions.json")
            if entries:
                e = entries[-1]
                change = e.get("change") or {}
                preview = str(change.get("content", "(none)"))[:80].replace("\n", " ")
                print(
                    f"    Latest: id={e.get('id')} source={e.get('source')} "
                    f"score={e.get('score')} applied={e.get('applied')} "
                    f"timestamp={e.get('timestamp')}"
                )
                print(
                    f"    Patch: section={change.get('section')} "
                    f"action={change.get('action')} target={change.get('target')}"
                )
                print(f"    Content preview: {preview}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
