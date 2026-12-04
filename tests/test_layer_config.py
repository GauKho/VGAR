"""Layer settings shared by scripts/build_graph.py and the served build (spec 2026-11-15 §1)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from vgar.graph.layer_config import (
    LayerConfigs,
    default_resolver_entries,
    default_tsg_entries,
    layer_configs,
    layer_summary,
    prune_runs,
    lsp_config,
    scip_config,
)
from vgar.mcp.host_config import check_host_config

ROOT = Path(__file__).resolve().parents[1]


def test_unset_env_gives_no_layers():
    configs = layer_configs({})
    assert configs == LayerConfigs() and not configs.any_optional
    assert configs.builder_kwargs() == {"tsg": None, "scip": None, "lsp": None, "jarvis": None, "joern": None}


def test_each_variable_enables_its_layer(tmp_path):
    tool = tmp_path / "tool"
    tool.write_text("", encoding="utf-8")
    env = {"VGAR_TSG_EXECUTABLE": str(tool), "VGAR_TSG_TREE_SITTER_DIR": str(tmp_path),
           "VGAR_SCIP_ENTRY": str(tool), "VGAR_NODE": str(tool), "VGAR_LSP_ENTRY": str(tool),
           "VGAR_JARVIS": "1", "VGAR_JARVIS_TIMEOUT": "30", "VGAR_JOERN": "1", "VGAR_JOERN_TIMEOUT": "60"}
    configs = layer_configs(env)
    assert configs.tsg.executable == tool and configs.tsg.tree_sitter_dir == tmp_path
    assert configs.scip.command[0] == str(tool.resolve()) and configs.scip.command[-1] == str(tool.resolve())
    assert configs.lsp.command == (str(tool.resolve()), str(tool.resolve()), "--stdio")
    assert configs.jarvis.timeout_seconds == 30 and configs.joern.timeout_seconds == 60
    assert configs.any_optional


def test_relative_path_rejected():
    with pytest.raises(ValueError):
        layer_configs({"VGAR_SCIP_ENTRY": "relative/index.js"})
    with pytest.raises(ValueError):
        layer_configs({"VGAR_TSG_EXECUTABLE": "tsg", "VGAR_TSG_TREE_SITTER_DIR": "/abs"})


def test_tsg_needs_both_variables(tmp_path):
    with pytest.raises(ValueError):
        layer_configs({"VGAR_TSG_EXECUTABLE": str(tmp_path / "tsg")})


def test_scip_and_lsp_commands_match_build_graph(tmp_path):
    entry, node = tmp_path / "index.js", tmp_path / "node.exe"
    shim = (ROOT / "scripts" / "scip_windows_compat.cjs").resolve()
    scip = scip_config(entry, node=str(node), timeout=120, strict=False, environment=None, native_config=False,
                       import_roots=("src", "lib"), target_only=None, python=None)
    assert scip.command == (str(node.resolve()), "-r", str(shim), str(entry.resolve()))
    assert scip.import_roots == ("src", "lib") and scip.configure_imports is True
    lsp = lsp_config(entry, node=str(node), total_timeout=30, request_timeout=5, max_requests=200, python=None,
                     import_roots=("src", "lib"), strict=False)
    assert lsp.command == (str(node.resolve()), str(entry.resolve()), "--stdio") and lsp.max_requests == 200


def test_layer_summary_ready_off_failed():
    document = {"statistics": {"resolver": {"requested": "scip", "status": "fallback", "reason": "timeout"},
                               "tsg": {"status": "ready", "reason": None},
                               "code_graph": {"status": "failed", "reason": "docker missing"}}}
    configs = LayerConfigs(tsg=object(), scip=object(), joern=object())
    summary = layer_summary(document, configs)
    assert summary["tsg"] == {"status": "ready", "reason": None}
    assert summary["scip"] == {"status": "failed", "reason": "timeout"}
    assert summary["joern"] == {"status": "failed", "reason": "docker missing"}
    assert summary["jarvis"] == {"status": "off", "reason": None} and summary["lsp"]["status"] == "off"


def test_host_config_rejects_relative_layer_path(tmp_path):
    db = tmp_path / "g.db"
    db.write_bytes(b"")
    env = {"VGAR_MCP_AUDIT_LOG": str(tmp_path / "a.jsonl"), "VGAR_REPOSITORY_ROOT": str(tmp_path),
           "VGAR_GRAPH_DATABASE": str(db), "VGAR_TSG_EXECUTABLE": "tsg"}
    problems = check_host_config("graph", env)
    assert any(problem.startswith("VGAR_TSG_EXECUTABLE") for problem in problems)
    del env["VGAR_TSG_EXECUTABLE"]
    assert check_host_config("graph", env) == []



def test_partial_with_every_file_failed_is_failed():
    document = {"statistics": {"tsg": {"status": "partial", "reason": None, "file_count": 2,
                                       "failed_files": [{"path": "a.py"}, {"path": "b.py"}]}}}
    assert layer_summary(document, LayerConfigs(tsg=object()))["tsg"]["status"] == "failed"
    document["statistics"]["tsg"]["failed_files"] = [{"path": "a.py"}]
    assert layer_summary(document, LayerConfigs(tsg=object()))["tsg"]["status"] == "ready"


def _graph_env(tmp_path):
    db = tmp_path / "g.db"
    db.write_bytes(b"")
    return {"VGAR_MCP_AUDIT_LOG": str(tmp_path / "a.jsonl"), "VGAR_REPOSITORY_ROOT": str(tmp_path),
            "VGAR_GRAPH_DATABASE": str(db)}


def test_host_config_rejects_half_tsg_pair(tmp_path):
    env = dict(_graph_env(tmp_path), VGAR_TSG_EXECUTABLE=str(tmp_path / "tsg"))
    assert any("VGAR_TSG_EXECUTABLE" in p and "VGAR_TSG_TREE_SITTER_DIR" in p for p in check_host_config("graph", env))


def test_host_config_rejects_non_numeric_timeout(tmp_path):
    env = dict(_graph_env(tmp_path), VGAR_JOERN="1", VGAR_JOERN_TIMEOUT="abc")
    assert any(p.startswith("VGAR_JOERN_TIMEOUT") for p in check_host_config("graph", env))


# --- Batch 6: SCIP and LSP on by default for the server process (spec 2026-11-24 §4.1) -------------
@pytest.fixture
def runtimes(tmp_path):
    scip, lsp = tmp_path / "scip.js", tmp_path / "lsp.js"
    scip.write_text("", encoding="utf-8")
    lsp.write_text("", encoding="utf-8")
    return scip, lsp


def test_default_entries_point_to_installed_runtimes(runtimes):
    scip, lsp = runtimes
    assert default_resolver_entries({}, scip_runtime=scip, lsp_runtime=lsp) == {
        "VGAR_SCIP_ENTRY": str(scip.resolve()), "VGAR_LSP_ENTRY": str(lsp.resolve())}


@pytest.mark.parametrize("name,entry", [("VGAR_SCIP", "VGAR_SCIP_ENTRY"), ("VGAR_LSP", "VGAR_LSP_ENTRY")])
def test_off_switch_leaves_that_resolver_unset(runtimes, name, entry):
    scip, lsp = runtimes
    assert entry not in default_resolver_entries({name: " OFF "}, scip_runtime=scip, lsp_runtime=lsp)


def test_host_entry_is_kept(runtimes, tmp_path):
    scip, lsp = runtimes
    entries = default_resolver_entries({"VGAR_SCIP_ENTRY": str(tmp_path / "mine.js")}, scip_runtime=scip, lsp_runtime=lsp)
    assert "VGAR_SCIP_ENTRY" not in entries and entries["VGAR_LSP_ENTRY"] == str(lsp.resolve())


def test_missing_runtime_sets_nothing(tmp_path):
    assert default_resolver_entries({}, scip_runtime=tmp_path / "no.js", lsp_runtime=tmp_path / "no2.js") == {}


@pytest.mark.parametrize("status", ["skipped", "not_needed"])
def test_lsp_with_nothing_to_do_is_skipped(status):
    document = {"statistics": {"resolver": {"requested": "scip", "status": "fallback", "reason": "x",
                                            "lsp": {"status": status, "reason": "why"}}}}
    summary = layer_summary(document, LayerConfigs(scip=object(), lsp=object()))
    assert summary["lsp"] == {"status": "skipped", "reason": "why"}


def test_only_lsp_is_not_a_fallback(tmp_path):
    assert layer_configs({"VGAR_LSP_ENTRY": str(tmp_path / "l.js")}).lsp.fallback_only is False


# --- Batch 6: run folders next to the database (spec 2026-11-24 §4.4) ---------------------------------
def test_run_directories_sit_next_to_the_database(tmp_path):
    layers = layer_configs({"VGAR_GRAPH_DATABASE": str(tmp_path / "data" / "g.db"),
                            "VGAR_SCIP_ENTRY": str(tmp_path / "s.js"), "VGAR_LSP_ENTRY": str(tmp_path / "l.js")})
    assert Path(layers.scip.output_directory) == tmp_path / "data" / "scip-runs"
    assert Path(layers.lsp.output_directory) == tmp_path / "data" / "lsp-runs"


@pytest.mark.parametrize("database", [None, "relative/g.db"])
def test_without_an_absolute_database_the_old_directories_stay(tmp_path, database):
    env = {"VGAR_SCIP_ENTRY": str(tmp_path / "s.js"), **({"VGAR_GRAPH_DATABASE": database} if database else {})}
    assert str(layer_configs(env).scip.output_directory) == "artifacts/m1/w7-w8/scip"


def test_prune_runs_keeps_the_three_newest(tmp_path):
    for index in range(5):
        run = tmp_path / f"run{index}"
        run.mkdir()
        (run / "index.scip").write_bytes(b"x")
        os.utime(run, (1_000 + index, 1_000 + index))
    prune_runs(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["run2", "run3", "run4"]
    prune_runs(tmp_path / "missing")   # no error


# --- TSG default (spec 2026-12-01 §5.1) -------------------------------------------------------------
@pytest.fixture
def tsg_runtime(tmp_path):
    exe = tmp_path / "rt" / "bin" / ("tree-sitter-graph.exe" if os.name == "nt" else "tree-sitter-graph")
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (tmp_path / "rt" / "tsdir").mkdir()
    return tmp_path / "rt", exe


def test_tsg_default_points_to_installed_runtime(tsg_runtime):
    root, exe = tsg_runtime
    assert default_tsg_entries({}, runtime=root) == {
        "VGAR_TSG_EXECUTABLE": str(exe.resolve()), "VGAR_TSG_TREE_SITTER_DIR": str((root / "tsdir").resolve())}


def test_tsg_off_switch(tsg_runtime):
    assert default_tsg_entries({"VGAR_TSG": " Off "}, runtime=tsg_runtime[0]) == {}


def test_host_tsg_settings_win(tsg_runtime, tmp_path):
    env = {"VGAR_TSG_EXECUTABLE": str(tmp_path / "mine.exe"), "VGAR_TSG_TREE_SITTER_DIR": str(tmp_path)}
    assert default_tsg_entries(env, runtime=tsg_runtime[0]) == {}


def test_partial_host_tsg_settings_get_no_default(tsg_runtime, tmp_path):
    assert default_tsg_entries({"VGAR_TSG_EXECUTABLE": str(tmp_path / "mine.exe")}, runtime=tsg_runtime[0]) == {}


def test_missing_tsg_runtime_sets_nothing(tmp_path):
    (tmp_path / "rt" / "tsdir").mkdir(parents=True)   # tsdir without the executable
    assert default_tsg_entries({}, runtime=tmp_path / "rt") == {}


def _resolver_env(tmp_path, **extra):
    tool = tmp_path / "tool"
    tool.write_text("", encoding="utf-8")
    return {"VGAR_SCIP_ENTRY": str(tool), "VGAR_LSP_ENTRY": str(tool), "VGAR_NODE": str(tool), **extra}


def test_scip_timeout_defaults_to_600_seconds(tmp_path):
    """Spec 2026-12-02 §5.6: a django-sized SCIP run (110-154 s) fits the default."""
    assert layer_configs(_resolver_env(tmp_path)).scip.timeout_seconds == 600
    assert layer_configs(_resolver_env(tmp_path, VGAR_SCIP_TIMEOUT="45")).scip.timeout_seconds == 45


def test_lsp_limits_default_and_settings(tmp_path):
    """Spec 2026-12-02 §5.7: the LSP limits are host settings with unchanged defaults."""
    lsp = layer_configs(_resolver_env(tmp_path)).lsp
    assert (lsp.total_timeout, lsp.request_timeout, lsp.max_requests) == (30, 5, 200)
    lsp = layer_configs(_resolver_env(tmp_path, VGAR_LSP_TIMEOUT="12.5", VGAR_LSP_REQUEST_TIMEOUT="2",
                                      VGAR_LSP_MAX_REQUESTS="50")).lsp
    assert (lsp.total_timeout, lsp.request_timeout, lsp.max_requests) == (12.5, 2, 50)


@pytest.mark.parametrize("name,value", [("VGAR_LSP_TIMEOUT", "abc"), ("VGAR_LSP_REQUEST_TIMEOUT", "x"),
                                        ("VGAR_LSP_MAX_REQUESTS", "2.5"), ("VGAR_LSP_MAX_REQUESTS", "0")])
def test_bad_lsp_setting_is_named(tmp_path, name, value):
    with pytest.raises(ValueError, match=name):
        layer_configs(_resolver_env(tmp_path, **{name: value}))


def test_needs_full_build_only_for_layers_without_updates():
    """Spec 2026-12-02 §5.4 and LSP §4.5: TSG, SCIP and LSP (alone or as fallback) update incrementally."""
    from vgar.graph.lsp_resolver import LspConfig
    fallback = LspConfig(fallback_only=True)
    assert not LayerConfigs(scip=object()).needs_full_build
    assert not LayerConfigs(scip=object(), lsp=fallback, tsg=object()).needs_full_build
    assert not LayerConfigs(lsp=LspConfig()).needs_full_build
    assert not LayerConfigs(jarvis=object()).needs_full_build and LayerConfigs(joern=object()).needs_full_build
