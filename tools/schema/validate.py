#!/usr/bin/env python3
"""Fixture / hygiene gate for the v0.2 mesh contract (thin CLI over the package).

The validator kernel itself lives in
``packages/core-py/feishu_agent_mesh/contract.py`` so that an installed wheel
validates against the schemas bundled inside it. This script is only the
repository-side driver:

* it points the kernel at ``protocol/schema/`` (the single source of truth) and
  ``protocol/fixtures/``,
* ``<stem>.valid.json`` fixtures MUST pass, ``*.invalid.json`` MUST fail
  (schema or semantic rule),
* it additionally checks schema hygiene (draft, closed root, declared required).

Fixture naming: ``<schema_stem>[.<label>].<valid|invalid>.json``; the label is
optional so several counter-examples can target the same schema.

The imported names (``validate``, ``validate_payload``,
``validate_with_semantics``, ``check_peer_roster_semantics``, ...) are
re-exported unchanged for tests and tooling.

Usage:
    python tools/schema/validate.py
    python tools/schema/validate.py --fixtures protocol/fixtures
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = REPO_ROOT / "packages" / "core-py"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from feishu_agent_mesh.contract import (  # noqa: E402
    DRAFT_2020_12,
    SchemaLoadError,
    SchemaRegistry,
    check_outbound_plan_semantics,
    check_peer_roster_semantics,
    check_relay_state_semantics,
    get_registry,
    is_valid,
    semantic_errors,
    validate,
    validate_payload,
    validate_with_semantics,
)

SCHEMA_DIR = REPO_ROOT / "protocol" / "schema"
FIXTURE_DIR = REPO_ROOT / "protocol" / "fixtures"

__all__ = [
    "DRAFT_2020_12",
    "FIXTURE_DIR",
    "SCHEMA_DIR",
    "SchemaLoadError",
    "SchemaRegistry",
    "check_outbound_plan_semantics",
    "check_peer_roster_semantics",
    "check_relay_state_semantics",
    "check_schema_hygiene",
    "discover_fixtures",
    "get_registry",
    "is_valid",
    "main",
    "run",
    "semantic_errors",
    "validate",
    "validate_payload",
    "validate_with_semantics",
]


# --------------------------------------------------------------------------- #
# Fixtures / schema hygiene
# --------------------------------------------------------------------------- #


def check_schema_hygiene(registry: SchemaRegistry) -> List[str]:
    problems: List[str] = []
    for stem, schema in registry.schemas.items():
        label = f"{stem}.schema.json"
        if schema.get("$schema") != DRAFT_2020_12:
            problems.append(f"{label}: $schema must be {DRAFT_2020_12}")
        if schema.get("type") != "object":
            problems.append(f"{label}: root type must be 'object'")
        if schema.get("additionalProperties") is not False:
            problems.append(f"{label}: root additionalProperties must be false")
        properties = schema.get("properties") or {}
        for required in schema.get("required") or []:
            if required not in properties:
                problems.append(
                    f"{label}: required property {required!r} is not declared"
                )
    return problems


def discover_fixtures(fixture_dir: Path) -> List[Tuple[Path, str, str]]:
    """Return (path, schema_stem, expectation) triples."""
    fixtures: List[Tuple[Path, str, str]] = []
    for path in sorted(fixture_dir.glob("*.json")):
        parts = path.name.split(".")
        if (
            len(parts) < 3
            or parts[-1] != "json"
            or parts[-2] not in ("valid", "invalid")
        ):
            raise SchemaLoadError(
                f"{path.name}: fixture names must be "
                f"<schema_stem>[.<label>].<valid|invalid>.json"
            )
        fixtures.append((path, parts[0], parts[-2]))
    if not fixtures:
        raise SchemaLoadError(f"no fixtures found under {fixture_dir}")
    return fixtures


def run(
    schema_dir: Path = SCHEMA_DIR, fixture_dir: Path = FIXTURE_DIR
) -> int:
    try:
        registry = SchemaRegistry(schema_dir)
        fixtures = discover_fixtures(fixture_dir)
    except SchemaLoadError as exc:
        print(f"schema validation setup failed: {exc}", file=sys.stderr)
        return 2

    failures = 0
    for problem in check_schema_hygiene(registry):
        print(f"FAIL hygiene: {problem}", file=sys.stderr)
        failures += 1

    counts = {"valid": 0, "invalid": 0}
    for path, stem, expectation in fixtures:
        if stem not in registry.schemas:
            print(
                f"FAIL {path.name}: no protocol/schema/{stem}.schema.json",
                file=sys.stderr,
            )
            failures += 1
            continue
        try:
            instance = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"FAIL {path.name}: invalid JSON fixture: {exc}", file=sys.stderr)
            failures += 1
            continue
        errors = validate_with_semantics(
            instance, registry.schemas[stem], registry, stem, path="$"
        )
        counts[expectation] += 1
        if expectation == "valid":
            if errors:
                failures += 1
                print(f"FAIL {path.name} -> {stem}.schema.json", file=sys.stderr)
                for error in errors:
                    print(f"  - {error}", file=sys.stderr)
            else:
                print(f"PASS {path.name} -> {stem}.schema.json")
        else:
            if errors:
                semantic = semantic_errors(stem, instance)
                schema_error_count = len(errors) - len(semantic)
                reasons: List[str] = []
                if schema_error_count:
                    reasons.append(f"{schema_error_count} schema error(s)")
                if semantic:
                    reasons.append(f"{len(semantic)} {stem} semantic error(s)")
                print(
                    f"PASS {path.name} rejected by {stem} contract "
                    f"({', '.join(reasons)})"
                )
                for error in semantic:
                    print(f"  - {error}")
            else:
                failures += 1
                print(
                    f"FAIL {path.name}: expected rejection by {stem} contract "
                    f"but it validated",
                    file=sys.stderr,
                )

    if failures:
        print(f"{failures} fixture/hygiene failure(s).", file=sys.stderr)
        return 1
    print(
        f"OK: {len(fixtures)} fixtures validated "
        f"({counts['valid']} valid, {counts['invalid']} invalid) "
        f"against {len(registry.schemas)} schema(s)."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema-dir", default=str(SCHEMA_DIR))
    parser.add_argument("--fixtures", default=str(FIXTURE_DIR))
    args = parser.parse_args(argv)
    return run(Path(args.schema_dir), Path(args.fixtures))


if __name__ == "__main__":
    raise SystemExit(main())
