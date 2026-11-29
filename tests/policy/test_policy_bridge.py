"""CPU contract checks. Scripted actions are test-only; no weights are loaded."""
import asyncio
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from vgar_policy.bridge import NativeBridge, READ_SOURCE
from vgar_policy.config import PolicyConfig
from vgar_policy.engine import run_episode, trim_code, present, call_signature
from vgar_policy.runner import communicate, retrieve

SOURCE = Path(__file__).resolve().parents[2]
CODE = "def target(value):\n    return value + 1\n"
NODE = "vgar:repo:python:function:sample.py:sample.target"


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "sample.py").write_text(CODE, encoding="utf-8")
    run = tmp_path / "runtime" / "runs" / "cpu-test"
    run.mkdir(parents=True)
    cfg = PolicyConfig(source_root=str(SOURCE), repo_root=str(repo), runtime_root=str(tmp_path / "runtime"),
        worker_python=sys.executable, mcp_python=sys.executable, model_path=str(tmp_path / "NO_MODEL"),
        adapter_path=str(tmp_path / "NO_ADAPTER"), model_revision="cpu-test", adapter_sha256="0" * 64)
    return cfg, run, repo


def call(name, **arguments):
    return "<tool_call>" + json.dumps({"name": name, "arguments": arguments}) + "</tool_call>"


class ScriptedModel:
    def __init__(self, actions, tokens=100):
        self.actions, self.tokens, self.inputs = list(actions), tokens, []

    def prompt_tokens(self, messages, tools):
        return self.tokens

    def generate(self, messages, tools):
        self.inputs.append(copy.deepcopy((messages, tools)))
        action = self.actions.pop(0)
        text = action(messages, tools) if callable(action) else action
        return text, {"prompt_tokens": self.tokens, "completion_tokens": 10, "seconds": 0.0}


class StubBridge:
    graph_version, task_id, host_calls = "test-snapshot", "cpu-test", 1
    schemas = [{"type": "function", "function": {"name": "search_symbols", "description": "Test search",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                       "required": ["query"], "additionalProperties": False}}}, READ_SOURCE]

    def __init__(self):
        self.calls = []

    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        if name == "search_symbols":
            return {"status": "PASS", "data": {"symbols": [{"symbol_id": NODE,
                "path": "sample.py", "name": "target", "kind": "function"}]}}
        return {"status": "PASS", "data": {"path": "sample.py", "lines": [1, 2], "snippet": CODE.rstrip()}}


FINAL = json.dumps({"files": ["sample.py"], "functions": ["sample.py::sample.target"]})


def execute(setup, actions, **updates):
    cfg, run, _ = setup
    cfg = cfg.model_copy(update=updates)
    bridge, model = StubBridge(), ScriptedModel(actions)
    result = asyncio.run(run_episode(cfg, bridge, model, "Find target", run))
    return result, bridge, model


def test_observations_forwarded_and_source_backed_handoff(setup):
    result, bridge, model = execute(setup, [call("search_symbols", query="target"),
        call("read_source", path="sample.py"), FINAL])
    assert result["status"] == "HANDOFF_READY_FOR_REVIEW" and not result["fallback_required"]
    assert len(result["functions"]) == 1
    assert result["evidence"][0]["snippet"] == CODE.rstrip()
    assert model.inputs[1][0][-1]["role"] == "tool"
    assert json.loads(model.inputs[1][0][-1]["content"])["data"]["symbols"][0]["symbol_id"] == NODE
    assert len(bridge.calls) == result["metrics"]["tool_call_attempts"] == 2


def test_search_match_alone_is_not_source_evidence(setup):
    result, _, _ = execute(setup, [call("search_symbols", query="target"), FINAL])
    assert result["status"] == "NO_EVIDENCE" and result["fallback_required"]
    assert result["files"] == result["functions"] == []


def test_unknown_tool_never_reaches_mcp(setup):
    result, bridge, _ = execute(setup, [call("run_shell", command="echo forbidden"), '{"files":[],"functions":[]}'])
    assert bridge.calls == []
    assert result["metrics"]["tool_errors"] == 1


def test_model_cannot_override_root_or_snapshot(setup):
    result, bridge, _ = execute(setup, [call("search_symbols", query="target", graph_version="other", repo_path="D:/"), FINAL])
    assert bridge.calls == []
    assert result["metrics"]["tool_errors"] == 1


def test_repeat_calls_refused_and_stop(setup):
    action = call("search_symbols", query="target")
    result, bridge, model = execute(setup, [action, action, action, '{"files":[],"functions":[]}'], max_turns=4)
    assert len(bridge.calls) == 1
    assert result["metrics"]["tool_call_attempts"] == 3
    assert result["stop_reason"] == "TOOL_ERRORS"
    assert result["finalization"] == {"attempted": True, "outcome": "VALID_JSON", "trigger": "TOOL_ERRORS"}
    assert model.inputs[-1][1] == []
    assert result["metrics"]["model_turns"] == 4


def test_tool_quota_removes_tools_and_refuses_extra_execution(setup):
    result, bridge, model = execute(setup, [call("search_symbols", query="target"),
        call("read_source", path="sample.py")], max_calls=1)
    assert model.inputs[1][1] == []
    assert len(bridge.calls) == 1 and result["stop_reason"] == "TOOL_QUOTA"


def test_context_guard_prevents_generation(setup):
    cfg, run, _ = setup
    model = ScriptedModel([], tokens=cfg.context_tokens)
    result = asyncio.run(run_episode(cfg, StubBridge(), model, "Find target", run))
    assert result["stop_reason"] == "CONTEXT_FULL" and model.inputs == []


def test_invalid_final_is_not_success(setup):
    result, _, _ = execute(setup, ['I think the code is fine'])
    assert result["stop_reason"] == "BAD_ANSWER" and result["fallback_required"]


def test_model_invented_path_and_function_removed(setup):
    result, _, _ = execute(setup, [call("read_source", path="sample.py"),
        json.dumps({"files": ["../private.py"], "functions": ["sample.py::sample.invented"]})])
    assert not result["files"] and not result["functions"] and result["fallback_required"]


def test_changed_source_invalidates_handoff(setup):
    def mutate(messages, tools):
        (setup[2] / "sample.py").write_text(CODE + "# changed\n", encoding="utf-8")
        return FINAL
    result, _, _ = execute(setup, [call("search_symbols", query="target"), call("read_source", path="sample.py"), mutate])
    assert result["status"] == "NO_EVIDENCE" and "SOURCE_CHANGED" in result["warnings"]


def test_whole_turn_quota(setup):
    result, _, _ = execute(setup, [call("search_symbols", query="target")], max_turns=1)
    assert result["stop_reason"] == "TURN_QUOTA" and result["fallback_required"]


def test_live_mcp_graph_and_repository_with_scripted_model(setup):
    cfg, run, repo = setup

    def read_after_search(messages, tools):
        seen = json.loads(messages[-1]["content"])
        assert seen["status"] == "PASS" and seen["data"]["symbols"]
        return call("get_related_context", anchor_ids=[seen["data"]["symbols"][0]["symbol_id"]])

    def read_after_context(messages, tools):
        seen = json.loads(messages[-1]["content"])
        assert seen["status"] == "PASS" and seen["data"]["items"]
        return call("read_source", path="sample.py", start_line=1, end_line=2)

    async def check():
        async with NativeBridge(cfg, run, "Find target", "cpu-test") as bridge:
            assert all("graph_version" not in t["function"]["parameters"]["properties"] for t in bridge.schemas)
            escaped = await bridge.call("read_source", {"path": "../outside.py"})
            assert escaped["status"] != "PASS"
            model = ScriptedModel([call("search_symbols", query="target"), read_after_search, read_after_context, FINAL])
            result = await run_episode(cfg, bridge, model, "Find target", run)
            assert result["status"] == "HANDOFF_READY_FOR_REVIEW", result
            assert (repo / "sample.py").read_text() == CODE
            assert result["graph_version"].startswith("sha256:")
    asyncio.run(check())
    assert not (run / "model-identity.json").exists()


def test_server_catalog_starts_without_model_weights(setup):
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from vgar_policy.bridge import unpack
    cfg, run, _ = setup
    config = run / "config.json"
    config.write_text(cfg.model_dump_json(), encoding="utf-8")

    async def check():
        params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "vgar_policy.server"],
            env={**os.environ, "PYTHONPATH": os.pathsep.join([str(SOURCE / "src"), str(SOURCE)]),
                 "VGAR_POLICY_CONFIG": str(config)}, cwd=str(SOURCE))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                catalog = await session.list_tools()
                assert [t.name for t in catalog.tools] == ["retrieve_code"]
                assert set(catalog.tools[0].input_schema["properties"]) == {"issue"}
                result = unpack(await session.call_tool("retrieve_code", {"issue": ""}))
                assert result["stop_reason"] == "INVALID_ISSUE"
    asyncio.run(check())


@pytest.mark.parametrize("cancel", [False, True])
def test_worker_timeout_or_cancel_terminates_process(cancel):
    async def check():
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        process = await asyncio.create_subprocess_exec(sys.executable, "-c", "import time; time.sleep(30)",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, **kwargs)
        task = asyncio.create_task(communicate(process, b"", 0.15 if not cancel else 20))
        if cancel:
            await asyncio.sleep(0.1)
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else asyncio.TimeoutError):
            await task
        assert process.returncode is not None
    asyncio.run(check())


def test_busy_request_does_not_load_model(setup):
    from filelock import FileLock
    cfg, run, _ = setup
    with FileLock(Path(cfg.runtime_root) / "gpu.lock"):
        result = asyncio.run(retrieve(cfg, run / "unused.json", "Find target"))
    assert result["stop_reason"] == "BUSY"
    assert not list(Path(cfg.runtime_root).glob("runs/*/model-identity.json"))


def test_host_releases_gpu_lock_on_preparation_error(setup, monkeypatch):
    from filelock import FileLock
    import vgar_policy.runner as runner
    cfg, run, _ = setup

    def fail_write(*args, **kwargs):
        raise OSError("simulated disk error before worker starts")

    monkeypatch.setattr(runner, "write_json", fail_write)
    with pytest.raises(OSError):
        asyncio.run(retrieve(cfg, run / "unused.json", "Find target"))
    with FileLock(Path(cfg.runtime_root) / "gpu.lock", timeout=0):
        pass


def test_finalization_can_return_only_observed_source(setup):
    read = call("read_source", path="sample.py")
    result, bridge, model = execute(setup, [call("search_symbols", query="target"), read, read, read, FINAL])
    assert len(bridge.calls) == 2 and result["metrics"]["tool_call_attempts"] == 4
    assert result["finalization"]["outcome"] == "VALID_JSON" and result["status"] == "PARTIAL"
    assert result["execution_status"] == "COMPLETED_WITH_TOOL_ERRORS"
    assert result["handoff_status"] == "VALID_FUNCTIONS" and result["handoff_contract_met"]
    assert result["localization_status"] == "NOT_EVALUATED" and result["fallback_required"]
    assert result["files"][0]["path"] == "sample.py" and result["evidence"]
    assert model.inputs[-1][1] == []


def test_finalization_cannot_execute_more_tools(setup):
    action = call("search_symbols", query="target")
    result, bridge, _ = execute(setup, [action, action, action, call("read_source", path="sample.py")])
    assert len(bridge.calls) == 1
    assert result["finalization"]["outcome"] == "BAD_ANSWER" and result["fallback_required"]
    assert result["finalization"]["refused_tool_calls"] == 1


def test_source_read_but_no_final_is_reported_separately(setup):
    result, _, _ = execute(setup, [call("read_source", path="sample.py"), 'not JSON'])
    assert result["status"] == "NO_ANSWER" and result["observed_source"]
    assert result["evidence"] == result["files"] == []  # host does not invent a final ranking


def test_finalization_cannot_claim_an_unseen_function(setup):
    read = call("read_source", path="sample.py")
    result, _, _ = execute(setup, [read, read, read,
        json.dumps({"files": ["sample.py"], "functions": ["sample.py::sample.invented"]})])
    assert result["finalization"]["outcome"] == "VALID_JSON"
    assert result["status"] == "PARTIAL" and result["fallback_required"]
    assert result["functions"] == []


def test_source_paging_after_presentation_byte_cap():
    snippet = "\n".join(f"line_{i} = '" + "x" * 70 + "'" for i in range(1, 81))
    raw = {"status": "PASS", "data": {"path": "sample.py", "lines": [1, 80],
        "returned_lines": [1, 80], "requested_lines": [1, 100], "snippet": snippet,
        "available_through_line": 150, "total_lines": 150, "has_more": True,
        "next_start_line": 81, "continuation_unavailable": False}}
    shown = present("read_source", raw, 4800)["data"]
    assert shown["lines"][1] < 80
    assert shown["returned_lines"] == shown["lines"]
    assert shown["next_start_line"] == shown["lines"][1] + 1
    assert shown["range_truncated"] and shown["total_lines"] == 150
    assert raw["data"]["lines"] == [1, 80]  # raw receipt is preserved


def test_effectively_identical_source_ranges_share_duplicate_key():
    schema = READ_SOURCE["function"]["parameters"]
    assert call_signature("read_source", {"path": "sample.py"}, schema) == call_signature(
        "read_source", {"path": "sample.py", "start_line": 1, "end_line": 100}, schema)


def test_native_source_adapter_reports_continuation_and_cap():
    class ReadBridge(NativeBridge):
        def __init__(self):
            pass

        async def _native(self, server, name, arguments):
            assert (server, name, arguments) == ("repository", "read_file", {"path": "sample.py"})
            return {"status": "PASS", "data": {"path": "sample.py", "content": "\n".join(
                f"line {i}" for i in range(1, 151)), "truncated": False}}

    result = asyncio.run(ReadBridge().call("read_source", {"path": "sample.py", "start_line": 1, "end_line": 100}))
    data = result["data"]
    assert data["lines"] == data["returned_lines"] == [1, 80]
    assert data["next_start_line"] == 81 and data["range_truncated"]
    assert data["total_lines"] == 150


def test_context_guard_can_finish_without_tool_schema(setup):
    class ClosingModel(ScriptedModel):
        def prompt_tokens(self, messages, tools):
            return 9000 if tools else 100

    cfg, run, _ = setup
    model = ClosingModel(['{"files":[],"functions":[]}'])
    bridge = StubBridge()
    result = asyncio.run(run_episode(cfg, bridge, model, "Find target", run))
    assert result["stop_reason"] == "CONTEXT_FULL" and result["finalization"]["outcome"] == "VALID_JSON"
    assert len(model.inputs) == 1 and bridge.calls == []
