"""Policy exposed as one quiet MCP tool; no GPU inference in this test suite."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
import pytest

from vgar_policy.config import PolicyConfig, write_json
from vgar_policy.bridge import unpack
from vgar_policy.mcp_install import install_mcp
from vgar_policy.mcp_launch import run
from vgar_policy.service import PolicyService


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    body = b"def target():\n    return 1\n"
    (repo / "sample.py").write_bytes(body)
    cfg = PolicyConfig(source_root=str(Path(__file__).resolve().parents[2]), repo_root=str(repo),
        runtime_root=str(tmp_path / "runtime"), worker_python=sys.executable, mcp_python=sys.executable,
        model_path=str(tmp_path / "NO_MODEL"), adapter_path=str(tmp_path / "NO_ADAPTER"),
        model_revision="cpu-test", adapter_sha256="0" * 64)
    config_path = tmp_path / "policy.json"
    write_json(config_path, cfg.model_dump())
    value = {"stop_reason": "MODEL_FINAL", "answer_received": True, "fallback_required": False,
        "warnings": [], "metrics": {"tool_errors": 0, "prompt_tokens": 100}, "graph_version": "test",
        "run_id": "cpu-only", "log_directory": "D:/private/logs-not-for-coding-model",
        "raw_answer": "INTERNAL RAW GENERATION", "files": [{"path": "sample.py", "evidence_ids": ["E1"]}],
        "functions": [{"path": "sample.py", "symbol": "sample.target", "kind": "function",
            "node_id": "vgar:repo:python:function:sample.py:sample.target", "evidence_ids": ["E1"]}],
        "evidence": [{"id": "E1", "path": "sample.py", "lines": [1, 2], "node_id": None,
            "source_sha256": hashlib.sha256(body).hexdigest(), "snippet": body.decode().rstrip()}]}
    return cfg, config_path, value


def test_compact_response_hides_raw_model_logs_and_internal_paths(setup, capsys):
    cfg, path, raw = setup
    async def retrieve(*_):
        return raw
    response = asyncio.run(PolicyService(cfg, path, retriever=retrieve).retrieve_code("Find target"))
    assert response["status"] == "READY_FOR_REVIEW" and not response["fallback_required"]
    assert response["evidence"][0]["snippet"].startswith("def target")
    assert not {"raw_answer", "metrics", "log_directory", "total_seconds"} & response.keys()
    assert "private/logs" not in json.dumps(response)
    assert response["localization_status"] == "NOT_EVALUATED"
    captured = capsys.readouterr()
    assert not captured.out and not captured.err


def test_repeated_issue_reuses_cache_but_revalidates_source(setup):
    cfg, path, raw = setup
    calls = []
    async def retrieve(*_):
        calls.append(1)
        return raw
    async def scenario():
        service = PolicyService(cfg, path, retriever=retrieve)
        first = await service.retrieve_code("Find target")
        second = await service.retrieve_code("Find target")
        (Path(cfg.repo_root) / "sample.py").write_text("changed source")
        third = await service.retrieve_code("Find target")
        return first, second, third
    first, second, third = asyncio.run(scenario())
    assert calls == [1] and not first["cached"] and second["cached"]
    assert third["fallback_required"] and third["reasons"] == ["SOURCE_CHANGED"]
    assert third["files"] == third["evidence"] == []


def test_failure_cached_without_loop_or_leaking_error_details(setup):
    cfg, path, _ = setup
    calls = []
    async def retrieve(*_):
        calls.append(1)
        return {"fallback_required": True, "stop_reason": "TIMEOUT", "error": "internal traceback"}
    async def scenario():
        service = PolicyService(cfg, path, retriever=retrieve)
        return await service.retrieve_code("task"), await service.retrieve_code("task")
    first, second = asyncio.run(scenario())
    assert calls == [1] and first["reasons"] == ["TIMEOUT"] and second["cached"]
    assert "traceback" not in json.dumps(first)


def test_concurrent_request_returns_busy_without_starting_second_worker(setup):
    cfg, path, raw = setup
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def retrieve(*_):
            calls.append(1)
            started.set()
            await release.wait()
            return raw
        service = PolicyService(cfg, path, retriever=retrieve)
        active = asyncio.create_task(service.retrieve_code("first"))
        await started.wait()
        busy = await service.retrieve_code("second")
        release.set()
        await active
        return calls, busy
    calls, busy = asyncio.run(scenario())
    assert calls == [1] and busy["reasons"] == ["BUSY"]


def test_actual_stdio_mcp_catalog_and_invalid_issue_without_weights(setup):
    cfg, path, _ = setup
    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "vgar_policy.server"],
            cwd=cfg.repo_root, env={"PYTHONPATH": cfg.source_root + "/src;" + cfg.source_root,
                "PYTHONUTF8": "1", "PYTHON_DOTENV_DISABLED": "1", "PYTHONDONTWRITEBYTECODE": "1",
                "VGAR_POLICY_CONFIG": str(path)})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                catalog = await session.list_tools()
                result = await session.call_tool("retrieve_code", {"issue": ""})
                return catalog, result
    catalog, result = asyncio.run(scenario())
    assert [t.name for t in catalog.tools] == ["retrieve_code"]
    assert set(catalog.tools[0].input_schema["properties"]) == {"issue"}
    assert unpack(result)["reasons"] == ["INVALID_ISSUE"]
    assert not (Path(cfg.runtime_root) / "runs").exists()
    assert (Path(cfg.runtime_root) / "policy-server.log").is_file()


@pytest.mark.parametrize("mode", ["on", "off"])
def test_launcher_opens_coding_without_prefetch_and_quietly_packages_results(setup, tmp_path, capsys, mode):
    cfg, path, _ = setup
    config = install_mcp(path, Path(cfg.repo_root), tmp_path / "profile", Path(sys.executable))
    seen = []
    async def coding(c, p, folder, prompt):
        seen.append(prompt)
        frozen = json.loads((folder / "opencode-config.json").read_text())
        assert ("vgar-policy" in frozen["mcp"]["servers"]) == (mode == "on")
        assert frozen['plugins']  # stats remains available when only the model is OFF
        from vgar_policy.workflow import opencode_environment
        environment = opencode_environment(c, folder)
        assert environment['VGAR_STATS_RUN'] == str(folder)
        assert environment['VGAR_STATS_PYTHON'] == p.mcp_python
        assert bool(frozen.get("instructions")) == (mode == "on")
        assert not (Path(p.runtime_root) / "runs").exists()
        return 0
    async def exporter(*_):
        return {"session_exported": False}
    folder, summary = asyncio.run(run(config, "Original issue\n", mode, coding=coding, exporter=exporter))
    assert seen == ["Original issue\n"] and summary["policy_activity"] == "NO_WORKER_OBSERVED"
    assert summary['usage']['status'] == 'NO_SESSION_YET'
    captured = capsys.readouterr()
    assert not captured.out and not captured.err
    assert folder.with_suffix(".zip").is_file()
    launcher = (tmp_path / "profile/start.ps1").read_text()
    assert "vgar_policy.mcp_launch" in launcher and "PrepareOnly" not in launcher
    assert not (Path(cfg.repo_root) / "opencode.json").exists()


def test_interactive_launch_accepts_no_prefilled_task_and_starts_no_worker(setup, tmp_path):
    cfg, path, _ = setup
    config = install_mcp(path, Path(cfg.repo_root), tmp_path / 'interactive-profile', Path(sys.executable))
    async def coding(c, p, folder, prompt):
        assert prompt == ''
        assert not (Path(p.runtime_root) / 'runs').exists()
        return 0
    async def exporter(*_):
        return {'session_exported': False}
    _, summary = asyncio.run(run(config, '', 'on', coding=coding, exporter=exporter))
    assert summary['status'] == 'CODING_EXITED'


def test_worker_collection_excludes_other_sessions_and_keeps_failure(setup, tmp_path):
    from vgar_policy.mcp_launch import collect
    cfg, _, _ = setup
    folder = Path(cfg.runtime_root) / "mcp-sessions/ours"
    folder.mkdir(parents=True)
    for name, client in (("first", "ours"), ("other", "not-ours")):
        worker = Path(cfg.runtime_root) / "runs" / name
        write_json(worker / "request.json", {"client_session": client})
        write_json(worker / "result.json", {"status": "ERROR", "stop_reason": "TIMEOUT"})
        (worker / "worker.log").write_text("detailed internal logs")
        (worker / "graph.db").write_bytes(b"not included")
    summary = {}
    collect(folder, cfg, summary)
    assert summary["policy_activity"] == "CALLED" and len(summary["policy_workers"]) == 1
    assert summary["policy_workers"][0]["stop_reason"] == "TIMEOUT"
    with zipfile.ZipFile(folder.with_suffix(".zip")) as archive:
        names = archive.namelist()
        assert "policy/first/worker.log" in names
        assert not any("other" in n or n.endswith(".db") for n in names)
