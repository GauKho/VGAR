from __future__ import annotations

import ast
import math
import re
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit

from vgar.contracts.schema import validate_graph_document


_LOCATION = re.compile(
    r"(?P<path>(?:[A-Za-z]:)?[\w./\\-]+\.py)"
    r"(?P<selector>(?:::[A-Za-z_]\w*)*)"
    r"(?:\[[^\]\r\n]*\])?"
    r"(?::(?P<line>-?\d+))?"
    r"(?![\w./\\-])"
)
_TRACEBACK = re.compile(
    r'File [\"\'](?P<path>[^\"\']+\.py)[\"\'], line (?P<line>-?\d+)'
    r'(?:,\s+in\s+[A-Za-z_]\w*)?'
)
_QUOTED_LOCATION = re.compile(
    r'[\"\'](?P<path>[^\"\'\r\n]+\.py)[\"\']'
    r'(?P<selector>(?:::[A-Za-z_]\w*)*)(?:\[[^\]\r\n]*\])?'
    r'(?::(?P<line>-?\d+))?'
)
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"}
_ROUTE = re.compile(
    r'(?<![\w/:])(?:(?P<method>GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)[ \t]+)?'
    r'(?P<route>/[A-Za-z0-9_{}<>:./-]*)(?![\w/])'
)
_SYMBOL = re.compile(r"\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\b")
_SYMBOL_TYPES = {"Class", "Function", "Method", "Test"}
_IGNORED_PROSE = re.compile(r"<!--.*?-->|https?://[^\s<>`]+", re.DOTALL)
_CODE = re.compile(
    r"(?P<fence>`{3,}|~{3,})[^\r\n]*\r?\n.*?(?P=fence)"
    r"|(?P<ticks>`{1,2})(?!`)[^`\r\n]+(?P=ticks)", re.DOTALL,
)
# These are still valid code names. Only unmarked narrative uses are weak.
_COMMON_PROSE_NAMES = frozenset({
    "a", "an", "and", "as", "at", "be", "by", "can", "class", "default",
    "error", "for", "from", "get", "in", "is", "it", "main", "make",
    "module", "name", "new", "not", "of", "on", "or", "read", "return",
    "search", "self", "set", "str", "string", "test", "the", "this", "to",
    "type", "use", "used", "using", "value", "with", "python", "version", "help",
})

_ENVIRONMENT_VERSION = re.compile(
    r"^[ \t]*(?:[*+-][ \t]+|#{1,6}[ \t]+)?(?:\*\*)?"
    r"[A-Za-z][A-Za-z0-9_. /()+-]*[ \t]+versions?(?:\*\*)?[ \t]*"
    r"(?::[^\r\n]*|=[^\r\n]*|(?=\r*$))", re.IGNORECASE | re.MULTILINE,
)
_HEADING = re.compile(r'^[ \t]*(?P<level>#{1,6})[ \t]+(?P<title>[^\r\n]*)', re.MULTILINE)
_ENVIRONMENT_TITLE = re.compile(
    r'(?:installed versions|version information|output of .*(?:show_versions\s*\(\s*\)|--version)|[\w. -]+\s+--version\s+output)',
    re.IGNORECASE,
)
_DETAILS = re.compile(r'<details\b[^>]*>.*?</details\s*>', re.IGNORECASE | re.DOTALL)


def _mask_environment(text):
    code = list(_CODE.finditer(text))
    spans = [match.span() for match in code]
    fences = [match.span() for match in code if match.group('fence')]
    headings = [match for match in _HEADING.finditer(text)
                if not any(start <= match.start() < end for start, end in fences)]
    details = list(_DETAILS.finditer(text))
    sections = []
    for index, heading in enumerate(headings):
        title = heading.group('title').replace('`', '').strip(' #*')
        if not _ENVIRONMENT_TITLE.fullmatch(title):
            continue
        # A template's details block can contain '# Paste output here' and
        # fenced logs. Bound the section by the closing tag, not those lines.
        block = next((block for block in details if block.start() >= heading.end()
                      and not text[heading.end():block.start()].strip()), None)
        end = block.end() if block else next(
            (next_heading.start() for next_heading in headings[index+1:]
             if len(next_heading.group('level')) <= len(heading.group('level'))), len(text))
        sections.append((heading.start(), end))
    for start, end in reversed(sections):
        text = text[:start] + re.sub(r'[^\r\n]', ' ', text[start:end]) + text[end:]
    return _ENVIRONMENT_VERSION.sub(
        lambda match: match.group() if any(start <= match.start() < end for start, end in spans)
        else ' ' * len(match.group()), text)


def _symbol_names(node):
    return [node['qualified_name'], *[alias['qualified_name']
            for alias in node['properties'].get('symbol_aliases', [])]]


@dataclass(frozen=True)
class _CodeScope:
    start: int
    end: int
    bound: frozenset[str]
    aliases: dict[str, str]
    import_spans: tuple[tuple[int, int], ...]


def _code_scopes(text: str) -> list[_CodeScope]:
    """Interpret fenced Python as data; malformed snippets keep lexical fallback."""
    scopes = []
    for match in _CODE.finditer(text):
        fence = match.group("fence")
        if not fence:
            continue
        body = match.group().split("\n", 1)[1].rsplit(fence, 1)[0]
        body_start = match.start() + match.group().index("\n") + 1
        try:
            tree = ast.parse(body)
        except (SyntaxError, ValueError, RecursionError):
            continue
        bound = {node.id for node in ast.walk(tree)
                 if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        # Definitions and arguments belong to the reproduction, just like
        # assigned variables. A local __init__ must not seed every constructor
        # in the repository. Member calls remain available as weak hints.
        bound.update(node.name for node in ast.walk(tree)
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        bound.update(node.arg for node in ast.walk(tree) if isinstance(node, ast.arg))
        bound.update(ast.unparse(node) for node in ast.walk(tree)
                     if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store))
        aliases = {}
        import_spans = []
        lines = body.splitlines(keepends=True)
        def offset(line: int, byte_column: int) -> int:
            return body_start + sum(len(value) for value in lines[:line - 1]) + len(
                lines[line - 1].encode("utf-8")[:byte_column].decode("utf-8"))
        # Nested-scope imports cannot resolve a receiver in the outer snippet.
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                import_spans.append((offset(node.lineno, node.col_offset), offset(node.end_lineno, node.end_col_offset)))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    aliases[alias.asname or alias.name.split(".")[0]] = (
                        alias.name if alias.asname else alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    if alias.name != "*":
                        aliases[alias.asname or alias.name] = node.module + "." + alias.name
        aliases = {name: target for name, target in aliases.items() if name not in bound}
        scopes.append(_CodeScope(match.start(), match.end(), frozenset(bound), aliases, tuple(import_spans)))
    return scopes


def issue_symbol_text(text: str) -> str:
    """Remove snippet-local bare variables from lexical ranking, preserving members."""
    text = _IGNORED_PROSE.sub(lambda match: " " * len(match.group()), text)
    text = _mask_environment(text)
    scopes = _code_scopes(text)
    code_spans = [match.span() for match in _CODE.finditer(text)]
    def replace(match: re.Match) -> str:
        token = match.group()
        scope = next((s for s in scopes if s.start <= match.start() < s.end), None)
        if scope and any(start <= match.start() < end for start, end in scope.import_spans):
            return " " * len(token)
        if scope and (token in scope.bound or ('.' not in token and token in scope.aliases)):
            return " " * len(token)
        if token.lower() in {'python', 'version'} and not any(start <= match.start() < end for start, end in code_spans):
            return ' ' * len(token)
        return token
    return _SYMBOL.sub(replace, text)


def issue_topic_text(text: str) -> str:
    """First narrative line supplies focus; reproduction syntax cannot be a title."""
    visible = issue_symbol_text(text)
    visible = _CODE.sub(lambda match: ' ' * len(match.group()) if match.group('fence') else match.group(), visible)
    return next((line.strip(' #*') for line in visible.splitlines() if line.strip(' #*')), '')


@dataclass(frozen=True)
class AnchorEvidence:
    kind: str
    matched_text: str
    source: str


@dataclass
class TaskAnchor:
    node_id: str
    path: str
    symbol: str
    score: float
    evidence: list[AnchorEvidence] = field(default_factory=list)


@dataclass(frozen=True)
class AmbiguousMatch:
    matched_text: str
    candidate_ids: list[str]


@dataclass
class AnchorResult:
    graph_version: str
    anchors: list[TaskAnchor]
    ambiguous_matches: list[AmbiguousMatch]
    unmatched_locations: list[str]


class TaskAnchorFinder:
    """M1 grounding over one validated snapshot; no source edits or model calls."""

    def __init__(self, document: dict[str, Any]) -> None:
        validate_graph_document(document)
        self.graph_version = document["graph_version"]
        self.nodes = sorted(
            (
                node for node in document["nodes"]
                if node["type"] in _SYMBOL_TYPES | {"File"} and node["path"]
            ),
            key=lambda node: node["id"],
        )
        self.files = {node["path"]: node for node in self.nodes if node["type"] == "File"}
        self._nodes_by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._symbols_by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._symbols_by_qualified_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.routes: dict[str, list[tuple[dict[str, Any], frozenset[str]]]] = {}
        for node in self.nodes:
            self._nodes_by_path[node["path"]].append(node)
            if node["type"] in _SYMBOL_TYPES:
                self._symbols_by_name[node["name"]].append(node)
                self._symbols_by_qualified_name[node["qualified_name"]].append(node)
                for alias in node['properties'].get('symbol_aliases', []):
                    self._symbols_by_name[alias['name']].append(node)
                    self._symbols_by_qualified_name[alias['qualified_name']].append(node)
            if node["type"] not in {"Function", "Method"}:
                continue
            for decorator in node["properties"].get("decorators", []):
                route = _static_route(decorator)
                if route is not None:
                    path, methods = route
                    self.routes.setdefault(path, []).append((node, methods))

        # G1 (spec 2026-11-23 §4.5): name parts of the code symbols an issue word can name.
        self._part_node = {node["id"]: node for node in self.nodes if node["type"] in {"Class", "Function", "Method"}}
        # Single-part names ("Customer") are whole-name matches, left to the exact symbol rules and G2.
        self._parts = {node_id: parts for node_id, node in self._part_node.items()
                       if len(parts := _name_parts(node["name"])) >= 2}
        self._part_index: dict[str, list[str]] = defaultdict(list)
        for node_id, parts in self._parts.items():
            for part in set(parts):
                self._part_index[part].append(node_id)
        self._part_df = {part: len(ids) for part, ids in self._part_index.items()}

    def find_task_anchors(
        self, issue_text: str, failing_tests: list[str] | None = None,
    ) -> AnchorResult:
        if not isinstance(issue_text, str):
            raise TypeError("issue_text must be a string")
        if failing_tests is not None and (
            not isinstance(failing_tests, list)
            or any(not isinstance(text, str) for text in failing_tests)
        ):
            raise TypeError("failing_tests must be a list of strings")
        anchors: dict[str, TaskAnchor] = {}
        ambiguous: dict[tuple[str, tuple[str, ...]], AmbiguousMatch] = {}
        unmatched: set[str] = set()
        prose_fallbacks: list[tuple[list[dict[str, Any]], AnchorEvidence]] = []

        def add(matches: list[dict[str, Any]], evidence: AnchorEvidence, score: float) -> None:
            ids = sorted({node["id"] for node in matches})
            if len(ids) > 1:
                ambiguous[(evidence.matched_text, tuple(ids))] = AmbiguousMatch(evidence.matched_text, ids)
                score = min(score, 0.5)
            for node in matches:
                anchor = anchors.setdefault(node["id"], TaskAnchor(
                    node["id"], node["path"], node["qualified_name"], score,
                ))
                anchor.score = max(anchor.score, score)
                if evidence not in anchor.evidence:
                    anchor.evidence.append(evidence)

        texts = [("issue", issue_text)] + [("failing_test", text) for text in sorted(set(failing_tests or []))]
        for source, text in texts:
            if source == "issue":
                # Repository links are file evidence, not prose tokens. Their line
                # numbers refer to another revision, so do not infer a local range.
                visible = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
                for link in re.finditer(r"https?://[^\s<>`]+", visible):
                    try:
                        url = urlsplit(link.group().rstrip(".,)"))
                    except ValueError:   # pasted logs hold URL-like text such as "http://['::',"
                        continue
                    if url.hostname not in {"github.com", "raw.githubusercontent.com"}:
                        continue
                    if url.hostname == "github.com" and "/blob/" not in url.path:
                        continue
                    path = unquote(url.path)
                    matches = [node for relative, node in self.files.items()
                               if path.endswith("/" + relative)]
                    if matches:
                        add(matches, AnchorEvidence("source_link", link.group(), source), 0.7)
                # Keep offsets stable so evidence still refers to the input text.
                text = _IGNORED_PROSE.sub(lambda match: " " * len(match.group()), text)
                text = _mask_environment(text)
            code_spans = [match.span() for match in _CODE.finditer(text)]
            code_scopes = _code_scopes(text) if source == "issue" else []
            consumed: list[tuple[int, int]] = []
            # Tracebacks carry their line number after a comma, rather than a colon.
            for pattern in (_TRACEBACK, _QUOTED_LOCATION, _LOCATION):
                for match in pattern.finditer(text):
                    if any(start <= match.start() < end for start, end in consumed):
                        continue
                    consumed.append(match.span())
                    path = match.group("path").replace("\\", "/")
                    if pattern is _TRACEBACK and is_absolute_path(path):
                        resolved = resolve_absolute_frame(path, self.files)
                        paths = [resolved] if resolved else []
                    else:
                        paths = self._match_paths(path)
                    selector = match.groupdict().get("selector") or ""
                    # A number this long is not a real line, and int() rejects very long ones.
                    line = int(match.group("line")) if match.group("line") and len(match.group("line")) < 20 else None
                    matches = []
                    for matched_path in paths:
                        candidates = self._nodes_by_path[matched_path]
                        if selector:
                            suffix = selector.replace("::", ".")
                            candidates = [
                                node for node in candidates if node["type"] == "Test"
                                and any(name.endswith(suffix) for name in _symbol_names(node))
                                and (line is None or _contains_line(node["range"], line))
                            ]
                        elif line is not None:
                            candidates = [
                                node for node in candidates
                                if _contains_line(node["range"], line)
                            ]
                            symbols = [node for node in candidates if node["type"] in _SYMBOL_TYPES]
                            if symbols:
                                size = min(node["range"]["end_byte"] - node["range"]["start_byte"] for node in symbols)
                                candidates = [node for node in symbols if node["range"]["end_byte"] - node["range"]["start_byte"] == size]
                            else:
                                candidates = [node for node in candidates if node["type"] == "File"]
                        else:
                            candidates = [self.files[matched_path]]
                        matches.extend(candidates)
                    kind = "pytest_selector" if selector else ("path_line" if line is not None else "path")
                    if matches:
                        add(matches, AnchorEvidence(kind, match.group(), source), 1.0 if selector else (0.95 if line is not None else 0.7))
                    else:
                        unmatched.add(match.group())

            for match in _ROUTE.finditer(text):
                if any(start <= match.start() < end for start, end in consumed):
                    continue
                method, route = match.group("method"), match.group("route")
                matches = [
                    node for node, methods in self.routes.get(route, [])
                    if method is None or method in methods
                ]
                if matches:
                    consumed.append(match.span())
                    add(matches, AnchorEvidence("route", match.group(), source), 0.9 if method else 0.85)
                else:
                    consumed.append(match.span())
                    unmatched.add(match.group())

            for match in _SYMBOL.finditer(text):
                if any(start <= match.start() < end for start, end in consumed):
                    continue
                token = match.group()
                scope = next((s for s in code_scopes if s.start <= match.start() < s.end), None)
                if scope and any(start <= match.start() < end for start, end in scope.import_spans):
                    continue
                if scope and token in scope.bound:
                    continue
                canonical = token
                imported = False
                if scope:
                    receiver, dot, member = token.partition(".")
                    if receiver in scope.aliases:
                        canonical = scope.aliases[receiver] + (dot + member if dot else "")
                        imported = True
                qualified = "." in token
                explicit = (source == "failing_test"
                            or any(start <= match.start() < end for start, end in code_spans)
                            or bool(re.match(r"\s*\(", text[match.end():])))
                matches = (self._symbols_by_qualified_name.get(canonical, []) if qualified or imported
                           else self._symbols_by_name.get(token, []))
                if not matches and "." in canonical:
                    # Issues commonly name Class.method without its module prefix.
                    # Keep all suffix matches; never guess an arbitrary receiver.
                    matches = [
                        node for node in self._symbols_by_name.get(canonical.rsplit(".", 1)[-1], [])
                        if any(name.endswith("." + canonical) for name in _symbol_names(node))
                    ]
                receiver_fallback = False
                if not matches and qualified and explicit and source == "issue" and not imported:
                    # An unknown receiver supplies a member-name hint, never a
                    # resolved call or a claim about the receiver's type.
                    matches = [node for node in self._symbols_by_name.get(token.rsplit(".", 1)[-1], [])
                               if node["type"] in {"Function", "Method", "Class"}]
                    receiver_fallback = bool(matches)
                if matches:
                    evidence = AnchorEvidence("receiver_member" if receiver_fallback else "symbol", token, source)
                    if not qualified and not explicit and token.lower() in _COMMON_PROSE_NAMES:
                        prose_fallbacks.append((matches, evidence))
                        continue
                    code_like = "_" in token or any(char.isupper() for char in token)
                    if code_like and token[0].isupper() and token[1:].islower() and _sentence_start(text, match.start()):
                        code_like = False   # G2 (spec 2026-11-23 §4.5): "Customer C003 ..." is prose, not a class
                    score = (0.8 if qualified or imported else 0.6 if source == "failing_test"
                             else 0.75 if explicit else 0.6 if code_like else 0.4)
                    if receiver_fallback:
                        score = 0.45
                    if not qualified and not explicit and len(matches) > 1:
                        score = min(score, 0.25)
                    add(matches, evidence, score)

            if source == "issue":
                # Spans another rule already judged (paths, routes, tracebacks) are not prose for G1 either.
                free = "".join(" " if any(start <= index < end for start, end in consumed) else char
                               for index, char in enumerate(text))
                groups: dict[str, list[tuple[dict[str, Any], float]]] = defaultdict(list)
                for node, part_score, named in self._name_part_matches(free):
                    groups[named].append((node, part_score))
                for named, group in groups.items():   # the same words naming several symbols stay ambiguous
                    add([node for node, _ in group], AnchorEvidence("name_part", named, source),
                        max(part_score for _, part_score in group))

        # A narrative-only request such as "read fails" must still be usable.
        # Common prose words cannot dilute more specific path/API/code evidence.
        if not anchors:
            for matches, evidence in prose_fallbacks:
                add(matches, evidence, 0.15)

        return AnchorResult(
            self.graph_version,
            sorted(anchors.values(), key=lambda item: (-item.score, item.path, item.symbol, item.node_id)),
            [ambiguous[key] for key in sorted(ambiguous)],
            sorted(unmatched),
        )

    def _name_part_matches(self, text: str) -> list[tuple[dict[str, Any], float, str]]:
        """G1 (spec 2026-11-23 §4.5): symbols whose rare name parts the issue's words name, best covered first."""
        words = {word for word in re.findall(r"[a-z]+", text.lower())
                 if len(word) >= 3 and word not in _COMMON_PROSE_NAMES}
        hits: dict[str, set[str]] = defaultdict(set)   # name part -> issue words naming it
        for word in words:
            for part in {word, *(word[:end] for end in range(_PREFIX_MIN, len(word)))}:
                if part in self._part_df:
                    hits[part].add(word)
        candidates = {node_id for part in hits if self._part_df[part] <= _RARE_PART_DF
                      for node_id in self._part_index[part]}
        total = len(self._parts)
        found = []
        for node_id in sorted(candidates):
            parts = set(self._parts[node_id])
            matched = parts & hits.keys()
            idf = {part: math.log(1 + total / self._part_df[part]) for part in parts}
            coverage = sum(idf[part] for part in matched) / sum(idf.values())
            if coverage > _MIN_COVERAGE:   # the named part must carry more than half the name
                node = self._part_node[node_id]
                found.append((node, 0.3 + 0.2 * coverage, " ".join(sorted(set().union(*(hits[p] for p in matched))))))
        found.sort(key=lambda item: (-item[1], item[0]["qualified_name"], item[0]["id"]))
        return found[:_MAX_NAME_PART_ANCHORS]

    def _match_paths(self, path: str) -> list[str]:
        if ".." in path.split("/") or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
            return []
        normalized = path.removeprefix("./")
        if normalized in self.files:
            return [normalized]
        return sorted(candidate for candidate in self.files if candidate.endswith("/" + normalized))


# G1 constants, fixed before measuring R1 (plan 2026-11-23 Task 8): never tuned on its results.
_RARE_PART_DF = 3
_MIN_COVERAGE = 0.5
_PREFIX_MIN = 4
_MAX_NAME_PART_ANCHORS = 5


def _name_parts(name: str) -> tuple[str, ...]:
    """Lower-case parts of an identifier, split on underscores and inner capitals."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return tuple(part.lower() for part in spaced.split("_") if part)


_BULLET = re.compile(r"(?:[-*•]|\d+[.)])")


def _sentence_start(text: str, position: int) -> bool:
    """True when ``position`` starts a sentence: text or line start, after ``.``/``!``/``?``/``:``, or after a bullet."""
    stripped = text[:position].rstrip(" \t")
    if not stripped or stripped.endswith(("\n", "\r", ".", "!", "?", ":")):
        return True
    line = stripped.rsplit("\n", 1)[-1].strip()
    return bool(_BULLET.fullmatch(line))


def is_absolute_path(path: str) -> bool:
    """Whether a forward-slash path is absolute on POSIX or Windows.

    Args:
        path: The path, with backslashes already turned into slashes.
    """
    return path.startswith("/") or re.match(r"^[A-Za-z]:", path) is not None


def resolve_absolute_frame(path: str, files: Collection[str]) -> str | None:
    """The repository file an absolute traceback path points at, or None when that is not certain.

    Args:
        path: The absolute path, with backslashes already turned into slashes.
        files: Repository-relative paths of the source files.
    """
    if ".." in path.split("/"):
        return None
    starts = [path.rfind(marker) + len(marker) for marker in ("/site-packages/", "/dist-packages/") if marker in path]
    if starts:
        rest = path[max(starts):]
        matches = [candidate for candidate in (rest, f"src/{rest}", f"lib/{rest}") if candidate in files]
        return matches[0] if len(matches) == 1 else None
    # Interpreter libraries: CPython or PyPy version directories, and the lib folder of an Anaconda or Miniconda install or env.
    if re.search(r"/(?:python|pypy)\d+(?:\.\d+)?/|/(?:ana|mini)conda\d*/(?:envs/[^/]+/)?lib/", path, re.IGNORECASE):
        return None
    # A file at the repository root has no directory to tell it from a same-named script elsewhere.
    return max((item for item in files if "/" in item and path.endswith(f"/{item}")), key=len, default=None)


def _contains_line(source_range: dict[str, int], line: int) -> bool:
    """A zero-column exclusive end does not include the following line."""
    end = source_range["end_line"] - (source_range["end_col"] == 0)
    return source_range["start_line"] <= line <= end


def _static_route(decorator: str) -> tuple[str, frozenset[str]] | None:
    """Read literal decorator metadata only; never import/execute app code."""
    if not isinstance(decorator, str):
        return None
    try:
        expression = ast.parse(decorator.lstrip("@").strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None
    if not isinstance(expression, ast.Call) or not isinstance(expression.func, ast.Attribute):
        return None
    verb = expression.func.attr
    if verb not in {"route", "api_route"} and verb.upper() not in _HTTP_METHODS:
        return None
    path = expression.args[0] if expression.args else next(
        (item.value for item in expression.keywords if item.arg in {"path", "rule"}), None,
    )
    if not isinstance(path, ast.Constant) or not isinstance(path.value, str) or not path.value.startswith("/"):
        return None
    if verb.upper() in _HTTP_METHODS:
        return path.value, frozenset({verb.upper()})
    method_arg = next((item.value for item in expression.keywords if item.arg == "methods"), None)
    if method_arg is None:
        return path.value, frozenset({"GET"})
    if not isinstance(method_arg, (ast.List, ast.Tuple, ast.Set)) or not method_arg.elts:
        return None
    if any(not isinstance(item, ast.Constant) or not isinstance(item.value, str) for item in method_arg.elts):
        return None
    methods = frozenset(item.value.upper() for item in method_arg.elts)
    return (path.value, methods) if methods <= _HTTP_METHODS else None
