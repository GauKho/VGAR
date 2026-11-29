"""Finite decoding and real MCP plumbing checks, without model weights or GPU."""
import asyncio
import json
from pathlib import Path
import sys

import pytest

from vgar_policy.bounded import build_choices, TokenTrie, initial_queries
from vgar_policy.bridge import NativeBridge, READ_SOURCE
from vgar_policy.config import PolicyConfig
from vgar_policy.engine import run_episode, call_signature

NODE = "vgar:repo:python:function:sample.py:sample.target"
CODE = "def target(value):\n    return value + 1\n"


def schema(name, props, required):
    return {"type": "function", "function": {"name": name, "parameters": {
        "type": "object", "properties": props, "required": required, "additionalProperties": False}}}


TOOLS = [schema("search_symbols", {"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"]),
    schema("get_related_context", {"anchor_ids": {"type": "array", "items": {"type": "string"}},
        "budget_tokens": {"type": "integer", "minimum": 400, "maximum": 1200}}, ["anchor_ids"]),
    schema("get_callers", {"symbol_id": {"type": "string"}, "depth": {"type": "integer"}}, ["symbol_id"]),
    schema("get_callees", {"symbol_id": {"type": "string"}, "depth": {"type": "integer"}}, ["symbol_id"]),
    schema("find_task_anchors", {}, []), READ_SOURCE]


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"; root.mkdir()
    (root / "sample.py").write_text(CODE, encoding="utf-8")
    return root


def tool_message(name, data):
    return {"role": "tool", "name": name, "content": json.dumps({"status": "PASS", "data": data})}


def search_history():
    return [{"role": "user", "content": "Fix `target` returning wrong value"},
        tool_message("search_symbols", {"symbols": [{"symbol_id": NODE, "path": "sample.py", "kind": "function"}]})]


def test_initial_actions_use_issue_only_and_no_final_before_read(repo):
    messages = [{"role": "user", "content": "Fix `target` returning wrong value"}]
    choices = build_choices(messages, TOOLS, repo)
    assert any(c.get("arguments", {}).get("query") == "target" for c in choices)
    assert all(c["kind"] == "tool" for c in choices)
    assert not any("anchor_ids" in c.get("arguments", {}) for c in choices)


def test_observed_concrete_match_requires_read_instead_of_search_loop(repo):
    choices = build_choices(search_history(), TOOLS, repo)
    assert choices and all(c["name"] in {"get_related_context", "read_source"} for c in choices)
    for c in choices:
        if c["name"] == "get_related_context": assert c["arguments"]["anchor_ids"] == [NODE]
        if c["name"] == "read_source": assert c["arguments"]["path"] == "sample.py"


def test_duplicate_is_removed_before_decoding(repo):
    messages = search_history()
    messages.append({"role": "assistant", "tool_calls": [{"function": {
        "name": "get_related_context", "arguments": {"anchor_ids": [NODE], "budget_tokens": 400}}}]})
    choices = build_choices(messages, TOOLS, repo)
    assert not any(c.get("name") == "get_related_context" and c["arguments"]["budget_tokens"] == 400 for c in choices)
    assert any(c.get("name") == "get_related_context" and c["arguments"]["budget_tokens"] == 1200 for c in choices)


def test_final_choices_require_source_backed_function_and_remain_model_choices(repo):
    messages = search_history() + [tool_message("get_related_context", {"items": [{"node_id": NODE,
        "path": "sample.py", "kind": "function", "lines": [1, 2], "snippet": CODE.rstrip()}]})]
    choices = build_choices(messages, TOOLS, repo)
    finals = [json.loads(c["text"]) for c in choices if c["kind"] == "final"]
    assert finals == [{"files": ["sample.py"], "functions": ["sample.py::sample.target"]}]
    assert any(c["kind"] == "tool" for c in choices)  # model can explore or stop
    forced = build_choices(messages, [], repo)
    assert all(c["kind"] == "final" for c in forced)


def test_untrusted_outside_path_cannot_enter_candidate_bank(repo):
    messages = search_history()
    value = json.loads(messages[-1]["content"])
    value["data"]["symbols"][0]["path"] = "../secret.py"
    messages[-1]["content"] = json.dumps(value)
    choices = build_choices(messages, TOOLS, repo)
    assert not any(c.get("name") in {"get_related_context", "read_source"} for c in choices)


def test_unsupported_snippet_cannot_become_final(repo):
    messages = search_history() + [tool_message("read_source", {
        "path": "sample.py", "lines": [1, 2], "snippet": "invented source"})]
    assert all(c["kind"] == "tool" for c in build_choices(messages, TOOLS, repo))


def test_trie_allows_exact_paths_and_rejects_invalid_ids():
    sequences = [[1, 2, 5, 99], [1, 3, 6, 99]]
    trie = TokenTrie(sequences, 99)
    assert set(trie.allowed([1])) == {2, 3}
    for sequence in sequences:
        for i, token in enumerate(sequence): assert token in trie.allowed(sequence[:i])
    with pytest.raises(ValueError): trie.allowed([1, 4])


def test_choice_count_is_bounded_and_schema_catalog_is_respected(repo):
    choices = build_choices(search_history(), [READ_SOURCE], repo, maximum=2)
    assert 1 <= len(choices) <= 2
    assert all(c.get("name") == "read_source" for c in choices)


def test_no_prose_issue_loses_entrypoint():
    assert initial_queries("Requests fail when the server sends an empty response")


def test_actual_mcp_executes_chosen_calls_and_observation_precedes_next_choice(repo, tmp_path):
    run = tmp_path / "runtime/runs/native"; run.mkdir(parents=True)
    cfg = PolicyConfig(source_root=str(Path(__file__).resolve().parents[2]), repo_root=str(repo),
        runtime_root=str(tmp_path / "runtime"), worker_python=sys.executable, mcp_python=sys.executable,
        model_path=str(tmp_path / "NO_MODEL"), adapter_path=str(tmp_path / "NO_ADAPTER"),
        model_revision="cpu-test", adapter_sha256="0"*64, policy_profile="bounded-tools-v1", adapter_label="cpu_test")

    class ScriptedSelector:
        """The chooser is scripted in this CPU plumbing test, explicitly not LM evaluation."""
        def __init__(self): self.picks = []
        def prompt_tokens(self, *_): return 100
        def generate(self, messages, tools):
            choices = build_choices(messages, tools, repo)
            chosen = next((c for c in choices if c["kind"] == "final"), None)
            if chosen is None:
                preferred = "search_symbols" if not self.picks else "get_related_context"
                chosen = next(c for c in choices if c.get("name") == preferred)
            if self.picks:
                assert messages[-1]["role"] == "tool"
                assert json.loads(messages[-1]["content"])["status"] == "PASS"
            self.picks.append(chosen)
            return chosen["text"], {"prompt_tokens": 100, "completion_tokens": 20, "seconds": 0.0}

    async def scenario():
        async with NativeBridge(cfg, run, "Fix `target` returning wrong value", "bounded-cpu") as bridge:
            model = ScriptedSelector()
            result = await run_episode(cfg, bridge, model, "Fix `target` returning wrong value", run)
            assert [c.get("name") for c in model.picks] == ["search_symbols", "get_related_context", None]
            return result
    result = asyncio.run(scenario())
    assert result["metrics"]["native_tool_calls"] == 2 and result["metrics"]["tool_errors"] == 0
    assert result["functions"] and result["evidence"] and not result["fallback_required"]
    assert result["variant"] == "adapter_cpu_test"
    assert result["localization_status"] == "NOT_EVALUATED"
