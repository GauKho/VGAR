"""Tool-call parser kept local so installed packages need no notebook harness."""
from __future__ import annotations
import json
import re

_TOOL_CALL = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)


def parse_tool_calls(text: str) -> list[dict]:
    calls = []
    for block in _TOOL_CALL.findall(text):
        try:
            data = json.loads(block)
            calls.append({"name": str(data["name"]), "arguments": dict(data.get("arguments") or {})})
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            calls.append({"error": f"{type(error).__name__}: {error}"})
    return calls
