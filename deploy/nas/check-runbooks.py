#!/usr/bin/env python3
"""Checks the deployment runbooks against the repository.

A runbook that names a script, module or revision that no longer exists is worse than no runbook:
the operator follows it, hits an error, and stops trusting the rest of the procedure. This verifies
every concrete reference it can check cheaply, so drift is caught by CI rather than by an operator
at 2am.

Wired into Edge CI. Exit code 1 means at least one reference is stale.

Usage:
    python deploy/nas/check-runbooks.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    scripts = {p.name for p in (ROOT / "deploy" / "nas").glob("*.sh")}
    edge_modules = {p.stem for p in (ROOT / "backend" / "edge" / "aegis_edge").glob("*.py")}
    migrations = [p.stem for p in (ROOT / "backend" / "edge" / "migrations" / "versions").glob("*.py")]

    docs = sorted((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md"]
    problems: list[str] = []

    for doc in docs:
        if not doc.exists():
            continue
        text = doc.read_text(encoding="utf-8")
        name = doc.relative_to(ROOT)

        for referenced in re.findall(r"\./([A-Za-z0-9_.\-]+\.sh)", text):
            if referenced not in scripts:
                problems.append(f"{name}: references ./{referenced}, which does not exist")

        for module in re.findall(r"-m aegis_edge\.([a-z_]+)", text):
            if module not in edge_modules:
                problems.append(f"{name}: references aegis_edge.{module}, which does not exist")

        # A pinned migration head is wrong as soon as the chain moves; the runbook should tell the
        # operator to read alembic_version instead.
        for revision in re.findall(r"through revision `(\d{4}_[a-z_]+)`", text):
            if not any(revision in m for m in migrations):
                problems.append(f"{name}: pins migration {revision}, which is not in the chain")

        if "/opt/aegis/.venv/bin/python" in text:
            problems.append(
                f"{name}: assumes a host virtualenv, but the documented deployment runs Edge "
                "in a container"
            )

        if "./gradlew" in text and not (ROOT / "android" / "gradlew").exists():
            problems.append(f"{name}: uses ./gradlew, but no wrapper is committed")

    if problems:
        print("stale runbook references:")
        for problem in problems:
            print(f"  - {problem}")
        print(f"\n{len(problems)} problem(s)")
        return 1

    print(f"runbooks OK: checked {len(docs)} documents against the repository")
    return 0


if __name__ == "__main__":
    sys.exit(main())