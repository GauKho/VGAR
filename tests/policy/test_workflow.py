"""Host integration contracts. CPU only; no fake runtime backend is shipped."""
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import zipfile

import pytest

from vgar_policy.config import PolicyConfig, write_json
from vgar_policy.handoff import validate_handoff
from vgar_policy.install import install
from vgar_policy.workflow import WorkflowConfig, export_session, launch_coding, opencode_environment, run_workflow


CODE = "def target():\n    return 1\n"


@pytest.fixture
def host(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "sample.py").write_text(CODE, encoding="utf-8")
    policy = PolicyConfig(source_root=str(Path(__file__).resolve().parents[2]), repo_root=str(repo),
        runtime_root=str(tmp_path / "runtime"), worker_python=sys.executable, mcp_python=sys.executable,
        model_path=str(tmp_path / "NO_WEIGHTS"), adapter_path=str(tmp_path / "NO_ADAPTER"),
        model_revision="cpu-test", adapter_sha256="0" * 64)
    write_json(tmp_path / "policy.json", policy.model_dump())
    write_json(tmp_path / "opencode.json", {"model": "opencode/fixed-coding-model", "mcp": {"servers": {"original": {}}}})
    config = WorkflowConfig(policy_config=str(tmp_path / "policy.json"), opencode_binary=sys.executable,
        opencode_config=str(tmp_path / "opencode.json"), coding_model="opencode/fixed-coding-model",
        xdg_data_home=str(tmp_path / "provider-data"), xdg_cache_home=str(tmp_path / "cache"))
    result = {"stop_reason": "MODEL_FINAL", "answer_received": True, "fallback_required": False,
        "warnings": [], "metrics": {"tool_errors": 0}, "graph_version": "cpu-snapshot",
        "files": [{"path": "sample.py", "evidence_ids": ["E1"]}],
        "functions": [{"path": "sample.py", "symbol": "sample.target", "kind": "function",
                       "node_id": "vgar:repo:python:function:sample.py:sample.target", "evidence_ids": ["E1"]}],
        "evidence": [{"id": "E1", "path": "sample.py", "lines": [1, 2], "snippet": CODE.rstrip(),
                      "node_id": None, "source_sha256": hashlib.sha256((repo / "sample.py").read_bytes()).hexdigest()}]}
    return config, policy, result


async def no_export(*_):
    return {"session_exported": False, "reason": "CPU_TEST"}


def test_off_skips_retriever_weights_and_forwards_issue_verbatim(host):
    config, policy, _ = host
    seen = []
    async def must_not_retrieve(*_):
        pytest.fail("OFF must not start retrieval or touch missing weights")
    async def coding(c, p, run, prompt):
        seen.append((c.coding_model, p.repo_root, prompt))
        return 0
    issue = "Original issue\nKeep whitespace.\n"
    run, summary = asyncio.run(run_workflow(config, issue, "off", retriever=must_not_retrieve,
        coding=coding, exporter=no_export, progress=False))
    assert seen == [(config.coding_model, policy.repo_root, issue)]
    assert summary["handoff_state"] == "DISABLED" and summary["coding_started"]
    assert not (run / "retrieval.json").exists()
    assert not (Path(policy.repo_root) / "opencode.json").exists()
    assert (run / "summary.json").is_file() and run.with_suffix(".zip").is_file()


def test_on_retrieves_once_then_forwards_verified_context_and_preserves_result(host):
    config, policy, result = host
    calls = []
    original = copy.deepcopy(result)
    async def retrieve(p, config_path, issue):
        calls.append("retrieve")
        return result
    async def coding(c, p, run, prompt):
        calls.append("coding")
        assert c.coding_model == config.coding_model
        assert prompt.startswith("Find target\n")
        packed = json.loads(prompt[prompt.index("\n{") + 1:])
        assert packed["evidence"][0]["snippet"] == CODE.rstrip()
        assert "NOT been evaluated" in prompt
        return 0
    run, summary = asyncio.run(run_workflow(config, "Find target", "on", retriever=retrieve,
        coding=coding, exporter=no_export, progress=False))
    assert calls == ["retrieve", "coding"]
    assert summary["handoff_state"] == "HANDOFF_SUPPLIED"
    assert summary["repair_correctness"] == summary["handoff_used_by_coding"] == "NOT_EVALUATED"
    assert json.loads((run / "retrieval.json").read_text()) == original == result


@pytest.mark.parametrize("bad", [None, {}, {"fallback_required": True, "status": "ERROR"},
    {"fallback_required": False, "answer_received": True, "files": [], "functions": []}])
def test_malformed_or_failed_retrieval_falls_back_to_original_coding(host, bad):
    config, _, _ = host
    prompts = []
    async def retrieve(*_):
        return bad
    async def coding(c, p, run, prompt):
        prompts.append(prompt)
        return 0
    _, summary = asyncio.run(run_workflow(config, "Original task", "on", retriever=retrieve,
        coding=coding, exporter=no_export, progress=False))
    assert summary["handoff_state"] == "FALLBACK"
    assert len(prompts) == 1 and prompts[0].startswith("Original task\n")
    assert "original VGAR tools" in prompts[0]


def test_source_changed_after_retrieval_is_not_handed_to_coding(host):
    config, policy, result = host
    async def retrieve(*_):
        (Path(policy.repo_root) / "sample.py").write_text("def target():\n    return 2\n", encoding="utf-8")
        return result
    async def coding(c, p, run, prompt):
        assert CODE.rstrip() not in prompt
        return 0
    _, summary = asyncio.run(run_workflow(config, "Find target", "on", retriever=retrieve,
        coding=coding, exporter=no_export, progress=False))
    assert summary["fallback_reasons"] == ["SOURCE_CHANGED"]


@pytest.mark.parametrize("change", ["reference", "range", "snippet", "escape", "duplicate", "hash", "class"])
def test_reject_bad_evidence_contract(host, change):
    _, policy, result = host
    result = copy.deepcopy(result)
    item = result["evidence"][0]
    if change == "reference":
        result["functions"][0]["evidence_ids"] = ["missing"]
    elif change == "range":
        item["lines"] = [2, 1]
    elif change == "snippet":
        item["snippet"] = "invented source"
    elif change == "escape":
        item["path"] = result["files"][0]["path"] = result["functions"][0]["path"] = "../outside.py"
    elif change == "duplicate":
        result["evidence"].append(copy.deepcopy(item))
    elif change == "class":
        result["functions"][0]["kind"] = "class"
    else:
        item["source_sha256"] = "0" * 64
    assert validate_handoff(result, Path(policy.repo_root), "function")["state"] == "FALLBACK"


def test_oversized_handoff_falls_back_without_silent_source_truncation(host):
    _, policy, result = host
    assert validate_handoff(result, Path(policy.repo_root), "function", max_bytes=100)["reasons"] == ["HANDOFF_CONTEXT_BUDGET"]


def test_cancelled_retrieval_never_starts_coding_and_saves_receipt(host):
    config, policy, _ = host
    async def retrieve(*_):
        raise asyncio.CancelledError
    async def coding(*_):
        pytest.fail("Cancellation must not launch coding")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run_workflow(config, "Find target", "on", retriever=retrieve, coding=coding, progress=False))
    run = next((Path(policy.runtime_root) / "workflows").iterdir())
    assert json.loads((run / "summary.json").read_text())["status"] == "CANCELLED"
    assert run.with_suffix(".zip").is_file()


def test_context_env_uses_frozen_config_and_isolated_session_without_serializing_secrets(host, monkeypatch, tmp_path):
    config, _, _ = host
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"model":"wrong"}')
    monkeypatch.setenv("OPENCODE_DB", "old.db")
    run = tmp_path / "new-run"
    write_json(run / "opencode-config.json", {"model": config.coding_model})
    env = opencode_environment(config, run)
    assert "OPENCODE_CONFIG_CONTENT" not in env
    assert env["OPENCODE_DB"] == str(run / "opencode.db")
    assert env["OPENCODE_CONFIG"] == str(run / "opencode-config.json")


def test_session_export_failure_does_not_erase_retrieval_or_claim_repair_correct(host):
    config, _, result = host
    async def retrieve(*_):
        return result
    async def coding(*_):
        return 0
    async def export(*_):
        raise RuntimeError("export unavailable")
    run, summary = asyncio.run(run_workflow(config, "Find target", "on", retriever=retrieve,
        coding=coding, exporter=export, progress=False))
    assert summary["status"] == "CODING_EXITED" and "session_export_error" in summary
    with zipfile.ZipFile(run.with_suffix(".zip")) as archive:
        assert "workflow/retrieval.json" in archive.namelist()
    assert summary["repair_correctness"] == "NOT_EVALUATED"


def test_install_is_external_preserves_repo_and_refuses_overwrite(host, tmp_path):
    config, policy, _ = host
    repo = Path(policy.repo_root)
    before = {p.name: p.read_bytes() for p in repo.iterdir()}
    output = tmp_path / "profile"
    installed = install(Path(config.policy_config), repo, output, Path(sys.executable))
    assert {p.name: p.read_bytes() for p in repo.iterdir()} == before
    coding = json.loads(Path(installed.opencode_config).read_text())
    assert set(coding["mcp"]["servers"]) == {"vgar-graph", "vgar-repository", "vgar-execution"}
    assert coding['plugins'] == [str(Path(policy.source_root) / 'src/vgar_policy/opencode_plugin')]
    with pytest.raises(FileExistsError):
        install(Path(config.policy_config), repo, output, Path(sys.executable))
    assert (output / "start.ps1").is_file()


def test_prepare_only_does_not_start_opencode(host):
    config, _, result = host
    async def retrieve(*_):
        return result
    async def coding(*_):
        pytest.fail("prepare-only must not start coding")
    _, summary = asyncio.run(run_workflow(config, "Find target", "on", retriever=retrieve,
        coding=coding, prepare_only=True, progress=False))
    assert summary["status"] == "PREPARED_ONLY" and not summary["coding_started"]


def test_project_override_is_rejected_before_retrieval(host):
    config, policy, _ = host
    (Path(policy.repo_root) / "opencode.json").write_text('{}')
    with pytest.raises(ValueError, match="override"):
        asyncio.run(run_workflow(config, "task", "off", progress=False))


def test_retriever_exception_falls_back_once_with_error_receipt(host):
    config, _, _ = host
    calls = []
    async def retrieve(*_):
        calls.append("retrieve")
        raise RuntimeError("test worker startup failure")
    async def coding(c, p, run, prompt):
        calls.append("coding")
        assert "original VGAR tools" in prompt
        return 0
    run, summary = asyncio.run(run_workflow(config, "task", "on", retriever=retrieve,
        coding=coding, exporter=no_export, progress=False))
    assert calls == ["retrieve", "coding"] and summary["handoff_state"] == "FALLBACK"
    assert json.loads((run / "retrieval.json").read_text())["stop_reason"] == "RETRIEVAL_HOST_ERROR"


@pytest.mark.parametrize("mutate", ["metrics", "warnings", "files", "reason"])
def test_malformed_success_envelope_is_rejected(host, mutate):
    _, policy, result = host
    result = copy.deepcopy(result)
    if mutate == "metrics":
        result["metrics"] = []
    elif mutate == "warnings":
        result["warnings"] = "not-a-list"
    elif mutate == "files":
        result["files"] = None
    else:
        result["stop_reason"] = "UNRECOGNIZED"
    assert validate_handoff(result, Path(policy.repo_root), "function")["state"] == "FALLBACK"


def test_session_export_uses_real_pipes_and_preserves_separate_token_counters(host, monkeypatch, tmp_path):
    config, policy, _ = host
    real_spawn = asyncio.create_subprocess_exec
    session = {"info": {"id": "cpu-session", "model": {"id": "fixed-coding-model", "providerID": "opencode"},
        "tokens": {"input": 10, "output": 3, "reasoning": 2, "cache": {"read": 15, "write": 0}}},
        "messages": [{"type": "assistant", "content": [
            {"type": "tool", "name": "vgar-repository_read_file", "state": {"status": "completed"}},
            {"type": "tool", "name": "shell", "state": {"status": "error"}}]}]}
    async def cpu_cli(*args, **kwargs):
        payload = [{"id": "cpu-session"}] if "list" in args else session
        # Start an actual CPU process with the same pipe configuration. This
        # catches communicate(input=...) incorrectly used without stdin=PIPE.
        return await real_spawn(sys.executable, "-c", "import sys; sys.stdout.write(" + repr(json.dumps(payload)) + ")", **kwargs)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", cpu_cli)
    run = tmp_path / "export"
    run.mkdir()
    result = asyncio.run(export_session(config, policy, run))
    assert result["tokens"] == session["info"]["tokens"]
    assert result["tool_entries"] == 2 and result["tool_errors"] == 1
    assert result["repair_correctness"] == "NOT_EVALUATED"
    assert json.loads((run / "opencode-session.json").read_text()) == session


def test_cancellation_while_spawning_coding_reaps_the_owned_child(host, monkeypatch, tmp_path):
    config, policy, _ = host
    killed = []
    class Process:
        returncode = None
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        async def spawn(*args, **kwargs):
            started.set()
            await release.wait()
            return Process()
        async def terminate(process):
            killed.append(process)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        monkeypatch.setattr("vgar_policy.workflow.terminate_tree", terminate)
        task = asyncio.create_task(launch_coding(config, policy, tmp_path, "original task"))
        await started.wait()
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scenario())
    assert len(killed) == 1


def test_coding_audit_logs_are_isolated_and_bundled_per_run(host):
    config, _, _ = host
    coding_config = json.loads(Path(config.opencode_config).read_text())
    coding_config["mcp"]["servers"]["original"]["environment"] = {"VGAR_MCP_AUDIT_LOG": "D:/old/shared-audit.jsonl"}
    write_json(Path(config.opencode_config), coding_config)
    async def coding(c, p, run, prompt):
        frozen = json.loads((run / "opencode-config.json").read_text())
        audit = Path(frozen["mcp"]["servers"]["original"]["environment"]["VGAR_MCP_AUDIT_LOG"])
        assert audit.parent == run
        audit.write_text('{"tool":"read_file"}\n')
        return 0
    run, _ = asyncio.run(run_workflow(config, "task", "off", coding=coding, exporter=no_export, progress=False))
    with zipfile.ZipFile(run.with_suffix(".zip")) as archive:
        assert "workflow/shared-audit.jsonl" in archive.namelist()
    assert json.loads(Path(config.opencode_config).read_text()) == coding_config
