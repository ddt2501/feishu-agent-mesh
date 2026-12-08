#!/usr/bin/env python3
"""Zero-dependency JSON Schema (draft 2020-12 subset) validator for the mesh.

Validates every `protocol/fixtures/<schema_stem>.<valid|invalid>.json` fixture
against `protocol/schema/<schema_stem>.schema.json`. `*.invalid.json` fixtures
MUST fail validation; `*.valid.json` fixtures MUST pass. This is the counter-
example guard for the single-source schema contract.

JSON Schema cannot express "unique by property" over an array of objects, so
`peer_roster` fixtures additionally go through roster-specific semantic checks:
`chat_overrides[].chat_id`, `peers[].logical_id`, and `peers[].local_open_id`
MUST be unique. A fixture is rejected if either the schema or these checks fail.

Supported keywords (deliberately a small, auditable subset):
    type, enum, const, required, properties, additionalProperties, items,
    minLength, maxLength, pattern, minimum, maximum, minItems, maxItems,
    uniqueItems, allOf, if/then/else, not, $ref (local or sibling file).

No third-party packages. Usage:
    python tools/schema/validate.py
    python tools/schema/validate.py --fixtures protocol/fixtures
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = REPO_ROOT / "protocol" / "schema"
FIXTURE_DIR = REPO_ROOT / "protocol" / "fixtures"

DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"


class SchemaLoadError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Loading and $ref resolution
# --------------------------------------------------------------------------- #


class SchemaRegistry:
    def __init__(self, schema_dir: Path) -> None:
        self.schemas: Dict[str, Mapping[str, Any]] = {}
        for path in sorted(schema_dir.glob("*.schema.json")):
            stem = path.name[: -len(".schema.json")]
            try:
                self.schemas[stem] = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SchemaLoadError(f"{path}: invalid JSON: {exc}") from exc
        if not self.schemas:
            raise SchemaLoadError(f"no *.schema.json files under {schema_dir}")

    def resolve_ref(self, ref: str, current_stem: str) -> Tuple[str, Any]:
        if not isinstance(ref, str) or not ref:
            raise SchemaLoadError(f"invalid $ref: {ref!r}")
        if "#" in ref:
            file_part, pointer = ref.split("#", 1)
        else:
            file_part, pointer = ref, ""
        if file_part:
            filename = Path(file_part).name
            if filename.endswith(".schema.json"):
                stem = filename[: -len(".schema.json")]
            elif filename.endswith(".json"):
                stem = filename[:-5]
            else:
                stem = filename
        else:
            stem = current_stem
        if stem not in self.schemas:
            raise SchemaLoadError(
                f"$ref {ref!r} points to unknown schema {stem!r} (from {current_stem})"
            )
        target: Any = self.schemas[stem]
        if pointer not in ("", "/"):
            for raw in pointer.lstrip("/").split("/"):
                token = raw.replace("~1", "/").replace("~0", "~")
                if isinstance(target, list):
                    target = target[int(token)]
                elif isinstance(target, Mapping) and token in target:
                    target = target[token]
                else:
                    raise SchemaLoadError(
                        f"unresolvable JSON pointer {pointer!r} in {ref!r}"
                    )
        return stem, target


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #


def _type_matches(instance: Any, type_name: str) -> bool:
    if type_name == "object":
        return isinstance(instance, dict)
    if type_name == "array":
        return isinstance(instance, list)
    if type_name == "string":
        return isinstance(instance, str)
    if type_name == "boolean":
        return isinstance(instance, bool)
    if type_name == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if type_name == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if type_name == "null":
        return instance is None
    return True


def _type_label(instance: Any) -> str:
    if instance is None:
        return "null"
    if isinstance(instance, bool):
        return "boolean"
    if isinstance(instance, int):
        return "integer"
    if isinstance(instance, float):
        return "number"
    if isinstance(instance, str):
        return "string"
    if isinstance(instance, list):
        return "array"
    if isinstance(instance, dict):
        return "object"
    return type(instance).__name__


def _path_child(path: str) -> str:
    return path + "."


def _path_index(path: str, index: int) -> str:
    return f"{path}[{index}]"


def is_valid(
    instance: Any,
    schema: Any,
    registry: SchemaRegistry,
    stem: str,
) -> bool:
    return not validate(instance, schema, registry, stem)


def validate(
    instance: Any,
    schema: Any,
    registry: SchemaRegistry,
    stem: str,
    path: str = "$",
) -> List[str]:
    """Return a list of human-readable validation errors (empty == valid)."""
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: value is not allowed here"]
    if not isinstance(schema, Mapping):
        return [f"{path}: malformed schema (expected object)"]

    errors: List[str] = []

    if "$ref" in schema:
        ref_stem, target = registry.resolve_ref(str(schema["$ref"]), stem)
        errors.extend(validate(instance, target, registry, ref_stem, path))

    if isinstance(schema.get("allOf"), list):
        for index, subschema in enumerate(schema["allOf"]):
            errors.extend(validate(instance, subschema, registry, stem, path))

    if "if" in schema:
        branch = "then" if is_valid(instance, schema["if"], registry, stem) else "else"
        if branch in schema:
            errors.extend(validate(instance, schema[branch], registry, stem, path))

    if "not" in schema:
        if is_valid(instance, schema["not"], registry, stem):
            errors.append(f"{path}: value matches a forbidden schema")

    if "type" in schema:
        declared = schema["type"]
        declared_types = declared if isinstance(declared, list) else [declared]
        if not any(_type_matches(instance, str(t)) for t in declared_types):
            expected = " or ".join(str(t) for t in declared_types)
            errors.append(
                f"{path}: expected {expected}, got {_type_label(instance)}"
            )

    if "enum" in schema:
        if instance not in schema["enum"]:
            errors.append(
                f"{path}: value {instance!r} is not one of {schema['enum']!r}"
            )

    if "const" in schema:
        if instance != schema["const"] or (
            isinstance(instance, bool) != isinstance(schema["const"], bool)
        ):
            errors.append(
                f"{path}: value {instance!r} does not equal const {schema['const']!r}"
            )

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < int(schema["minLength"]):
            errors.append(
                f"{path}: string shorter than minLength {schema['minLength']}"
            )
        if "maxLength" in schema and len(instance) > int(schema["maxLength"]):
            errors.append(
                f"{path}: string longer than maxLength {schema['maxLength']}"
            )
        if "pattern" in schema:
            try:
                if re.search(str(schema["pattern"]), instance) is None:
                    errors.append(
                        f"{path}: string does not match pattern {schema['pattern']!r}"
                    )
            except re.error as exc:
                errors.append(f"{path}: invalid schema pattern: {exc}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: value {instance} is below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: value {instance} is above maximum {schema['maximum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < int(schema["minItems"]):
            errors.append(f"{path}: fewer than minItems {schema['minItems']} item(s)")
        if "maxItems" in schema and len(instance) > int(schema["maxItems"]):
            errors.append(f"{path}: more than maxItems {schema['maxItems']} item(s)")
        if schema.get("uniqueItems") is True:
            seen: List[Any] = []
            for index, item in enumerate(instance):
                if item in seen:
                    errors.append(f"{path}[{index}]: duplicate item (uniqueItems)")
                else:
                    seen.append(item)
        items = schema.get("items")
        if isinstance(items, list):
            for index, (item, subschema) in enumerate(zip(instance, items)):
                errors.extend(
                    validate(item, subschema, registry, stem, _path_index(path, index))
                )
        elif isinstance(items, Mapping) or isinstance(items, bool):
            for index, item in enumerate(instance):
                errors.extend(
                    validate(item, items, registry, stem, _path_index(path, index))
                )

    if isinstance(instance, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in instance:
                errors.append(f"{path}: missing required property {key!r}")
        properties = schema.get("properties") or {}
        for key, value in instance.items():
            if key in properties:
                errors.extend(
                    validate(
                        value,
                        properties[key],
                        registry,
                        stem,
                        _path_child(path) + key,
                    )
                )
                continue
            additional = schema.get("additionalProperties", True)
            if additional is False:
                errors.append(f"{path}: unknown property {key!r}")
            elif isinstance(additional, Mapping) or isinstance(additional, bool):
                errors.extend(
                    validate(
                        value,
                        additional,
                        registry,
                        stem,
                        _path_child(path) + key,
                    )
                )

    return errors


# --------------------------------------------------------------------------- #
# Roster semantic checks (uniqueness that JSON Schema cannot express)
# --------------------------------------------------------------------------- #


def _duplicate_property_errors(
    items: Sequence[Any], property_name: str, array_name: str
) -> List[str]:
    """Report duplicate values of one string property within an array."""
    errors: List[str] = []
    seen: Dict[str, int] = {}
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            continue  # type errors are reported by the schema itself
        value = item.get(property_name)
        if not isinstance(value, str):
            continue  # non-string values are schema errors, not uniqueness ones
        if value in seen:
            errors.append(
                f"$.{array_name}[{index}].{property_name}: duplicate {value!r} "
                f"(must be unique; first seen at {array_name}[{seen[value]}])"
            )
        else:
            seen[value] = index
    return errors


def check_peer_roster_semantics(instance: Any) -> List[str]:
    """Return roster uniqueness errors that a JSON Schema cannot enforce.

    * `peers[].logical_id` is the cross-node logical key: unique per roster.
    * `peers[].local_open_id` is seen from one `self_app_id`, so it is unique
      per roster too (the same human/bot has different open_ids in other apps).
    * `chat_overrides[].chat_id` is the per-chat override key: at most one
      entry per chat.
    """
    if not isinstance(instance, Mapping):
        return []  # root type errors are reported by the schema itself
    errors: List[str] = []
    peers = instance.get("peers")
    if isinstance(peers, list):
        errors.extend(_duplicate_property_errors(peers, "logical_id", "peers"))
        errors.extend(_duplicate_property_errors(peers, "local_open_id", "peers"))
    overrides = instance.get("chat_overrides")
    if isinstance(overrides, list):
        errors.extend(
            _duplicate_property_errors(overrides, "chat_id", "chat_overrides")
        )
    return errors


# --------------------------------------------------------------------------- #
# Reusable entry points (fixtures AND the runtime wire layer use these)
# --------------------------------------------------------------------------- #

_REGISTRIES: Dict[Path, SchemaRegistry] = {}


def get_registry(schema_dir: Path = SCHEMA_DIR) -> SchemaRegistry:
    """Load (once) and return the schema registry for ``schema_dir``."""
    key = Path(schema_dir).resolve()
    registry = _REGISTRIES.get(key)
    if registry is None:
        registry = SchemaRegistry(key)
        _REGISTRIES[key] = registry
    return registry


def _error_parts(
    instance: Any,
    schema: Any,
    registry: SchemaRegistry,
    stem: str,
    path: str = "$",
) -> Tuple[List[str], List[str]]:
    """Return ``(schema_errors, semantic_errors)`` for one payload."""
    schema_errors = validate(instance, schema, registry, stem, path)
    semantic_errors: List[str] = []
    # Semantic checks only apply to the roster ROOT; nested `$ref` validation of
    # PeerIdentity/ChatOverride must not run them again.
    if stem == "peer_roster" and path == "$":
        semantic_errors = check_peer_roster_semantics(instance)
    return schema_errors, semantic_errors


def validate_with_semantics(
    instance: Any,
    schema: Any,
    registry: SchemaRegistry,
    stem: str,
    path: str = "$",
) -> List[str]:
    """Validate against the JSON Schema subset AND the semantic rules.

    This is the function fixtures and the runtime wire layer must share:
    calling plain :func:`validate` alone silently misses roster uniqueness
    (JSON Schema cannot express "unique by property").
    """
    schema_errors, semantic_errors = _error_parts(
        instance, schema, registry, stem, path
    )
    return schema_errors + semantic_errors


def validate_payload(
    schema_name: str,
    payload: Any,
    *,
    definition: Optional[str] = None,
    schema_dir: Path = SCHEMA_DIR,
) -> List[str]:
    """Validate one wire payload against ``<schema_name>.schema.json``.

    ``definition`` may name a ``$defs`` entry (e.g. ``"$defs/AtTarget"`` or
    ``"/$defs/AtTarget"``) when validating a standalone sub-object.

    Returns human-readable errors (empty list == valid); raises
    :class:`SchemaLoadError` when the schema itself cannot be loaded.
    """
    registry = get_registry(schema_dir)
    schema = registry.schemas.get(schema_name)
    if schema is None:
        raise SchemaLoadError(
            f"unknown schema {schema_name!r}; known: {sorted(registry.schemas)}"
        )
    if definition:
        pointer = definition if definition.startswith("/") else "/" + definition
        _, schema = registry.resolve_ref(
            f"{schema_name}.schema.json#{pointer}", schema_name
        )
        return validate(payload, schema, registry, schema_name)
    return validate_with_semantics(payload, schema, registry, schema_name)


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
        if len(parts) < 3 or parts[1] not in ("valid", "invalid"):
            raise SchemaLoadError(
                f"{path.name}: fixture names must be "
                f"<schema_stem>.<valid|invalid>.json"
            )
        fixtures.append((path, parts[0], parts[1]))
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
                semantic_errors = (
                    check_peer_roster_semantics(instance)
                    if stem == "peer_roster"
                    else []
                )
                schema_error_count = len(errors) - len(semantic_errors)
                reasons: List[str] = []
                if schema_error_count:
                    reasons.append(f"{schema_error_count} schema error(s)")
                if semantic_errors:
                    reasons.append(
                        f"{len(semantic_errors)} roster semantic error(s)"
                    )
                print(
                    f"PASS {path.name} rejected by {stem} contract "
                    f"({', '.join(reasons)})"
                )
                for error in semantic_errors:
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema-dir", default=str(SCHEMA_DIR))
    parser.add_argument("--fixtures", default=str(FIXTURE_DIR))
    args = parser.parse_args(argv)
    return run(Path(args.schema_dir), Path(args.fixtures))


if __name__ == "__main__":
    raise SystemExit(main())
