"""W9 impact interchange contract. No graph traversal, patch apply or model imports."""
from __future__ import annotations

import hashlib
import json
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Hash = Annotated[str, Field(pattern=r'^sha256:[0-9a-f]{64}$')]
Text = Annotated[str, Field(min_length=1, pattern=r'\S')]


def canonical_hash(value: dict) -> str:
    """Hash canonical JSON (not raw file bytes). Nonfinite numbers are rejected."""
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':'), allow_nan=False).encode('utf-8')
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


class _Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class ImpactRange(_Contract):
    """Baseline range: one-based lines, zero-based UTF-8 columns, exclusive end."""
    start_line: int = Field(ge=1)
    start_col: int = Field(ge=0)
    end_line: int = Field(ge=1)
    end_col: int = Field(ge=0)

    @model_validator(mode='after')
    def ordered(self) -> ImpactRange:
        if (self.end_line, self.end_col) <= (self.start_line, self.start_col):
            raise ValueError('Baseline symbol range must be nonempty and ordered')
        return self


class ChangeSpan(_Contract):
    """Changed block within a hunk; context-only lines excluded by the producer."""
    hunk_index: int = Field(ge=1)
    old_start: int = Field(ge=0)
    old_count: int = Field(ge=0)
    new_start: int = Field(ge=0)
    new_count: int = Field(ge=0)

    @model_validator(mode='after')
    def valid_coordinates(self) -> ChangeSpan:
        if not self.old_count and not self.new_count:
            raise ValueError('Change span must change at least one line')
        if (self.old_count and self.old_start == 0) or (self.new_count and self.new_start == 0):
            raise ValueError('Nonempty side needs a one-based start')
        return self


def _relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if (any(c in value for c in ('\\', ':', '\0', '\r', '\n'))
            or path.is_absolute() or '..' in path.parts or '.git' in path.parts
            or path.as_posix() != value or value == '.' or value.startswith('-')):
        raise ValueError('Expected normalized repository-relative POSIX source path')
    return value


class _Located(_Contract):
    path: Text

    @field_validator('path')
    @classmethod
    def relative_path(cls, value: str) -> str:
        return _relative_path(value)


class ChangedNode(_Located):
    node_id: Text
    kind: Literal['Function', 'Method', 'Class']
    source_range: ImpactRange
    basis: Literal['baseline_changed_lines', 'insertion_in_existing_scope']
    spans: list[ChangeSpan] = Field(min_length=1)

    @model_validator(mode='after')
    def unique_spans(self) -> ChangedNode:
        keys = [tuple(span.model_dump().values()) for span in self.spans]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate supporting span')
        return self


class UnmappedChange(_Located):
    span: ChangeSpan
    reason: Literal['NO_BASELINE_SYMBOL_AT_INSERTION', 'MODULE_LEVEL_CHANGE',
                    'NO_MATCHING_BASELINE_SYMBOL', 'AMBIGUOUS_BASELINE_SYMBOL',
                    'UNSUPPORTED_SOURCE', 'MAPPING_LIMIT']


# LIFT is the proposal's Lift mapping (code -> Component), not a graph edge.
# READS_CHANGED_VARIABLE / SHARES_STATE: opt-in impact flag follow_variable_readers (spec 2026-11-15 §3 A).
# MAY_CALL: caller reached only through a MAY_CALL guess; NAMED_TEST: test in test_<module>.py (spec 2026-12-03).
ImpactRelation = Literal['CALLS', 'IMPORTS', 'INHERITS', 'TESTS', 'LIFT', 'EXPOSES_PORT', 'CONSUMES_PORT', 'DEPENDS_ON',
                         'READS_CHANGED_VARIABLE', 'SHARES_STATE', 'MAY_CALL', 'NAMED_TEST']


class ImpactedNode(_Contract):
    """Baseline node reached from a changed node. Lifting to Port or Component costs no hop."""
    path: Text | None  # None only for a Component, which spans several files
    node_id: Text
    qualified_name: Text  # display only; node_id stays the identity
    kind: Literal['Module', 'Class', 'Function', 'Method', 'Test', 'Port', 'Component']
    hops: int = Field(ge=0)
    relation: ImpactRelation
    via: Text  # node one hop closer to a changed node

    @field_validator('path')
    @classmethod
    def relative_path(cls, value: str | None) -> str | None:
        return None if value is None else _relative_path(value)

    @model_validator(mode='after')
    def consistent(self) -> ImpactedNode:
        if self.via == self.node_id:
            raise ValueError('Impacted node cannot be reached through itself')
        if self.path is None and self.kind != 'Component':
            raise ValueError('Only a Component can have no source path')
        if self.hops == 0 and self.kind not in ('Port', 'Component'):
            raise ValueError('Only a Port or Component can be reached without a hop')
        return self


class UnsupportedRelation(_Contract):
    """Relation the walk does not follow, so impact through it is unknown, not absent."""
    relation: Text
    reason: Literal['NOT_TRAVERSED', 'UNRESOLVED_CALL_SITES']
    count: int | None = Field(default=None, ge=0)


class ImpactedNodes(_Contract):
    status: Literal['NOT_COMPUTED', 'COMPLETE', 'PARTIAL'] = 'NOT_COMPUTED'
    items: list[ImpactedNode] = Field(default_factory=list)
    max_hops: int | None = Field(default=None, ge=1)
    max_nodes: int | None = Field(default=None, ge=1)
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    traversed: list[ImpactRelation] = Field(default_factory=list)
    unsupported: list[UnsupportedRelation] = Field(default_factory=list)
    # Only when an opt-in impact flag is on (spec 2026-11-15 §3): flags, variable_seeds, narrowed_by_dataflow,
    # dataflow_fallbacks. Left out of canonical_json when None, so default reports keep their bytes.
    extensions: dict[str, Any] | None = None

    @model_validator(mode='after')
    def consistent(self) -> ImpactedNodes:
        limits = (self.max_hops, self.max_nodes, self.min_confidence)
        if self.status == 'NOT_COMPUTED':
            if self.items or self.traversed or self.unsupported or limits != (None, None, None):
                raise ValueError('NOT_COMPUTED impact cannot carry traversal results')
            return self
        if None in limits or not self.traversed:
            raise ValueError('Computed impact needs its limits and traversed relations')
        ids = [item.node_id for item in self.items]
        if len(ids) != len(set(ids)) or len(self.traversed) != len(set(self.traversed)):
            raise ValueError('Duplicate impacted node or relation')
        if any(item.relation not in self.traversed or item.hops > self.max_hops for item in self.items):
            raise ValueError('Impacted node outside the declared traversal')
        if len(self.items) > self.max_nodes:
            raise ValueError('Impacted nodes exceed max_nodes')
        return self


class UnavailableRiskFeature(_Contract):
    name: Text
    available: Literal[False] = False
    value: None = None
    reason: Literal['NOT_COMPUTED', 'NO_CHANGED_NODES'] = 'NOT_COMPUTED'

    @field_validator('available', mode='before')
    @classmethod
    def boolean_only(cls, value: bool) -> bool:
        if type(value) is not bool:
            raise ValueError('Availability must be a boolean')
        return value


class AvailableRiskFeature(_Contract):
    name: Text
    available: Literal[True]
    value: bool | int


class RiskReport(_Contract):
    status: Literal['NOT_COMPUTED', 'COMPLETE'] = 'NOT_COMPUTED'
    features: list[AvailableRiskFeature | UnavailableRiskFeature] = Field(default_factory=list)

    @model_validator(mode='after')
    def consistent(self) -> RiskReport:
        names = [feature.name for feature in self.features]
        if len(names) != len(set(names)):
            raise ValueError('Duplicate risk feature')
        if self.status == 'NOT_COMPUTED' and any(feature.available for feature in self.features):
            raise ValueError('NOT_COMPUTED risk cannot carry measured features')
        return self


class MappingLimits(_Contract):
    scope: Literal['baseline-symbol-mapping'] = 'baseline-symbol-mapping'
    status: Literal['COMPLETE', 'PARTIAL'] = 'COMPLETE'
    truncated: bool = False
    reasons: list[Text] = Field(default_factory=list)
    max_diff_bytes: int = Field(default=256 * 1024, gt=0)
    max_files: int = Field(default=5, gt=0)
    max_changed_lines: int = Field(default=500, gt=0)
    unsupported_operations: list[Literal['add_file', 'delete_file', 'rename_file']] = Field(
        default_factory=lambda: ['add_file', 'delete_file', 'rename_file'])

    @model_validator(mode='after')
    def honest_completion(self) -> MappingLimits:
        if self.status == 'COMPLETE' and (self.truncated or self.reasons):
            raise ValueError('Complete mapping cannot carry truncation or limit reasons')
        if self.status == 'PARTIAL' and not self.reasons:
            raise ValueError('Partial mapping needs explicit limit reasons')
        return self


class LostPort(_Located):
    """Port of the baseline graph with no counterpart after the patch."""
    port_id: Text
    qualified_name: Text
    export: Literal['public_name', 'dunder_all', 'route']
    owner_component_id: Text
    consumers: list[Text]  # Components with CONSUMES_PORT to this Port in the baseline graph
    api_reason: Text | None  # check_api reason for the same symbol, when it reported one


class RemovedApi(_Located):
    """Public API check_api saw removed that is not a Port, such as a class or a constant."""
    symbol: Text  # name inside the file


class UncheckedPath(_Located):
    reason: Literal['AFTER_PARSE_FAILED', 'AFTER_EXTRACT_FAILED', 'AFTER_TOO_LARGE', 'ROUTE_FACTS_UNAVAILABLE']


class PortCheck(_Contract):
    """Ports and public API lost by a patch. PARTIAL means unknown for the listed paths, not safe."""
    status: Literal['NOT_COMPUTED', 'COMPLETE', 'PARTIAL'] = 'NOT_COMPUTED'
    checked_paths: list[Text] = Field(default_factory=list)  # also lists a file in `unchecked` for its route Ports only
    lost: list[LostPort] = Field(default_factory=list)
    removed_api: list[RemovedApi] = Field(default_factory=list)
    unchecked: list[UncheckedPath] = Field(default_factory=list)

    @model_validator(mode='after')
    def consistent(self) -> PortCheck:
        if self.status == 'NOT_COMPUTED' and (self.checked_paths or self.lost or self.removed_api or self.unchecked):
            raise ValueError('NOT_COMPUTED port check cannot carry results')
        if (self.status == 'PARTIAL') != bool(self.unchecked) and self.status != 'NOT_COMPUTED':
            raise ValueError('A port check is PARTIAL exactly when some path is unchecked')
        return self


class ImpactReport(_Contract):
    repo_key: Text
    repository_revision: Text
    graph_version: Text
    graph_hash: Hash
    source_hash: Hash
    patch_hash: Hash
    source_scope: Literal['python-inventory'] = 'python-inventory'
    changed: list[ChangedNode]
    unmapped: list[UnmappedChange]
    impacted: ImpactedNodes = Field(default_factory=ImpactedNodes)
    risk: RiskReport = Field(default_factory=RiskReport)
    limits: MappingLimits = Field(default_factory=MappingLimits)
    port_check: PortCheck = Field(default_factory=PortCheck)

    @model_validator(mode='after')
    def unique_entries(self) -> ImpactReport:
        ids = [node.node_id for node in self.changed]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate node ID; combine supporting spans into one entry')
        unmapped = [canonical_hash(item.model_dump()) for item in self.unmapped]
        if len(unmapped) != len(set(unmapped)):
            raise ValueError('Duplicate unmapped entry')
        return self

    def canonical_json(self) -> str:
        """Stable collection ordering without mutating the report or its lists."""
        data = self.model_dump(mode='json')
        if data['impacted'].get('extensions') is None:
            data['impacted'].pop('extensions', None)
        for node in data['changed']:
            node['spans'].sort(key=lambda span: tuple(span.values()))
        data['changed'].sort(key=lambda node: (node['path'], node['node_id']))
        data['unmapped'].sort(key=lambda item: json.dumps(item, sort_keys=True))
        data['impacted']['items'].sort(key=lambda item: (item['hops'], item['path'] or '', item['node_id']))
        data['impacted']['traversed'].sort()
        data['impacted']['unsupported'].sort(key=lambda item: json.dumps(item, sort_keys=True))
        data['risk']['features'].sort(key=lambda item: item['name'])
        data['limits']['reasons'].sort()
        data['limits']['unsupported_operations'].sort()
        check = data['port_check']
        check['checked_paths'].sort()
        for port in check['lost']:
            port['consumers'].sort()
        check['lost'].sort(key=lambda port: (port['path'], port['port_id']))
        check['removed_api'].sort(key=lambda item: (item['path'], item['symbol']))
        check['unchecked'].sort(key=lambda item: (item['path'], item['reason']))
        return json.dumps(data, sort_keys=True, ensure_ascii=False,
                          separators=(',', ':'), allow_nan=False)
