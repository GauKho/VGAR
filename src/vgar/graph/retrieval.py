"""Bounded semantic retrieval and source-verified context packing for M1."""
from __future__ import annotations

import copy
import hashlib
import heapq
import json
import math
import re
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from vgar.contracts.context import ContextItem, ContextPayload, SourceRange
from vgar.contracts.error import GraphError, InvalidLimitError, InvalidQueryError, NodeNotFoundError
from vgar.contracts.schema import validate_graph_document
from vgar.graph.builder import discover_python_files
from vgar.graph.grounding import issue_symbol_text, issue_topic_text
from vgar.graph.source_evidence import SourceEvidence, diagnostic_lines, quoted_phrases
from vgar.graph.task_overlay import TaskOverlay
from vgar.graph.trace_links import rank_component_traces
from vgar.observability.graph_trace import GraphTrace


_RETRIEVABLE = {"File", "Module", "Class", "Function", "Method", "Test"}
_WORDS = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_TOPIC_STOP = frozenset('a an and are as at be by can describe does failing for from how i in is it of on or problem python related request should that the this to use using was when with would'.split())
_WEIGHTS = {"task_similarity": 0.5, "graph_distance": 0.2, "edge_confidence": 0.1,
            "failing_test_proximity": 0.2, "public_api_risk": 0.0, "recent_change_frequency": 0.1}


# Resource limit on candidates per call (proposal §10.5); §9.2 itself gathers every k=2 neighbour. Team choice
# per spec 2026-11-20 §6.2: covers 49/50 dev tasks (max 7661); per-call time does not depend on N.
RESOURCE_LIMIT_CANDIDATES = 6000
# Dependency relations: walked first, carry issue relevance along paths. MAY_CALL is a guessed call (§6.4).
_SEMANTIC_RELATIONS = frozenset({"CALLS", "CALLERS", "MAY_CALL", "MAY_CALLED_BY", "TESTS", "TESTED_BY",
                                 "MEMBER_REFERENCE", "MEMBER_REFERENCED_BY"})
# Every forward and reverse relation name that _index_relations can emit, i.e. every name adjacency stores.
_RELATIONS = frozenset({"CALLS", "CALLERS", "IMPORTS", "IMPORTED_BY", "MAY_CALL", "MAY_CALLED_BY",
                        "MEMBER_REFERENCE", "MEMBER_REFERENCED_BY", "CONTAINS", "CONTAINED_BY", "TESTS",
                        "TESTED_BY", "INHERITS", "SUBCLASS", "REFERENCES", "REFERENCED_BY", "SOURCE_CONTAINS",
                        "SOURCE_FILE"})


@dataclass(frozen=True)
class RetrievalConfig:
    max_hops: int = 2
    max_candidates: int = RESOURCE_LIMIT_CANDIDATES
    min_edge_confidence: float = 0.6
    weights: dict[str, float] = field(default_factory=lambda: dict(_WEIGHTS))
    reference_budget_fraction: float = 0.0   # §9.2 pack_until_budget(ranked): no reserved share
    use_source_evidence: bool = True
    prefer_relevant_paths: bool = True
    gate_failing_test_evidence: bool = True
    use_diagnostic_evidence: bool = True
    use_component_seeds: bool = False   # directory-name seeds are outside §9.2's loop over task_anchors
    use_topic_evidence: bool = False
    # RT-1 flags. Fields still at their off value in RT1_FLAG_DEFAULTS are left out of ranking_config_hash.
    use_component_dependents: bool = False
    dependent_symbols_per_component: int = 3
    may_call_factor: float = 1.0   # §6.4 keeps MAY_CALL at its own low confidence; §9.2 ranks by edge_confidence
    use_trace_component: bool = False
    public_api_from_ports: bool = False
    # Spec 2026-11-15 §4: variables an anchor reads and their other readers (needs tree-sitter-graph reader edges).
    use_variable_references: bool = False
    variable_co_readers: int = 3
    # Spec 2026-12-08: second-round expansion from the first round's results, off by default.
    use_result_expansion: bool = False
    expansion_seeds: int = 5
    expansion_decay: float = 0.5
    expansion_relations: tuple[str, ...] = ()
    expansion_boost_existing: bool = False

    def __post_init__(self) -> None:
        for name, value, minimum in (("max_hops", self.max_hops, 0),
                                     ("max_candidates", self.max_candidates, 1)):
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise InvalidLimitError(f"{name} must be an integer >= {minimum}")
        if not _number(self.min_edge_confidence) or not 0 <= self.min_edge_confidence <= 1:
            raise InvalidQueryError("min_edge_confidence must be within [0, 1]")
        if not _number(self.reference_budget_fraction) or not 0 <= self.reference_budget_fraction <= 1:
            raise InvalidQueryError("reference_budget_fraction must be within [0, 1]")
        if any(not isinstance(flag, bool) for flag in (
            self.use_source_evidence, self.prefer_relevant_paths, self.gate_failing_test_evidence,
            self.use_diagnostic_evidence,
            self.use_component_seeds,
            self.use_topic_evidence,
        )):
            raise InvalidQueryError("retrieval evidence flags must be booleans")
        if set(self.weights) != set(_WEIGHTS) or any(
            not _number(value) or value < 0 for value in self.weights.values()
        ) or sum(self.weights.values()) <= 0:
            raise InvalidQueryError("weights must contain all six features with finite nonnegative values")
        if any(not isinstance(flag, bool) for flag in (
            self.use_component_dependents, self.use_trace_component, self.public_api_from_ports,
        )):
            raise InvalidQueryError("RT-1 flags must be booleans")
        if (isinstance(self.dependent_symbols_per_component, bool)
                or not isinstance(self.dependent_symbols_per_component, int)
                or self.dependent_symbols_per_component < 1):
            raise InvalidLimitError("dependent_symbols_per_component must be an integer >= 1")
        if not isinstance(self.use_variable_references, bool):
            raise InvalidQueryError("use_variable_references must be a boolean")
        if (isinstance(self.variable_co_readers, bool) or not isinstance(self.variable_co_readers, int)
                or self.variable_co_readers < 0):
            raise InvalidLimitError("variable_co_readers must be an integer >= 0")
        if not _number(self.may_call_factor) or not 0 <= self.may_call_factor <= 1:
            raise InvalidQueryError("may_call_factor must be within [0, 1]")
        if any(not isinstance(flag, bool) for flag in (
            self.use_result_expansion, self.expansion_boost_existing,
        )):
            raise InvalidQueryError("expansion flags must be booleans")
        if (isinstance(self.expansion_seeds, bool) or not isinstance(self.expansion_seeds, int)
                or self.expansion_seeds < 1):
            raise InvalidLimitError("expansion_seeds must be an integer >= 1")
        if not _number(self.expansion_decay) or not 0 < self.expansion_decay <= 1:
            raise InvalidQueryError("expansion_decay must be within (0, 1]")
        if not isinstance(self.expansion_relations, tuple) or any(
            not isinstance(relation, str) or relation not in _RELATIONS
            for relation in self.expansion_relations
        ):
            raise InvalidQueryError("expansion_relations must be a tuple of known relation names")


RT1_FLAG_DEFAULTS: dict[str, object] = {
    "use_component_dependents": False, "dependent_symbols_per_component": 3, "may_call_factor": 0.0,
    "use_trace_component": False, "public_api_from_ports": False,
    # Later opt-in flags follow the same rule (spec 2026-11-15 §4).
    "use_variable_references": False, "variable_co_readers": 3,
    # Second-round expansion (spec 2026-12-08 §4): same rule.
    "use_result_expansion": False, "expansion_seeds": 5, "expansion_decay": 0.5,
    "expansion_relations": (), "expansion_boost_existing": False,
}
READS_RULE = "python.layer1.reads.v1"


def ranking_config_hash(config: RetrievalConfig) -> str:
    """Identity of a ranking config (C5): canonical JSON of every field, key order ignored.

    RT-1 fields that still hold their off value are left out, so configs from
    before RT-1 keep their hash.

    Args:
        config: The retrieval config to identify.
    """
    values = {key: value for key, value in asdict(config).items()
              if not (key in RT1_FLAG_DEFAULTS and value == RT1_FLAG_DEFAULTS[key])}
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

@dataclass
class RetrievalResult:
    """M1 diagnostics sidecar; ContextPayload remains the shared output."""

    context: ContextPayload
    overlay_id: str | None
    counter_label: str
    config: dict[str, Any]
    candidates: list[dict[str, Any]]
    omissions: list[dict[str, str]]
    traversal_limited: bool
    unavailable_features: list[str]
    history_label: str | None


class GraphContextRetriever:
    def __init__(
        self, document: dict[str, Any], repository_root: str | Path, *,
        count_tokens: Callable[[str], int], counter_label: str,
        config: RetrievalConfig | None = None,
        change_counts: Mapping[str, float] | None = None, history_label: str | None = None,
        trace: GraphTrace | None = None, sources: Mapping[str, bytes] | None = None,
    ) -> None:
        validate_graph_document(document)
        # The graph's stored source (spec 2026-11-23 §4.1): read instead of the working tree, already hash-checked.
        self._stored_sources = dict(sources) if sources is not None else None
        self.document = copy.deepcopy(document)
        self.nodes = {node["id"]: node for node in self.document["nodes"]}
        self.root = Path(repository_root).resolve()
        if not self.root.is_dir():
            raise InvalidQueryError("repository_root must be an existing directory")
        if not callable(count_tokens) or not isinstance(counter_label, str) or not counter_label.strip():
            raise InvalidQueryError("provide count_tokens and an explicit counter_label")
        self.count_tokens = count_tokens
        self.counter_label = counter_label
        self.config = copy.deepcopy(config or RetrievalConfig())
        if change_counts is not None and (
            not history_label or any(not isinstance(key, str) or not _number(value) or value < 0
                                     for key, value in change_counts.items())
        ):
            raise InvalidQueryError("change_counts needs finite nonnegative counts and history_label")
        self.change_counts = dict(change_counts) if change_counts is not None else None
        self.history_label = history_label
        self.trace = trace or GraphTrace()
        self.files = {node["path"]: node for node in self.nodes.values() if node["type"] == "File"}
        self.adjacency: dict[str, list[tuple[str, float, str]]] = defaultdict(list)
        self.callers: dict[str, set[str]] = defaultdict(set)
        self.reference_dependencies: dict[str, set[str]] = defaultdict(set)
        frequencies: dict[str, int] = defaultdict(int)
        symbols = [node for node in self.nodes.values() if node["type"] in {"Class", "Function", "Method", "Test"}]
        for node in symbols:
            names = [node['name'], *[alias['name'] for alias in node['properties'].get('symbol_aliases', [])]]
            for word in set().union(*(_words(name) for name in names)):
                frequencies[word] += 1
        self._name_idf = {word: math.log(1 + len(symbols) / frequency) for word, frequency in frequencies.items()}
        self._max_name_idf = max(self._name_idf.values(), default=1.0)
        self._source_evidence = None
        self._spellings = {
            node_id: [(_words(name), _words(qualified + ' ' + node['path'])) for name, qualified in
                      [(node['name'], node['qualified_name']),
                       *[(alias['name'], alias['qualified_name']) for alias in node['properties'].get('symbol_aliases', [])]]]
            for node_id, node in self.nodes.items() if node.get('path')
        }
        self._similarity_cache = lru_cache(maxsize=8192)(self._score_task_similarity)
        self._index_relations()

    def get_related_context(self, anchor_ids: list[str], budget_tokens: int, **kwargs: Any) -> ContextPayload:
        return self.retrieve(anchor_ids, budget_tokens, **kwargs).context

    def retrieve(
        self, anchor_ids: list[str], budget_tokens: int, *,
        issue_text: str = "", overlay: TaskOverlay | None = None, include: Callable[[dict[str, Any]], bool] | None = None,
    ) -> RetrievalResult:
        if isinstance(budget_tokens, bool) or not isinstance(budget_tokens, int) or budget_tokens <= 0:
            raise InvalidLimitError("budget_tokens must be a positive integer")
        if not isinstance(anchor_ids, list) or any(not isinstance(value, str) for value in anchor_ids):
            raise InvalidQueryError("anchor_ids must be a list of node ID strings")
        if not isinstance(issue_text, str):
            raise InvalidQueryError("issue_text must be a string")
        anchors = sorted(set(anchor_ids))
        self.trace.emit("retrieval_start", graph_version=self.document["graph_version"],
                        anchor_ids=anchors, budget_tokens=budget_tokens, overlay_id=overlay.overlay_id if overlay else None)
        repo = self.document["repo_key"]
        for node_id in anchors:
            if node_id not in self.nodes:
                if node_id.startswith((f"vgar:{repo}:issue:", f"vgar:{repo}:task:")):   # task overlay, not code
                    raise InvalidQueryError(f"{node_id} is a task node from find_task_anchors trace_nodes, not code: "
                                            "pass the ids in its anchors, or symbol ids from search_symbols")
                raise NodeNotFoundError(node_id)
            if not self._eligible(self.nodes[node_id]):
                raise InvalidQueryError("anchor must be a source-backed file/module/symbol/test")
        anchor_scores: dict[str, float] = {}
        failing_tests: list[str] = []
        if overlay is not None:
            if overlay.graph_version != self.document["graph_version"]:
                raise InvalidQueryError("task overlay belongs to a different graph snapshot")
            validate_graph_document({
                **self.document, "nodes": self.document["nodes"] + overlay.nodes,
                "edges": self.document["edges"] + overlay.edges,
            })
            anchor_scores = {anchor.node_id: anchor.score for anchor in overlay.grounding.anchors}
            failing_tests = sorted({edge["source_id"] for edge in overlay.edges
                                    if edge["type"] == "REPRODUCES" and edge["target_id"] == overlay.nodes[0]["id"]})
            if not issue_text:
                issue_text = overlay.nodes[0]["properties"].get("issue_text", "")
        available = list(_WEIGHTS)
        unavailable = ["architecture_dependencies"]
        if self.change_counts is None:
            available.remove("recent_change_frequency")
            unavailable.append("recent_change_frequency")
        if not failing_tests:
            available.remove("failing_test_proximity")
            unavailable.append("failing_test_proximity")
        weight_sum = sum(self.config.weights[name] for name in available)
        if weight_sum <= 0:
            raise InvalidQueryError("active ranking features must have positive total weight")
        visible_issue = issue_symbol_text(issue_text)
        task_words = frozenset(_words(visible_issue))
        topic_words = (frozenset(_words(issue_topic_text(issue_text))) - _TOPIC_STOP
                       if self.config.use_topic_evidence and self.config.use_source_evidence else frozenset())
        # G3 (spec 2026-11-23 §4.5): messages quoted in prose count like labelled log lines.
        logs = (diagnostic_lines(visible_issue) + quoted_phrases(visible_issue)
                if self.config.use_diagnostic_evidence else ())
        component_nodes = self._component_nodes(visible_issue, anchors, include) if self.config.use_component_seeds else {}
        sources = None
        if (anchors and task_words and self.config.use_source_evidence) or logs or component_nodes:
            verified_sources = self._verify_snapshot()
            sources = verified_sources
            if self._source_evidence is None or (logs and not self._source_evidence.has_messages):
                self._source_evidence = SourceEvidence(self.nodes.values(), verified_sources, _words,
                                                       include_messages=bool(logs))
        diagnostic_matches = self._source_evidence.diagnostic_matches(logs) if logs else {}
        diagnostic_matches = {node_id: fragments for node_id, fragments in diagnostic_matches.items()
                              if include is None or (include(self.nodes[node_id])
                                  and not self.nodes[node_id]['qualified_name'].startswith('tests.'))}
        # A literal message is a source hint, never a resolved runtime binding.
        # Shared templates stay ambiguous; the normal candidate quota bounds
        # expansion. Keep all matches in diagnostics even when traversal caps.
        diagnostic_scores = {node_id: 0.5 if len(diagnostic_matches) > 1 else 0.85
                             for node_id in diagnostic_matches}
        component_limit = min(10, max(1, self.config.max_candidates // 10))   # the values before the §9.2 seed change
        component_seeds = sorted(
            (node_id for node_id in component_nodes
             if node_id in self._source_evidence.terms
             and self._source_evidence.similarity(node_id, task_words | topic_words) > 0),
            key=lambda node_id: (-(self._source_evidence.similarity(node_id, task_words)
                                  + self._source_evidence.similarity(node_id, topic_words)) / 2
                                if topic_words else -self._source_evidence.similarity(node_id, task_words), node_id),
        )[:component_limit] if component_nodes else []
        trace_component, trace_seeds = (self._trace_seeds(overlay, task_words, include)
                                        if self.config.use_trace_component and overlay is not None else (None, []))
        # Message matches are similarity evidence only; as anchors they come from G_task (spec 2026-11-20 §5.3).
        starts = sorted(set(anchors) | set(component_seeds) | set(trace_seeds))
        scores = dict(anchor_scores)
        for node_id in trace_seeds:
            scores[node_id] = max(scores.get(node_id, 1.0 if node_id in anchors else 0), 0.45)
            self.trace.emit("retrieval_trace_seed", node_id=node_id, component=trace_component, confidence=0.45)
        for node_id in component_seeds:
            scores[node_id] = max(scores.get(node_id, 1.0 if node_id in anchors else 0), 0.45)
            self.trace.emit('retrieval_component_seed', node_id=node_id,
                            components=component_nodes[node_id], confidence=0.45)
        seed_rationales = {node_id: ('SOURCE_COMPONENT',) for node_id in component_seeds if node_id not in anchors}
        seed_rationales.update({node_id: ('TRACE_COMPONENT',) for node_id in trace_seeds if node_id not in anchors})
        states, limited = self._walk(starts, scores, include, task_words=task_words,
                                     diagnostic_scores=diagnostic_scores,
                                     seed_rationales=seed_rationales, topic_words=topic_words)
        dependent_ids: list[str] = []
        if self.config.use_component_dependents and self._component_of_path:
            unavailable.remove("architecture_dependencies")
            dependents = self._component_dependents(anchors, states, include)
            states.update(dependents)
            dependent_ids = sorted(dependents)
        if self.config.use_variable_references:
            states.update(self._variable_neighbours(anchors, states, include))
        test_states, test_limited = self._walk(
            failing_tests, {}, relations={"CALLS", "CALLERS", "TESTS", "TESTED_BY"},
        )
        history_max = max(self.change_counts.values(), default=0) if self.change_counts is not None else 0

        def build_candidates() -> tuple[list[dict[str, Any]], int]:
            """Score every current state and sort the candidates.

            Args:
                None. The closure reads ``states``, ``include`` and the per-query
                ranking evidence from the enclosing ``retrieve`` call.
            """
            built = []
            skipped = 0
            for node_id, (distance, confidence, rationale) in states.items():
                node = self.nodes[node_id]
                if include is not None and (not include(node) or node["qualified_name"].startswith("tests.")):
                    skipped += 1
                    continue
                public = (node_id in self._port_symbols if self.config.public_api_from_ports and self._port_symbols
                          else node["properties"].get("visibility") == "public")
                fanin = len(self.callers[node_id])
                direct_similarity = self._task_similarity(node, task_words, diagnostic_scores, topic_words)
                raw_test_proximity = 1 / (1 + test_states[node_id][0]) if node_id in test_states else 0.0
                test_proximity = raw_test_proximity
                if self.config.gate_failing_test_evidence and task_words and node["type"] != "Test":
                    # A failing test also calls setup/cleanup helpers. Their test
                    # proximity supports ranking only in proportion to direct
                    # evidence from the issue, without a task-specific threshold.
                    test_proximity *= direct_similarity
                features = {
                    "task_similarity": self._path_similarity(node_id, distance, rationale, task_words, diagnostic_scores, topic_words),
                    # A weak prose seed must not gain full distance credit merely
                    # because it is at hop zero.
                    "graph_distance": confidence / (1 + distance), "edge_confidence": confidence,
                    "failing_test_proximity": test_proximity if failing_tests else None,
                    "public_api_risk": (0.5 + 0.5 * fanin / (1 + fanin)) if public else 0.0,
                    "recent_change_frequency": (self.change_counts.get(node_id,
                        self.change_counts.get(node["path"], 0)) / history_max if history_max else 0.0)
                        if self.change_counts is not None else None,
                }
                score = sum(self.config.weights[name] * features[name] for name in available) / weight_sum
                built.append({"node_id": node_id, "path": node["path"], "symbol": node["qualified_name"],
                              "graph_distance": distance, "confidence": confidence,
                              "direct_task_similarity": direct_similarity,
                              "raw_failing_test_proximity": raw_test_proximity if failing_tests else None,
                              "failing_test_rationale": list(test_states[node_id][2]) if node_id in test_states else [],
                              "source_task_similarity": self._source_evidence.similarity(node_id, task_words)
                              if self._source_evidence and node_id in self._source_evidence.terms else None,
                              "diagnostic_fragments": diagnostic_matches.get(node_id, []),
                              "topic_source_similarity": self._source_evidence.similarity(node_id, topic_words)
                              if topic_words and self._source_evidence and node_id in self._source_evidence.terms else None,
                              "component_hints": component_nodes.get(node_id, []) if node_id in component_seeds else [],
                              "graph_rationale": list(rationale), "features": features,
                              "relevance_score": score})
            # Inherited similarity makes many neighbours tie; a node's own issue evidence breaks the tie before its name.
            built.sort(key=lambda item: (-item["relevance_score"], -item["direct_task_similarity"],
                                         item["graph_distance"], item["path"], item["symbol"], item["node_id"]))
            return built, skipped

        candidates, filtered_by_include = build_candidates()
        if self.config.use_result_expansion and candidates:
            seeds = [candidate["node_id"] for candidate in candidates[:self.config.expansion_seeds]]
            states.update(self._expand_from_results(seeds, states, include))
            candidates, filtered_by_include = build_candidates()
        items: list[ContextItem] = []
        omissions = []
        total = 0
        reference_tokens = 0
        reference_selected = []
        truncated = limited
        if candidates:
            if sources is None:
                sources = self._verify_snapshot()
            selected: list[tuple[str, int, int]] = []
            candidate_index = {candidate["node_id"]: candidate for candidate in candidates}
            # Only the first three ranked seeds can reserve dependency snippets.
            reference_anchors = set([c["node_id"] for c in candidates if c["graph_distance"] == 0][:3])
            queue = deque((candidate, False) for candidate in candidates)
            selected_ids = set()
            while queue:
                candidate, reserved_reference = queue.popleft()
                node = self.nodes[candidate["node_id"]]
                if node["id"] in selected_ids:
                    continue
                if include is not None and (not include(node) or node["qualified_name"].startswith("tests.")):
                    filtered_by_include += 1
                    continue
                source_range = node["range"]
                start, end = source_range["start_byte"], source_range["end_byte"]
                if node["path"] not in sources:
                    raise GraphError("Graph node path has no source File in this snapshot")
                snippet = self._snippet(node, sources[node["path"]])
                if any(path == node["path"] and start < other_end and other_start < end
                       for path, other_start, other_end in selected):
                    omissions.append({"node_id": node["id"], "reason": "overlapping_selected_range"})
                    continue
                tokens = self.count_tokens(snippet)
                if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
                    raise InvalidQueryError("count_tokens must return a nonnegative integer")
                candidate["token_count"] = tokens
                if reserved_reference and reference_tokens + tokens > int(budget_tokens * self.config.reference_budget_fraction):
                    continue  # It remains in the ordinary ranked queue.
                if total + tokens > budget_tokens:
                    truncated = True
                    omissions.append({"node_id": node["id"], "reason": "token_budget"})
                    continue
                items.append(ContextItem(
                    node_id=node["id"], path=node["path"], symbol=node["qualified_name"],
                    range=SourceRange(**{key: source_range[key] for key in
                                        ("start_line", "start_col", "end_line", "end_col")}),
                    snippet=snippet, relevance_score=candidate["relevance_score"],
                    graph_distance=candidate["graph_distance"], graph_rationale=candidate["graph_rationale"],
                    confidence=candidate["confidence"], token_count=tokens,
                ))
                selected.append((node["path"], start, end))
                total += tokens
                selected_ids.add(node["id"])
                if reserved_reference:
                    reference_tokens += tokens
                    reference_selected.append(node["id"])
                    self.trace.emit("context_reference_selected", node_id=node["id"], token_count=tokens,
                                    runtime_dispatch_verified=False)
                if node["id"] in reference_anchors and self.config.reference_budget_fraction:
                    dependencies = [candidate_index[target] for target in self.reference_dependencies[node["id"]]
                                    if target in candidate_index and target not in selected_ids]
                    dependencies.sort(key=lambda c: (-c["relevance_score"], c["path"], c["symbol"], c["node_id"]))
                    queue.extendleft((dependency, True) for dependency in reversed(dependencies))
            # Detect edits/additions/deletions while token counting/packing was running.
            if self._stored_sources is None:
                self._verify_snapshot()
        result = ContextPayload(graph_version=self.document["graph_version"], anchor_ids=starts,
                                items=items, total_token_count=total,
                                token_budget=budget_tokens, truncated=truncated)
        diagnostics = asdict(self.config)
        diagnostics["ranking_config_hash"] = ranking_config_hash(self.config)
        diagnostics.update({"profile": "semantic-context-v11-own-similarity-ties", "active_features": available,
                            "topic_words": sorted(topic_words),
                            "similarity_cache_limit": 8192,
                            "diagnostic_match_ids": sorted(diagnostic_matches),
                            "component_seed_ids": component_seeds,
                            "component_seed_limit": component_limit,
                            "component_dependent_ids": dependent_ids,
                            "trace_component_id": trace_component,
                            "trace_seed_ids": trace_seeds,
                            "source_evidence_nodes": len(self._source_evidence.terms) if self._source_evidence else 0,
                            "source_evidence_unavailable_paths": self._source_evidence.unavailable_paths if self._source_evidence else [],
                            "semantic_similarity_decay": 0.7,
                            "reference_reserved_tokens": reference_tokens,
                            "reference_reserved_ids": reference_selected,
                            "name_similarity": "corpus-idf+executable-source" if self._source_evidence else "corpus-idf",
                            "frontier_selection": "global-relevance",
                            "public_api_risk_is_default_rank_signal": self.config.weights["public_api_risk"] > 0,
                            "distance_uses_anchor_confidence": True,
                            "file_scope_folding": True,
                            "anchor_seed_limit": self._anchor_seed_limit(),
                            "excluded_nodes_use_candidate_quota": False,
                            "normalized_weights": {name: self.config.weights[name] / weight_sum for name in available},
                            "failing_test_traversal_limited": test_limited,
                            "failing_test_evidence": "semantic-path+direct-issue" if self.config.gate_failing_test_evidence else "semantic-path",
                            "filtered_by_include": filtered_by_include})
        for candidate in candidates:
            self.trace.emit("retrieval_candidate", **candidate)
        self.trace.emit('retrieval_cache', **self._similarity_cache.cache_info()._asdict())
        for omission in omissions:
            self.trace.emit("retrieval_omitted", **omission)
        self.trace.emit("retrieval_complete", selected_ids=[item.node_id for item in items],
                        total_token_count=total, truncated=truncated, traversal_limited=limited)
        return RetrievalResult(result, overlay.overlay_id if overlay else None, self.counter_label,
                               diagnostics, candidates, omissions, limited, unavailable, self.history_label)

    @staticmethod
    def _eligible(node: dict[str, Any]) -> bool:
        return node["type"] in _RETRIEVABLE and bool(node.get("path")) and bool(node.get("range"))

    def _component_nodes(self, issue, anchors, include):
        """Mentioned source directories are bounded hints, not symbol bindings."""
        tokens = {token.lower() for token in re.findall(r'\b[A-Za-z_]\w*\b', issue)}
        by_component = defaultdict(list)
        callables = [node for node in self.nodes.values() if node['type'] in {'Function', 'Method'}
                     and (include is None or (include(node) and not node['qualified_name'].startswith('tests.')))]
        for node in callables:
            for component in set(PurePosixPath(node['path']).parts[:-1]):
                if component.lower() in tokens:
                    by_component[component].append(node['id'])
        result = defaultdict(list)
        for component, nodes in by_component.items():
            # A package root appearing across most code cannot narrow a query.
            # Preserve explicit in-component anchors as the primary source.
            if len(nodes) > len(callables) / 2 or any(
                component in PurePosixPath(self.nodes[anchor]['path']).parts[:-1]
                for anchor in anchors
            ):
                continue
            for node_id in nodes:
                result[node_id].append(component)
        return {node_id: sorted(components) for node_id, components in result.items()}

    def _index_relations(self) -> None:
        parents = {edge["target_id"]: edge for edge in self.document["edges"] if edge["type"] == "CONTAINS"}
        self._variable_reads: dict[str, list[tuple[str, float]]] = defaultdict(list)
        self._variable_readers: dict[str, set[str]] = defaultdict(set)

        def connect(source: str, target: str, confidence: float, forward: str, reverse: str,
                    bypass_threshold: bool = False) -> None:
            if not self._eligible(self.nodes[source]) or not self._eligible(self.nodes[target]):
                return
            if confidence < self.config.min_edge_confidence and not bypass_threshold:
                return
            self.adjacency[source].append((target, confidence, forward))
            self.adjacency[target].append((source, confidence, reverse))

        for edge in self.document["edges"]:
            source, target, confidence = edge["source_id"], edge["target_id"], edge["confidence"]
            if edge["type"] in {"CALLS", "IMPORTS"}:
                parent = parents.get(source)
                if parent is None:
                    continue
                source = parent["source_id"]
                confidence = min(confidence, parent["confidence"])
                connect(source, target, confidence, edge["type"],
                        "CALLERS" if edge["type"] == "CALLS" else "IMPORTED_BY")
                if edge["type"] == "CALLS" and confidence >= self.config.min_edge_confidence:
                    self.callers[target].add(source)
            elif edge["type"] == "MAY_CALL" and self.config.may_call_factor > 0:
                # A name-matched guess is walked like a call at its own (low) confidence and keeps its
                # MAY_CALL name in the rationale (§6.4); it never counts as fan-in.
                parent = parents.get(source)
                if parent is not None:
                    connect(parent["source_id"], target,
                            min(confidence, parent["confidence"]) * self.config.may_call_factor,
                            "MAY_CALL", "MAY_CALLED_BY", bypass_threshold=True)
            elif edge["type"] == "REFERENCES" and self.nodes[source]["type"] == "CallSite":
                parent = parents.get(source)
                if parent is not None:
                    connect(parent["source_id"], target, min(confidence, parent["confidence"]),
                            "MEMBER_REFERENCE", "MEMBER_REFERENCED_BY")
                    if (confidence >= self.config.min_edge_confidence
                            and edge["properties"].get("binding_kind") == "return_contract_hint"):
                        evidence = edge["properties"].get("evidence", {})
                        declared = evidence.get("declared_member_ids", [])
                        if target in declared or (not declared and self.nodes[target]["properties"].get("owner_class_id") == evidence.get("class_id")):
                            self.reference_dependencies[parent["source_id"]].add(target)
            elif edge["type"] == "REFERENCES" and edge["provenance"]["rule_id"] == READS_RULE:
                # Reader edges are seen only through use_variable_references (spec 2026-11-15 §4).
                if self.config.use_variable_references:
                    self._variable_reads[source].append((target, confidence))
                    self._variable_readers[target].add(source)
            elif edge["type"] in {"CONTAINS", "TESTS", "INHERITS", "REFERENCES"}:
                connect(source, target, confidence, edge["type"],
                        {"CONTAINS": "CONTAINED_BY", "TESTS": "TESTED_BY",
                         "INHERITS": "SUBCLASS", "REFERENCES": "REFERENCED_BY"}[edge["type"]])
        # File -> Module -> Class -> Method is representational nesting,
        # not three semantic dependencies. Fold verified containment only.
        for node in self.nodes.values():
            if node["type"] not in {"Function", "Method", "Test"}:
                continue
            current = node["id"]
            confidence = 1.0
            seen = set()
            while current in parents and current not in seen:
                seen.add(current)
                edge = parents[current]
                confidence = min(confidence, edge["confidence"])
                current = edge["source_id"]
                if self.nodes[current]["type"] == "File":
                    connect(current, node["id"], confidence, "SOURCE_CONTAINS", "SOURCE_FILE")
                    break
        self._index_components(parents)
        for node_id in self.adjacency:
            # Prefer semantic neighbors before broad container/sibling expansion.
            self.adjacency[node_id] = sorted(set(self.adjacency[node_id]), key=lambda item: (
                0 if item[2] in _SEMANTIC_RELATIONS else
                2 if item[2] in {"CONTAINS", "CONTAINED_BY"} else 1,
                -item[1], item[0], item[2],
            ))

    def _index_components(self, parents: dict[str, dict[str, Any]]) -> None:
        """G_arch indexes for RT-1: component files, dependents and cross-component calls.

        Args:
            parents: CONTAINS edge of each contained node, keyed by the node id.
        """
        self._component_of_path: dict[str, list[str]] = defaultdict(list)
        self._dependents: dict[str, set[str]] = defaultdict(set)
        self._component_calls: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        self._port_symbols = {node["properties"].get("symbol_id") for node in self.nodes.values()
                              if node["type"] == "Port" and node["properties"].get("symbol_id")}
        components = sorted(node_id for node_id, node in self.nodes.items() if node["type"] == "Component")
        for component in components:
            for path in self.nodes[component]["properties"].get("files", []):
                self._component_of_path[path].append(component)
        for edge in self.document["edges"]:
            if edge["type"] == "DEPENDS_ON" and self.nodes[edge["source_id"]]["type"] == "Component"                     and self.nodes[edge["target_id"]]["type"] == "Component":
                self._dependents[edge["target_id"]].add(edge["source_id"])
            elif edge["type"] == "CALLS" and self._component_of_path:
                parent = parents.get(edge["source_id"])
                if parent is None:
                    continue
                caller, target = self.nodes[parent["source_id"]], self.nodes[edge["target_id"]]
                for source_component in self._component_of_path.get(caller.get("path") or "", []):
                    for target_component in self._component_of_path.get(target.get("path") or "", []):
                        if source_component != target_component:
                            self._component_calls[(source_component, target_component)][caller["id"]].append(
                                min(edge["confidence"], parent["confidence"]))

    def _variable_neighbours(self, anchors: list[str], states: dict[str, Any],
                             include: Callable[[dict[str, Any]], bool] | None) -> dict[str, tuple[int, float, tuple[str, ...]]]:
        """Variables the anchors read (READS_VARIABLE) and up to ``variable_co_readers`` other readers of each (CO_READER).

        Args:
            anchors: Anchor node ids of this query.
            states: Candidates already reached by the walk; they are not added again.
            include: Optional evaluation filter applied to every added node.
        """
        added: dict[str, tuple[int, float, tuple[str, ...]]] = {}

        def allowed(node: dict[str, Any]) -> bool:
            return bool(node.get("path")) and bool(node.get("range")) and (
                include is None or (include(node) and not node["qualified_name"].startswith("tests.")))

        for anchor in anchors:
            for variable, confidence in sorted(self._variable_reads.get(anchor, ())):
                node = self.nodes[variable]
                if variable not in states and variable not in added and allowed(node):
                    added[variable] = (1, confidence, ("READS_VARIABLE", f"REFERENCES:{anchor}->{variable}"))
                kept = 0
                for reader in sorted(self._variable_readers.get(variable, set()) - {anchor}):
                    if kept >= self.config.variable_co_readers:
                        break
                    if reader in states or reader in added or not self._eligible(self.nodes[reader]) \
                            or not allowed(self.nodes[reader]):
                        continue
                    added[reader] = (1, confidence, ("CO_READER", variable))
                    kept += 1
        return added

    def _expand_from_results(
        self, seeds: list[str], states: dict[str, tuple[int, float, tuple[str, ...]]],
        include: Callable[[dict[str, Any]], bool] | None,
    ) -> dict[str, tuple[int, float, tuple[str, ...]]]:
        """Walk one step from the first round's top results (spec 2026-12-08 §4).

        Args:
            seeds: Node ids of the top-ranked first-round candidates.
            states: Current walk states; existing distances and confidences are never lowered.
            include: Optional evaluation filter applied to newly added nodes.
        """
        def included(node_id: str) -> bool:
            node = self.nodes[node_id]
            return include is None or (include(node) and not node["qualified_name"].startswith("tests."))

        def addable(node_id: str) -> bool:
            return included(node_id) and not self.nodes[node_id]["qualified_name"].startswith("tests.")

        def rank(state: tuple[int, float, tuple[str, ...]]) -> tuple[float, int, str]:
            distance, confidence, rationale = state
            return -confidence, distance, rationale[-1]

        included_count = sum(1 for node_id in states if included(node_id))
        best: dict[str, tuple[str, str, tuple[int, float, tuple[str, ...]]]] = {}
        for seed in seeds:
            seed_state = states.get(seed)
            if seed_state is None:
                continue
            seed_distance, seed_confidence, seed_rationale = seed_state
            for target, edge_confidence, relation in self.adjacency[seed]:
                if relation not in self.config.expansion_relations:
                    continue
                tag = f"RESULT_EXPANSION:{relation}:{seed}->{target}"
                state = (seed_distance + 1,
                         min(seed_confidence, edge_confidence) * self.config.expansion_decay,
                         seed_rationale + (tag,))
                previous = best.get(target)
                # Duplicate targets keep the highest confidence, then the shortest path, then tag order.
                if previous is None or rank(state) < rank(previous[2]):
                    best[target] = (seed, relation, state)
        expanded: dict[str, tuple[int, float, tuple[str, ...]]] = {}
        for target, (seed, relation, state) in best.items():
            distance, confidence, rationale = state
            existing = states.get(target)
            if existing is None:
                if not addable(target) or included_count >= self.config.max_candidates:
                    continue
                expanded[target] = state
                included_count += 1
                self.trace.emit("retrieval_result_expansion", node_id=target, seed=seed,
                                relation=relation, confidence=confidence, added=True)
                continue
            if not self.config.expansion_boost_existing or confidence <= existing[1]:
                continue
            expanded[target] = (existing[0], confidence, existing[2] + (rationale[-1],))
            self.trace.emit("retrieval_result_expansion", node_id=target, seed=seed,
                            relation=relation, confidence=confidence, boosted=True)
        return expanded

    def _component_dependents(self, anchors: list[str], states: dict[str, Any],
                              include: Callable[[dict[str, Any]], bool] | None) -> dict[str, tuple[int, float, tuple[str, ...]]]:
        """Callers in components that depend on an anchor's component (spec RT-1 §4.1).

        Args:
            anchors: Anchor node ids of this query.
            states: Candidates already reached by the walk; they are not added again.
            include: Optional evaluation filter applied to every added symbol.
        """
        added: dict[str, tuple[int, float, tuple[str, ...]]] = {}
        # The limit holds per (dependent, component) pair, however many anchors
        # share the component; total additions are at most pairs x limit and
        # sit outside the walk's candidate quota.
        anchor_components = sorted({component for anchor in anchors
                                    for component in self._component_of_path.get(self.nodes[anchor].get("path") or "", [])})
        for component in anchor_components:
            for dependent in sorted(self._dependents.get(component, ())):
                calls = self._component_calls.get((dependent, component), {})
                ranked = sorted(calls, key=lambda node_id: (-len(calls[node_id]), node_id))
                kept = 0
                for node_id in ranked:
                    if kept >= self.config.dependent_symbols_per_component:
                        break
                    node = self.nodes[node_id]
                    if node_id in states or node_id in added or not self._eligible(node) or (
                            include is not None and (not include(node) or node["qualified_name"].startswith("tests."))):
                        continue
                    added[node_id] = (2, max(calls[node_id]),
                                      ("COMPONENT_DEPENDENT", f"DEPENDS_ON:{dependent}->{component}"))
                    kept += 1
                    self.trace.emit("retrieval_component_dependent", node_id=node_id,
                                    dependent_component=dependent, component=component)
        return added

    def _trace_seeds(self, overlay: TaskOverlay, task_words: frozenset[str],
                     include: Callable[[dict[str, Any]], bool] | None) -> tuple[str | None, list[str]]:
        """Port symbols of the top TRACES_TO component, as weak seeds (spec RT-1 §4.3).

        Args:
            overlay: Task overlay holding the issue's TRACES_TO edges.
            task_words: Words of the issue, used to prefer matching Port symbols.
            include: Optional evaluation filter applied to every seed.
        """
        issue_id = overlay.nodes[0]["id"]
        ranked = rank_component_traces(edge for edge in overlay.edges
                                       if edge["type"] == "TRACES_TO" and edge["source_id"] == issue_id)
        if not ranked or ranked[0]["confidence"] < 0.7:
            return None, []
        component = ranked[0]["target_id"]
        symbols = set()
        for node in self.nodes.values():
            if node["type"] != "Port" or node["properties"].get("owner_component_id") != component:
                continue
            symbol = self.nodes.get(node["properties"].get("symbol_id") or "")
            if symbol is None or not self._eligible(symbol) or (
                    include is not None and (not include(symbol) or symbol["qualified_name"].startswith("tests."))):
                continue
            symbols.add(symbol["id"])
        ordered = sorted(symbols, key=lambda node_id: (-len(_words(self.nodes[node_id]["name"]) & task_words), node_id))
        return component, ordered[:self.config.dependent_symbols_per_component]

    def _anchor_seed_limit(self) -> int:
        # Every given anchor is a seed (§9.2); the candidate limit is the only resource limit.
        return self.config.max_candidates

    def _walk(
        self, starts: list[str], scores: dict[str, float],
        include: Callable[[dict[str, Any]], bool] | None = None,
        *, task_words: set[str] | frozenset[str] | None = None,
        relations: set[str] | None = None,
        diagnostic_scores: dict[str, float] | None = None,
        seed_rationales: dict[str, tuple[str, ...]] | None = None,
        topic_words: frozenset[str] = frozenset(),
    ) -> tuple[dict[str, tuple[int, float, tuple[str, ...]]], bool]:
        def counts(node_id: str) -> bool:
            node = self.nodes[node_id]
            return include is None or (include(node) and not node["qualified_name"].startswith("tests."))

        hard_cap = self.config.max_candidates * 4
        kept = 0
        states: dict[str, tuple[int, float, tuple[str, ...]]] = {}
        queue = []
        def priority(node_id: str, distance: int, confidence: float, rationale=("TASK_ANCHOR",)) -> float:
            similarity = self._path_similarity(node_id, distance, rationale, task_words, diagnostic_scores, topic_words) if task_words else 0.0
            return 0.5 * similarity + 0.3 * confidence / (1 + distance)

        def path_order(node_id, state):
            distance, confidence, rationale = state
            relevance = priority(node_id, distance, confidence, rationale) if task_words and self.config.prefer_relevant_paths else 0.0
            # Preserve shortest-hop semantics. At the same hop, a broad
            # containment path must not hide stronger issue dependency evidence.
            return distance, -relevance, -confidence, rationale

        ordered = sorted(set(starts), key=lambda node_id: (
            -priority(node_id, 0, scores.get(node_id, 1.0)), node_id))
        limited = False
        for node_id in ordered:
            counted = counts(node_id)
            if (counted and kept >= self._anchor_seed_limit()) or len(states) >= hard_cap:
                limited = True
                continue
            confidence = scores.get(node_id, 1.0)
            rationale = (seed_rationales or {}).get(node_id, ("TASK_ANCHOR",))
            states[node_id] = (0, confidence, rationale)
            kept += int(counted)
            heapq.heappush(queue, (-priority(node_id, 0, confidence), 0, -confidence, node_id, rationale))
        # Pending neighbors do not consume the candidate quota until selected.
        # This lets all anchors compete, rather than letting the first broad
        # API fill the quota with its callers before other anchors expand.
        pending: dict[str, tuple[int, float, tuple[str, ...]]] = {}
        while queue:
            _, distance, negative, node_id, rationale = heapq.heappop(queue)
            state = (distance, -negative, rationale)
            if node_id in pending and pending[node_id] == state:
                del pending[node_id]
                if node_id not in states:
                    if counts(node_id):
                        if kept >= self.config.max_candidates:
                            limited = True
                            continue
                        kept += 1
                    elif len(states) >= hard_cap:
                        limited = True
                        continue
                states[node_id] = state
            if states.get(node_id) != state or distance >= self.config.max_hops:
                continue
            neighbors = self.adjacency[node_id]
            if task_words:
                neighbors = sorted(neighbors, key=lambda item: (
                    0 if item[2] in _SEMANTIC_RELATIONS else 1,
                    -self._task_similarity(self.nodes[item[0]], task_words, diagnostic_scores, topic_words), -item[1], item[0], item[2]))
            for target, edge_confidence, relation in neighbors:
                if relations is not None and relation not in relations:
                    continue
                path = rationale + (f"{relation}:{node_id}->{target}",)
                candidate = (distance + 1, min(-negative, edge_confidence), path)
                existing = pending.get(target, states.get(target))
                if existing is not None and path_order(target, existing) <= path_order(target, candidate):
                    continue
                pending[target] = candidate
                semantic_bonus = 0.05 if relation in _SEMANTIC_RELATIONS else 0.0
                heapq.heappush(queue, (-priority(target, candidate[0], candidate[1], path) - semantic_bonus,
                                      candidate[0], -candidate[1], target, candidate[2]))
        return states, limited

    def _path_similarity(self, node_id, distance, rationale, task_words, diagnostic_scores=None, topic_words=frozenset()) -> float:
        direct = self._task_similarity(self.nodes[node_id], task_words, diagnostic_scores, topic_words)
        relations = _SEMANTIC_RELATIONS
        # A dependency need not repeat the API name from the issue. Propagate
        # relevance only along semantic relations; file/sibling membership
        # alone must not make unrelated code relevant.
        # A result-expansion step is an ordinary relation step for relevance (spec 2026-12-08).
        steps = [step.removeprefix("RESULT_EXPANSION:") for step in rationale[1:]]
        if not distance or not steps or any(step.split(":", 1)[0] not in relations for step in steps):
            return direct
        origin = steps[0].split(":", 1)[1].split("->", 1)[0]
        if origin not in self.nodes:
            return direct
        inherited = self._task_similarity(self.nodes[origin], task_words, diagnostic_scores, topic_words) * 0.7 ** distance
        return max(direct, inherited)

    def _task_similarity(self, node: dict[str, Any], task_words: set[str], diagnostic_scores=None, topic_words=frozenset()) -> float:
        return self._similarity_cache(node['id'], frozenset(task_words), frozenset(topic_words),
                                      (diagnostic_scores or {}).get(node['id'], 0.0),
                                      bool(self.config.use_source_evidence and self._source_evidence))

    def _score_task_similarity(self, node_id, task_words, topic_words, diagnostic_score, has_source) -> float:
        # Rare API words carry more evidence than ubiquitous helpers. IDF
        # depends only on source symbol names, never on benchmark labels.
        def similarity(names, context):
            matched = sum(self._name_idf.get(word, self._max_name_idf) for word in sorted(names & task_words))
            vocabulary = sum(self._name_idf.get(word, self._max_name_idf) for word in sorted(names))
            specificity = min(1.0, matched / (2 * self._max_name_idf))
            contextual = (self._source_evidence.similarity(node_id, task_words)
                          if has_source and node_id in self._source_evidence.terms
                          else len(context & task_words) / max(1, len(context)))
            return 0.8 * specificity * matched / max(1.0, vocabulary) + 0.2 * contextual
        focused = (.5 * self._source_evidence.similarity(node_id, topic_words)
                   if has_source and topic_words and node_id in self._source_evidence.terms else 0.0)
        return max(max(similarity(names, context) for names, context in self._spellings[node_id]),
                   diagnostic_score, focused)

    @property
    def stored_sources(self) -> dict[str, bytes] | None:
        """The graph's stored source this retriever reads, or None when it reads the working tree."""
        return self._stored_sources

    def _verify_snapshot(self) -> dict[str, bytes]:
        if self._stored_sources is not None:
            return self._stored_sources
        actual = {path.relative_to(self.root).as_posix() for path in discover_python_files(self.root)}
        if actual != set(self.files):
            raise GraphError("Source file set differs from graph snapshot; rebuild graph",
                             details={"reason": "source_snapshot_mismatch",
                                      "added": sorted(actual - set(self.files)),
                                      "missing": sorted(set(self.files) - actual)})
        sources = {}
        for relative, node in sorted(self.files.items()):
            path = PurePosixPath(relative)
            if path.is_absolute() or PureWindowsPath(relative).drive or ".." in path.parts or path.as_posix() != relative:
                raise GraphError("Invalid repository-relative graph source path")
            resolved = (self.root / relative).resolve()
            if not resolved.is_relative_to(self.root):
                raise GraphError("Graph source path escapes repository root")
            try:
                data = resolved.read_bytes()
            except OSError as error:
                raise GraphError("Cannot read graph source; rebuild graph", details={"path": relative}) from error
            if _hash(data) != node.get("content_hash"):
                raise GraphError("Source content differs from graph snapshot; rebuild graph", details={"path": relative})
            sources[relative] = data
        return sources

    @staticmethod
    def _snippet(node: dict[str, Any], data: bytes) -> str:
        source_range = node["range"]
        start, end = source_range["start_byte"], source_range["end_byte"]
        if not 0 <= start <= end <= len(data):
            raise GraphError("Graph source byte range is out of bounds")
        for prefix, offset in (("start", start), ("end", end)):
            head = data[:offset]
            line = head.count(b"\n") + 1
            column = len(head.rsplit(b"\n", 1)[-1])
            if (line, column) != (source_range[f"{prefix}_line"], source_range[f"{prefix}_col"]):
                raise GraphError("Graph byte range does not match line/column metadata")
        snippet = data[start:end]
        if _hash(snippet) != node.get("content_hash"):
            raise GraphError("Graph snippet content hash mismatch; rebuild graph")
        try:
            return snippet.decode("utf-8")
        except UnicodeDecodeError as error:
            raise GraphError("Snippet cannot be decoded as UTF-8") from error


def _number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _words(text: str) -> set[str]:
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return {match.lower() for match in _WORDS.findall(expanded)}


# RT-1 profile chosen on 25 dev tasks (spec RT-1 §5; configs/rt1/rt1_config.json):
# only MAY_CALL decay raised recall without lowering MRR. The default stays frozen.
RT1_CONFIG = RetrievalConfig(may_call_factor=0.5)
