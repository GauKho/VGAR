"""Create an external workflow profile; do not write into the target repository."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from vgar.mcp.proposal.locking import no_links
from .config import PolicyConfig, write_json
from .workflow import WorkflowConfig
from .paths import package_directory


def install(template: Path, repo: Path, output: Path, opencode: Path, *, coding_model="opencode/big-pickle",
            selectors=("tests",), xdg_data=None, xdg_cache=None):
    repo, output, opencode = (no_links(p).resolve() for p in (repo, output, opencode))
    if not repo.is_dir() or not opencode.is_file():
        raise ValueError("Repository or OpenCode binary is missing")
    if output.is_relative_to(repo) or repo.is_relative_to(output):
        raise ValueError("Profile output must be separate from the repository")
    if (repo / "opencode.json").exists() or (repo / "opencode.jsonc").exists() or (repo / ".opencode").exists():
        raise ValueError("Use a clean dev workspace: project OpenCode configuration could override the pinned profile")
    # Do not overwrite an earlier run/profile, including an incomplete setup.
    original = PolicyConfig.load(template)
    cfg = original.model_copy(update={"repo_root": str(repo), "runtime_root": str(output / "runtime"),
        "graph_cache_database": str(output / 'runtime/coding-graph.db') if original.graph_cache_database or original.policy_profile=='xlam-tools-v1' else None})
    cfg.check_runtime()
    for executable in (cfg.worker_python, cfg.mcp_python):
        if not Path(executable).is_file():
            raise ValueError(f"Python interpreter missing: {executable}")
    plugin = package_directory(cfg.source_root,'vgar_policy') / 'opencode_plugin'
    if not (plugin / 'package.json').is_file():
        raise ValueError('VGAR Stats plugin is missing from this source release')
    data_home = no_links(Path(xdg_data or opencode.parent / 'user-data')).resolve()
    cache_home = no_links(Path(xdg_cache or opencode.parent / 'user-cache')).resolve()
    if any(path.is_relative_to(repo) for path in (data_home, cache_home)):
        raise ValueError('OpenCode data/cache must be outside the target repository')
    output.mkdir(parents=True, exist_ok=False)
    temp = output / "runtime/tmp"
    temp.mkdir(parents=True)
    env = {"PYTHONPATH": os.pathsep.join([str(Path(cfg.source_root) / "src"), cfg.source_root]),
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_DOTENV_DISABLED": "1",
           "VGAR_LEASE_ROOT": str(repo), "VGAR_REPOSITORY_ROOT": str(repo),
           "VGAR_GRAPH_BACKEND": "sqlite", "VGAR_GRAPH_DATABASE": str(output / "runtime/coding-graph.db"),
           "VGAR_ALLOWED_SELECTORS": json.dumps(list(selectors)), "VGAR_JOERN": "off", "VGAR_JARVIS": "off",
           "VGAR_GRAPH_BUILD_TIMEOUT_SECONDS": "900", "VGAR_MCP_LOG_LEVEL": "INFO",
           "TMP": str(temp), "TEMP": str(temp), "TMPDIR": str(temp)}
    servers = {}
    for name in ("graph", "repository", "execution"):
        servers["vgar-" + name] = {"type": "local", "command": [cfg.mcp_python, "-B", "-m", "vgar.mcp.servers." + name + "_server"],
            "cwd": str(repo), "environment": {**env, "VGAR_MCP_AUDIT_LOG": str(output / "runtime" / (name + "-audit.jsonl"))},
            "codemode": False, "protocol": "2026-07-28"}
    write_json(output / "policy.json", cfg.model_dump())
    write_json(output / "opencode.json", {"$schema": "https://opencode.ai/config.json", "model": coding_model,
        "plugins": [str(plugin)],
        "mcp": {"timeout": {"startup": 60000, "catalog": 45000, "execution": 900000}, "servers": servers}})
    workflow = WorkflowConfig(policy_config=str(output / "policy.json"), opencode_binary=str(opencode),
        opencode_config=str(output / "opencode.json"), coding_model=coding_model,
        xdg_data_home=str(data_home), xdg_cache_home=str(cache_home))
    write_json(output / "workflow.json", workflow.model_dump())
    # Single-quote PowerShell literals correctly, including paths with apostrophes.
    def ps(value):
        return "'" + str(value).replace("'", "''") + "'"
    launcher = "\n".join([
        "param([ValidateSet('on','off')][string]$Mode='off', [switch]$PrepareOnly, [string]$IssueFile=(Join-Path $PSScriptRoot 'issue.txt'))",
        "$ErrorActionPreference='Stop'",
        "$env:PYTHONPATH=" + ps(os.pathsep.join([str(Path(cfg.source_root) / "src"), cfg.source_root])),
        "$env:PYTHONUTF8='1'", "$env:PYTHONDONTWRITEBYTECODE='1'", "$env:PYTHON_DOTENV_DISABLED='1'",
        "$runArgs=@('-B','-m','vgar_policy.workflow','--config',(Join-Path $PSScriptRoot 'workflow.json'),'--issue-file',$IssueFile,'--mode',$Mode)",
        "if ($PrepareOnly) { $runArgs += '--prepare-only' }",
        "& " + ps(cfg.mcp_python) + " @runArgs", "exit $LASTEXITCODE", ""])
    (output / "start.ps1").write_text(launcher, encoding="utf-8")
    (output / "resume.ps1").write_text("\n".join([
        "$ErrorActionPreference='Stop'",
        "$env:PYTHONPATH="+ps(os.pathsep.join([str(Path(cfg.source_root)/'src'),cfg.source_root])),
        "$env:PYTHONUTF8='1'", "$env:PYTHONDONTWRITEBYTECODE='1'",
        "& "+ps(cfg.mcp_python)+" -B -m vgar_policy.stats_open --profile $PSScriptRoot",
        "exit $LASTEXITCODE", ""]),encoding='utf-8')
    (output / "RUN.txt").write_text(
        "1. Put the original issue in issue.txt, or pass -IssueFile an absolute path.\n"
        "2. CPU readiness (no model request): python -m vgar_policy.preflight --config workflow.json\n"
        "3. start.ps1 -Mode on -PrepareOnly : actual local finetuned retrieval; save handoff without coding.\n"
        "4. start.ps1 -Mode on : retrieve once, validate source, then open OpenCode with context or explicit fallback.\n"
        "5. start.ps1 -Mode off : skip policy/weights, original issue goes to the same coding model and original MCP tools.\n"
        "Use a fresh source workspace per comparison. Do not compare a fixed repo with an unfixed repo.\n"
        "Exit OpenCode using Ctrl+X then Q; keep PowerShell open until the Result ZIP line appears.\n"
        "Logs are in runtime/workflows/<id>, policy traces in runtime/runs/<id>; ZIP excludes DB/weights.\n"
        "OpenCode 2.4.2: /vgarstat or Ctrl+G opens live local statistics; D toggles Details.\n"
        "An exported session/valid handoff is not a correctness score. Evaluate tests separately.\n"
        "The ZIP contains the issue, source excerpts and session content; inspect before sharing.\n", encoding="utf-8")
    return workflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("policy-template", "repo", "output", "opencode"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--coding-model", default="opencode/big-pickle")
    parser.add_argument("--selector", action="append", default=None)
    args = parser.parse_args()
    install(args.policy_template, args.repo, args.output, args.opencode,
            coding_model=args.coding_model, selectors=args.selector or ["tests"])
    print(f"Created external profile: {args.output}")


if __name__ == "__main__":
    main()
