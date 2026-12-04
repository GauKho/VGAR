"""RefactoringMiner on Windows for R1 ``--history graphdiff`` in WSL (layout: ``vgar.graph.refactorings``).

R1 reads the first-parent window ``read_commit_history(clone, revision=base_commit, max_commits=N)``.
In SWE-bench repositories most window commits are pull-request merges, and RM's ``-bc`` skips merge
commits (03/12 on astropy: 3 of 50 window commits matched). So RM runs ``-c <commit>`` once per window
commit that changes a ``.py`` file (a merge is compared with its first parent, like GraphDiff's ``ast``
side) and writes ``<out>/<commit>.json``, the one-commit layout ``detect_refactorings`` reads.
A commit already written is not run again, so tasks sharing history share the work.

In WSL, set ``VGAR_REFACTORINGMINER_OUTPUT`` to this folder (``/mnt/d/...``) and leave
``VGAR_REFACTORINGMINER_HOME`` unset.

Usage (Windows, from the repo):
    .venv\\Scripts\\python.exe spikes\\graphdiff_history\\precompute_rm.py --manifest configs\\m1\\w10_dev_manifest.json
        --git-root D:\\kltn\\rt1-history --out D:\\kltn\\rt1-history\\rm-output
        --rm-home D:\\tools\\RefactoringMiner-3.2.0\\RefactoringMiner-3.2.0
        --java-home "D:\\tools\\jdk21\\jdk-21.0.13+9" [--history-commits 50] [--limit N]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from vgar.graph.ast_diff import read_python_blobs  # noqa: E402
from vgar.graph.history import read_commit_history  # noqa: E402
from vgar.graph.refactorings import _jar_version  # noqa: E402


def run_commit(java: Path, rm_home: Path, clone: Path, commit: str, target: Path, timeout: int) -> str | None:
    """RM ``-c`` for one commit; the ``.json`` is written last so an interrupted run leaves none. None = ok."""
    partial = target.with_suffix(".partial")
    command = [str(java), "-classpath", str(rm_home / "lib" / "*"), "org.refactoringminer.RefactoringMiner",
               "-c", str(clone), commit, "-json", str(partial)]
    try:
        process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return "timeout"
    target.with_suffix(".stderr.txt").write_text(process.stderr or "", encoding="utf-8")
    if process.returncode != 0 or not partial.is_file():
        return f"rc={process.returncode}"
    data = json.loads(partial.read_text(encoding="utf-8"))
    if not any(item.get("sha1") == commit for item in data.get("commits", [])):
        partial.unlink()
        return "commit missing from RM output"
    partial.replace(target)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--git-root", type=Path, required=True, help="clones named <owner>__<name>")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rm-home", type=Path, required=True)
    parser.add_argument("--java-home", type=Path, required=True)
    parser.add_argument("--history-commits", type=int, default=50, help="must equal R1 --history-commits")
    parser.add_argument("--timeout", type=int, default=600, help="seconds per commit")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    rm_home = args.rm_home.resolve()
    java = args.java_home.resolve() / "bin" / "java.exe"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "metadata.json").write_text(json.dumps({"tool_version": _jar_version(rm_home)}), encoding="utf-8")
    totals = {"ran": 0, "cached": 0, "failed": 0, "no_python": 0}
    for task in json.loads(args.manifest.read_text(encoding="utf-8"))["tasks"][: args.limit]:
        clone = args.git_root / task["repo"].replace("/", "__")
        if not clone.is_dir():
            print(task["instance_id"], f"MISSING clone {clone.name}", flush=True)
            totals["failed"] += 1
            continue
        started, counts, errors = time.monotonic(), {"ran": 0, "cached": 0, "failed": 0, "no_python": 0}, []
        history = read_commit_history(clone, revision=task["base_commit"], max_commits=args.history_commits)
        for commit in history.commits:
            target = args.out / f"{commit.commit_id}.json"
            if target.is_file():
                counts["cached"] += 1
            elif not read_python_blobs(clone, commit):
                counts["no_python"] += 1
            elif (error := run_commit(java, rm_home, clone, commit.commit_id, target, args.timeout)) is None:
                counts["ran"] += 1
            else:
                counts["failed"] += 1
                errors.append(f"{commit.commit_id[:10]} {error}")
        for key, value in counts.items():
            totals[key] += value
        print(task["instance_id"], counts, f"{time.monotonic() - started:.0f}s", "; ".join(errors[:3]), flush=True)
    print("summary:", totals)
    return 1 if totals["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
