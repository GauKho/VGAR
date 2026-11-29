"""Finite native tool choices, selected by the LM with constrained greedy decoding.

The host enumerates schema-valid actions from the issue and observed identities.
The LM chooses one complete action; the existing engine still executes real MCP,
counts quotas, validates source evidence and controls final handoff. No gold input.
This is an explicit new policy, not comparable to the free-generation pilot.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from jsonschema import validate

from .engine import Evidence, call_signature


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values(): yield from objects(child)
    elif isinstance(value, list):
        for child in value: yield from objects(child)


def initial_queries(issue):
    """Only tokens supplied in the issue, not repository labels or a teacher."""
    candidates = []
    for quoted in re.findall(r"`([^`\n]{1,160})`", issue):
        tokens = re.findall(r"[A-Za-z_][A-Za-z_0-9.]*(?:\(\))?", quoted)
        if tokens: candidates.append(" ".join(tokens[:5]))
    identifiers = re.findall(r"\b[A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)+|\b\w+_\w+\b|\b[A-Z][a-z]+[A-Z]\w*", issue)
    if identifiers: candidates.append(" ".join(dict.fromkeys(identifiers))[:220])
    # An ordinary prose issue must still have a legal entry point.
    candidates.append(" ".join(re.findall(r"[A-Za-z_]\w*", issue)[:24])[:220])
    return list(dict.fromkeys(q.strip() for q in candidates if q.strip()))[:6]


def build_choices(messages, tools, root, maximum=8):
    schemas = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    evidence, previous, observations = Evidence(Path(root)), set(), []
    issue = next((m.get("content", "") for m in messages if m["role"] == "user"), "")
    for message in messages:
        if message["role"] == "tool":
            try: value = json.loads(message["content"])
            except (ValueError, TypeError): continue
            if isinstance(value, dict) and value.get("status") == "PASS":
                observations.append(value); evidence.observe(value)
        for call in message.get("tool_calls", []):
            function = call["function"]
            if function["name"] in schemas:
                args = function["arguments"]
                if isinstance(args, str): args = json.loads(args)
                previous.add(call_signature(function["name"], args, schemas[function["name"]]))
    # In finalization the host removes tools. Still recover duplicate identities
    # from history only when schemas are available; no tools are added back.
    candidates, keys = [], set()

    def add(name, arguments):
        if name not in schemas: return
        try: validate(arguments, schemas[name])
        except Exception: return
        signature = call_signature(name, arguments, schemas[name])
        if signature in previous or signature in keys: return
        keys.add(signature)
        candidates.append({"kind": "tool", "name": name, "arguments": arguments,
            "text": '<tool_call>' + json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False) + '</tool_call>'})

    def final(files, functions):
        answer = {"files": files[:5], "functions": functions[:5]}
        text = json.dumps(answer, ensure_ascii=False)
        if text not in keys:
            keys.add(text); candidates.append({"kind": "final", "text": text})

    concrete = [(key, node) for key, node in evidence.nodes.items() if
        node.get("kind") not in {"class", "module", "file"} and
        not any(':'+kind+':' in node['node_id'] for kind in ('class', 'module', 'file', 'component'))]
    supported = [(key, node) for key, node in concrete if evidence.function_reads(key)]
    unread = [(key, node) for key, node in concrete if not evidence.function_reads(key)]

    # Always leave room for a supported final answer; the model decides whether
    # to choose it or another legal retrieval action.
    for key, node in supported[:3]: final([node["path"]], [key])
    if len(supported) > 1:
        final(list(dict.fromkeys(node["path"] for _, node in supported[:5])), [key for key, _ in supported[:5]])

    if tools:
        for _, node in unread[:4]:
            for budget in (400, 1200): add("get_related_context", {"anchor_ids": [node["node_id"]], "budget_tokens": budget})
        # Continuation is derived from actual pagination, never invented by LM.
        for observation in observations:
            for item in objects(observation):
                path, start = item.get("path"), item.get("next_start_line")
                if isinstance(path, str) and type(start) is int and start >= 1 and item.get("has_more"):
                    try:
                        from vgar.mcp.proposal.security import resolve_read_path
                        resolve_read_path(Path(root), path)
                    except (ValueError, OSError): continue
                    add("read_source", {"path": path, "start_line": start, "end_line": start + 79})
        if not unread:
            # More exploration is possible after reading a concrete result.
            for _, node in supported[:2]:
                for tool in ("get_callers", "get_callees"): add(tool, {"symbol_id": node["node_id"], "depth": 1})
            queries = []
            for node in evidence.nodes.values():
                if node.get("kind") == "class" or ":class:" in node["node_id"]:
                    queries.extend([node["symbol"] + ".__init__", node["symbol"]])
            queries += initial_queries(issue)
            for query in dict.fromkeys(queries): add("search_symbols", {"query": query, "limit": 20})
            add("find_task_anchors", {})
        # A context call that returned no usable source may be followed by a
        # source read in its observed path. Engine enforces root and evidence.
        for _, node in unread[:2]: add("read_source", {"path": node["path"], "start_line": 1, "end_line": 80})

    if not candidates:
        if evidence.reads:
            final(list(dict.fromkeys(r["path"] for r in evidence.reads)), [])
        else: final([], [])
    return candidates[:maximum]


class TokenTrie:
    def __init__(self, sequences, eos):
        self.root, self.eos = {}, eos
        for sequence in sequences:
            node = self.root
            for token in sequence: node = node.setdefault(int(token), {})

    def allowed(self, suffix):
        node = self.root
        for token in suffix:
            if int(token) not in node: raise ValueError("Decoder left the allowed action trie")
            node = node[int(token)]
        return list(node) or [self.eos]


def encode_choices(tokenizer, messages, tools, choices, maximum):
    options = dict(tools=tools or None, tokenize=False, enable_thinking=False)
    prompt = tokenizer.apply_chat_template(messages, add_generation_prompt=True, **options)
    prefix = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    sequences, accepted = [], []
    for choice in choices:
        full = tokenizer.apply_chat_template(messages + [{"role": "assistant", "content": choice["text"]}],
            add_generation_prompt=False, **options)
        ids = tokenizer(full, add_special_tokens=False)["input_ids"]
        if not full.startswith(prompt) or ids[:len(prefix)] != prefix: raise ValueError("Candidate chat-template prefix mismatch")
        suffix = ids[len(prefix):]
        if tokenizer.eos_token_id not in suffix: raise ValueError("Candidate is missing the native EOS token")
        suffix = suffix[:suffix.index(tokenizer.eos_token_id) + 1]
        if len(suffix) <= maximum: sequences.append(suffix); accepted.append(choice)
    if not accepted: raise ValueError("No candidate fits the output budget; no truncation performed")
    return prompt, prefix, sequences, accepted


class BoundedToolModel:
    def __init__(self, backend):
        self.backend, self.cfg = backend, backend.cfg

    def prompt_tokens(self, messages, tools): return self.backend.prompt_tokens(messages, tools)

    def generate(self, messages, tools):
        import torch
        from transformers import StoppingCriteria, StoppingCriteriaList
        from .model import cuda_memory
        started = time.monotonic()
        choices = build_choices(messages, tools, self.cfg.repo_root, self.cfg.choice_candidates)
        tokenizer, model = self.backend.tokenizer, self.backend.model
        prompt, prefix, sequences, accepted = encode_choices(tokenizer, messages, tools, choices, self.cfg.max_new_tokens)
        count, first_token = len(prefix), [None]
        if count + self.cfg.max_new_tokens > self.cfg.context_tokens: raise RuntimeError("Context guard: no generation performed")
        trie = TokenTrie(sequences, tokenizer.eos_token_id)
        def allowed(batch, input_ids): return trie.allowed(input_ids[count:].tolist())

        class FirstToken(StoppingCriteria):
            def __call__(self, input_ids, scores, **kwargs):
                if first_token[0] is None:
                    torch.cuda.synchronize(); first_token[0] = time.monotonic() - generation_started
                return False

        inputs = tokenizer(prompt, add_special_tokens=False, return_tensors="pt").to("cuda:0")
        torch.cuda.synchronize(); torch.cuda.reset_peak_memory_stats()
        before = cuda_memory(torch); generation_started = time.monotonic()
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=self.cfg.max_new_tokens, do_sample=False,
                num_beams=1, use_cache=True, logits_to_keep=1, eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
                prefix_allowed_tokens_fn=allowed, stopping_criteria=StoppingCriteriaList([FirstToken()]))
        torch.cuda.synchronize()
        generation_seconds = time.monotonic() - generation_started
        new = output[0, count:].detach().cpu().tolist()
        matches = [i for i, sequence in enumerate(sequences) if new == sequence]
        if not matches: raise RuntimeError("Generation did not complete a legal candidate; refusing tool execution")
        chosen = accepted[matches[0]]
        ranking = {'status': 'NOT_REQUESTED', 'forward_passes': 0}
        greedy_choice = chosen
        if chosen['kind'] == 'final' and self.cfg.policy_profile == 'bounded-tools-v2':
            from .final_ranking import rank_final
            ranked, ranking = rank_final(self.backend, messages, tools, accepted)
            if ranked is not None: chosen = ranked
        # Tool actions come from constrained decoding. V2 final answers may be
        # selected by full-completion model scoring; neither path invents an action.
        return chosen["text"], {"prompt_tokens": count, "completion_tokens": len(new),
            "seconds": time.monotonic() - started, "output_hit_limit": False,
            "generation_only_seconds": generation_seconds, "first_token_seconds": first_token[0],
            "cuda_before": before, "cuda_after": cuda_memory(torch),
            "decision_mode": self.cfg.policy_profile, "selection": "LM constrained greedy decoding; v2 reranks final answers by LM likelihood",
            "candidate_count": len(accepted), "candidates": accepted,
            "chosen_index": next(i for i, c in enumerate(accepted) if c['text'] == chosen['text']),
            "greedy_index": matches[0],
            "greedy_choice": greedy_choice, "final_ranking": ranking,
            "ranking_prompt_tokens": ranking.get('prompt_tokens', 0),
            "ranking_completion_tokens": ranking.get('completion_tokens_scored', 0),
            "ranking_forward_passes": ranking.get('forward_passes', 0),
            "selected_action": chosen,
            "gold_or_teacher_input": False, "host_selected_action": False}
