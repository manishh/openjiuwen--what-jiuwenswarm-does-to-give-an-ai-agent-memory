"""Smoke test for the WorkSwarm persistent memory tutorial.

Offline: no model API keys, no running WorkSwarm server. One test (or a
small group) per kind of memory the tutorial covers:

  config          env placeholders, missing file
  Tier 1 general  USER.md / MEMORY.md / topic files / daily / DREAMING.md
  Tier 1 coding   coding_memory/ files + frontmatter
  Tier 2          Dreaming switches and env overrides
  Tier 3 team     TEAM_MEMORY.md location and switch
  Tier 3 skills   evolutions.json format, pending/applied, evolution/ files
  examples        examples/ stay consistent with the code
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest
import yaml

# workswarm installs under the import name jiuwenswarm.
import jiuwenswarm  # noqa: F401

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "src"))
from main import (  # noqa: E402
    check_memory_tier_keys,
    inspect_coding_memory,
    inspect_memory_files,
    inspect_skills,
    list_coding_memory_files,
    list_topic_files,
    load_config,
    parse_evolutions,
    summarize_skill_evolution,
    team_memory_file,
)

ROOT = pathlib.Path(__file__).parent.parent
EXAMPLES = ROOT / "examples"

_UNAVAILABLE_COMMANDS = ("/memory toggle", "/memory status", "/memory edit", "/evolve list")


def _write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _entry(**kw):
    base = {
        "id": "ev_6f2a89c1", "source": "execution_failure",
        "timestamp": "2026-10-15T10:14:23+00:00", "context": "ctx",
        "change": {"section": "Troubleshooting", "action": "append",
                   "content": "Pre-check for detached HEAD", "target": "body"},
        "applied": False, "score": 0.94,
    }
    base.update(kw)
    return base


def test_package_import_name():
    """workswarm installs under the documented jiuwenswarm import name."""
    assert jiuwenswarm is not None


# --------------------------- config ---------------------------------------

def test_load_config_expands_env_placeholders(monkeypatch, tmp_path):
    """The packaged config uses engine: ${MEMORY_ENGINE:-builtin}."""
    cfg = _write(tmp_path / "c.yaml", "memory:\n  engine: ${MEMORY_ENGINE:-builtin}\n")
    monkeypatch.delenv("MEMORY_ENGINE", raising=False)
    assert check_memory_tier_keys(load_config(cfg))["engine"] == "builtin"
    monkeypatch.setenv("MEMORY_ENGINE", "both")
    assert check_memory_tier_keys(load_config(cfg))["engine"] == "both"


def test_load_config_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.yaml")


# --------------------------- Tier 1 switches ------------------------------

def test_tier1_master_switches_read_from_modes(tmp_path):
    cfg = _write(tmp_path / "on.yaml", yaml.dump({"modes": {
        "agent": {"memory": {"enabled": True}},
        "code": {"memory": {"enabled": True, "auto_coding_memory": True}}}}))
    t = check_memory_tier_keys(load_config(cfg))
    assert t["memory_agent_enabled"] and t["memory_code_enabled"] and t["auto_coding_memory"]


def test_tier1_fallbacks_when_keys_absent(tmp_path):
    """Absent keys fall back to: agent OFF, code ON, auto_coding_memory OFF."""
    t = check_memory_tier_keys(load_config(_write(tmp_path / "e.yaml", "{}")))
    assert (t["memory_agent_enabled"], t["memory_code_enabled"], t["auto_coding_memory"]) == (False, True, False)


def test_tier1_string_switch_from_env_is_truthy(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_MEM", "true")
    cfg = _write(tmp_path / "c.yaml", "modes:\n  agent:\n    memory:\n      enabled: ${AGENT_MEM:-false}\n")
    assert check_memory_tier_keys(load_config(cfg))["memory_agent_enabled"] is True


# --------------------------- Tier 2 Dreaming ------------------------------

_DREAM = {"memory": {"dreaming": {
    "agent": {"enabled": True, "interval_seconds": 14400},
    "code": {"enabled": True, "interval_seconds": 14400}}}}


def test_tier2_dreaming_values_read_per_mode(tmp_path):
    t = check_memory_tier_keys(load_config(_write(tmp_path / "c.yaml", yaml.dump(_DREAM))))
    assert t["dreaming_agent_enabled"] and t["dreaming_code_enabled"]
    assert t["dreaming_agent_interval"] == t["dreaming_code_interval"] == 14400


def test_tier2_dreaming_env_overrides_win(monkeypatch, tmp_path):
    cfg = load_config(_write(tmp_path / "c.yaml", yaml.dump(_DREAM)))
    monkeypatch.setenv("DREAMING_AGENT_ENABLED", "false")   # per-mode switch
    monkeypatch.setenv("DREAMING_INTERVAL", "3600")
    t = check_memory_tier_keys(cfg)
    assert t["dreaming_agent_enabled"] is False and t["dreaming_code_enabled"] is True
    assert t["dreaming_agent_interval"] == t["dreaming_code_interval"] == 3600


# --------------------------- Tier 3 team memory ---------------------------

def test_tier3_team_memory_switch():
    assert check_memory_tier_keys({})["team_memory_enabled"] is False
    cfg = {"modes": {"team": {"jiuwen_team": {"memory": {"enabled": True}}}}}
    assert check_memory_tier_keys(cfg)["team_memory_enabled"] is True


def test_tier3_team_memory_path_config_then_default(tmp_path):
    cfg = {"modes": {"team": {"jiuwen_team": {"memory": {"team_memory_dir": "/x/tm/"}}}}}
    assert str(team_memory_file(cfg, tmp_path)) == "/x/tm/TEAM_MEMORY.md"
    assert team_memory_file({}, tmp_path) == (
        tmp_path / "jiuwen_team" / "team-workspace" / "team-memory" / "TEAM_MEMORY.md")


# --------------------------- Tier 1 general memory ------------------------

def test_general_memory_file_locations(tmp_path):
    ws, mem = tmp_path / "workspace", tmp_path / "workspace" / "memory"
    assert all(v is None for v in inspect_memory_files(mem).values())   # nothing exists yet

    _write(mem / "MEMORY.md", "# Memory\n- a\n- b\n")
    _write(ws / "USER.md", "profile\n")                  # workspace root
    _write(mem / "USER.md", "wrong place\n" * 9)         # must be ignored
    _write(mem / "DREAMING.md", "## x\n")
    team = _write(tmp_path / "team" / "TEAM_MEMORY.md", "[decision] x\n[lesson] y\n")
    got = inspect_memory_files(mem, ws, team)
    assert (got["MEMORY.md"], got["USER.md"], got["DREAMING.md"], got["TEAM_MEMORY.md"]) == (3, 1, 1, 2)


def test_general_memory_topic_files_exclude_reserved(tmp_path):
    """Free-named files the agent writes (e.g. instrument.md) are topic files."""
    mem = tmp_path / "memory"
    for name in ("MEMORY.md", "DREAMING.md", "TEAM_MEMORY.md", "instrument.md", "note.txt"):
        _write(mem / name, "x")
    assert list_topic_files(mem) == ["instrument.md"]


# --------------------------- Tier 1 coding memory -------------------------

def _coding_tree(tmp_path):
    cm = tmp_path / "coding_memory"
    proj = cm / "demo-0123456789ab"
    _write(proj / "MEMORY.md", "# index")                 # created even if nothing is saved
    _write(proj / ".workspace", "\n")                     # hidden marker file
    _write(proj / "user_preferences.md",
           "---\nname: user-preferences\ndescription: Prefers pytest\ntype: user\n---\nbody")
    _write(cm / "consolidated_abc.md", "x")               # code-mode Dreaming output
    _write(cm / "concise.md", "no frontmatter")           # written flat by the agent
    return cm


def test_coding_memory_counts_ignore_index_and_marker(tmp_path):
    assert inspect_coding_memory(tmp_path / "missing") is None
    assert inspect_coding_memory(_coding_tree(tmp_path)) == {"consolidated": 1, "project_files": 2}


def test_coding_memory_listing_reads_frontmatter(tmp_path):
    assert list_coding_memory_files(tmp_path / "missing") == []
    items = {i["file"]: i for i in list_coding_memory_files(_coding_tree(tmp_path))}
    assert set(items) == {"user_preferences.md", "consolidated_abc.md", "concise.md"}
    up = items["user_preferences.md"]
    assert (up["location"], up["name"], up["type"], up["description"]) == (
        "demo-0123456789ab", "user-preferences", "user", "Prefers pytest")
    assert items["concise.md"]["location"] == "(root)" and items["concise.md"]["name"] == ""


# --------------------------- Tier 3 skill evolution -----------------------

def test_parse_evolutions_real_format(tmp_path):
    doc = {"skill_id": "s", "entries": [_entry(), _entry(id="b")]}
    parsed = parse_evolutions(_write(tmp_path / "a.json", json.dumps(doc)))
    assert [e["id"] for e in parsed] == ["ev_6f2a89c1", "b"]
    assert parsed[0]["change"]["section"] == "Troubleshooting"


def test_parse_evolutions_bare_array_and_errors(tmp_path):
    assert len(parse_evolutions(_write(tmp_path / "b.json", json.dumps([_entry()])))) == 1
    with pytest.raises(json.JSONDecodeError):
        parse_evolutions(_write(tmp_path / "bad.json", "not json"))
    with pytest.raises(ValueError, match="entries"):
        parse_evolutions(_write(tmp_path / "obj.json", json.dumps({"entries": {"id": "x"}})))


def test_skill_evolution_summary_pending_applied_and_index(tmp_path):
    skill = tmp_path / "currency-converter"
    _write(skill / "evolution" / "instructions.md", "x")
    _write(skill / "SKILL.md", "# s\n<!-- evolution-index-start -->\n<!-- evolution-index-end -->\n")
    _write(skill / "evolutions.json", json.dumps({"skill_id": "currency-converter", "entries": [
        _entry(applied=False), _entry(id="b", applied=True)]}))
    assert summarize_skill_evolution(skill) == {
        "total": 2, "pending": 1, "applied": 1,
        "projection_files": ["instructions.md"], "indexed": True}


def test_inspect_skills_counts_and_handles_missing_projection(tmp_path):
    skills = tmp_path / "skills"
    bare = _write(skills / "bare" / "evolutions.json", json.dumps({"entries": [_entry()]})).parent
    _write(skills / "no-evo" / "SKILL.md", "# nothing")
    assert inspect_skills(skills) == {"bare": 1}
    info = summarize_skill_evolution(bare)
    assert info["projection_files"] == [] and info["indexed"] is False
    assert summarize_skill_evolution(skills / "no-evo") is None


# --------------------------- examples -------------------------------------

def test_examples_match_code():
    cfg = yaml.safe_load((EXAMPLES / "config.yaml").read_text(encoding="utf-8"))
    t = check_memory_tier_keys(cfg)
    assert t["memory_agent_enabled"] and t["memory_code_enabled"] and t["auto_coding_memory"]
    assert t["team_memory_enabled"] and t["dreaming_agent_enabled"] and t["dreaming_code_enabled"]
    assert t["skill_evolution"] is True and t["auto_save"] is False

    entries = parse_evolutions(EXAMPLES / "sample_evolutions.json")
    assert len(entries) == 3
    for e in entries:
        assert {"id", "source", "timestamp", "context", "change", "applied", "score"} <= e.keys()
        assert {"section", "action", "content", "target"} <= e["change"].keys()

    layout = (EXAMPLES / "workspace_layout.txt").read_text(encoding="utf-8")
    for expected in ("USER.md              ← Tier 1: user profile (workspace ROOT",
                     "team-memory/", "memory.db", "evolution/"):
        assert expected in layout
    assert "tool_search" in (EXAMPLES / "config.yaml").read_text(encoding="utf-8")


def test_no_unavailable_slash_commands_advertised():
    """Memory is configured via config.yaml; these commands are not available in the Web UI."""
    body = (ROOT / "src" / "main.py").read_text(encoding="utf-8").split('"""', 2)[2]
    for text in (body, (EXAMPLES / "config.yaml").read_text(encoding="utf-8")):
        for cmd in _UNAVAILABLE_COMMANDS:
            assert cmd not in text
