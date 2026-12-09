"""Run every local check for this repository with one command.

    python3 scripts/check.py

Needs only Python 3.9+ and Git. The baseline check from the engineering
standards runs in CI on every pull request; this script runs the checks that
work offline, plus the project's own commands listed in PROJECT once their
inputs exist. A step whose inputs are missing prints SKIPPED and the reason,
so a skipped step is never reported as passing.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]

# (name, command, file that must exist first, or None). Filled in per repository.
PROJECT = [
    ("Proposal files present (as CI)", ["sh", "-c", 'test -s README.md && test -s docs/architecture/solution-overview.md && test -s contracts/openapi.yaml && test -s contracts/cloudevent.schema.json && test -s docs/roadmap/milestones.md'], None),
    ("Python lint", ["uv", "run", "ruff", "check", "."], "pyproject.toml"),
    ("Python types", ["uv", "run", "mypy", "src"], "pyproject.toml"),
    ("Python tests", ["uv", "run", "pytest"], "pyproject.toml"),
]

MD_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|//)", re.IGNORECASE)
FENCE = re.compile(r"^(```|~~~)")


def tracked_markdown():
    out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", "*.md"])
    return [ROOT / p.decode("utf-8") for p in out.split(b"\0") if p]


def broken_links():
    problems = []
    for md in tracked_markdown():
        if not md.is_file():
            continue
        in_fence = False
        for number, line in enumerate(md.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if FENCE.match(line.strip()):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            line = re.sub(r"`[^`]*`", "", line)
            for target in MD_LINK.findall(line):
                if EXTERNAL.match(target):
                    continue
                path = unquote(target.split("#", 1)[0].split("?", 1)[0])
                if not path:
                    continue
                resolved = (ROOT / path.lstrip("/")) if path.startswith("/") else (md.parent / path)
                if not resolved.exists():
                    problems.append(f"{md.relative_to(ROOT)}:{number}: missing {target}")
    return problems


def main():
    failed, skipped, ran = [], [], 0
    print("== Local Markdown links", flush=True)
    ran += 1
    problems = broken_links()
    for problem in problems:
        print(problem)
    if problems:
        failed.append("Local Markdown links")
    for name, command, needs in PROJECT:
        print(f"== {name}: {' '.join(command)}", flush=True)
        if needs and not (ROOT / needs).exists():
            print(f"SKIPPED: {needs} does not exist yet")
            skipped.append(name)
            continue
        if shutil.which(command[0]) is None and command[0] != sys.executable:
            print(f"SKIPPED: {command[0]} is not installed")
            skipped.append(name)
            continue
        ran += 1
        if subprocess.run(command, cwd=ROOT).returncode != 0:
            failed.append(name)
    print()
    if skipped:
        print(f"Skipped: {', '.join(skipped)}")
    if failed:
        print(f"FAILED: {', '.join(failed)}")
        return 1
    print(f"All {ran} checks that ran passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
