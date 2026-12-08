"""The v0.2 wire contract kernel: schema loading, validation, semantics.

This module is the ONE implementation shared by the fixture gate
(``tools/schema/validate.py``) and the runtime wire layer
(:mod:`feishu_agent_mesh.wire`). It lives inside the package on purpose: a
``pip install``ed wheel carries its own ``schema/*.schema.json`` copies
declared in ``pyproject.toml``, so ``to_wire()`` / ``from_wire()`` work without
a source checkout (the old code located ``tools/schema/validate.py`` through
``Path(__file__).resolve().parents[3]``, which does not exist in a wheel).

`protocol/schema/*.schema.json` stays the single source of truth: ``build.py``
regenerates the bundled copies and ``build.py --check`` fails when they drift
byte-wise.

Supported JSON Schema keywords (deliberately a small, auditable subset):
    type, enum, const, required, properties, additionalProperties, items,
    minLength, maxLength, pattern, minimum, maximum, minItems, maxItems,
    uniqueItems, allOf, if/then/else, not, $ref (local or sibling file).

Semantic rules (things JSON Schema cannot express) live here too, so both wire
directions and the fixture gate apply exactly the same checks:

* ``peer_roster``: unique ``peers[].logical_id`` / ``peers[].local_open_id`` /
  ``chat_overrides[].chat_id``, and every
  ``chat_overrides[].default_peer_logical_id`` MUST resolve in ``peers``;
* ``relay_state``: ``local_turn_count`` (and ``last_peer_turn`` when present)
  MUST NOT exceed ``relay_max_turns``;
* ``outbound_plan.body``: MUST NOT contain an ``<at>`` tag or an ``@_user_N``
  placeholder in either delivery mode (the adapter renders the tag from
  ``at``).

No third-party packages.
"""

from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"

# ``feishu_agent_mesh/schema/`` is package data (see pyproject.toml). It is the
# wheel-local mirror of ``protocol/schema/`` kept byte-identical by build.py.
SCHEMA_PACKAGE = "feishu_agent_mesh"
SCHEMA_SUBPACKAGE = "schema"


class SchemaLoadError(RuntimeError):
    """Raised when the schema set itself cannot be loaded or resolved."""


def bundled_schema_dir() -> Path:
    """Return the directory of the schemas shipped inside this package.

    ``importlib.resources`` is the authoritative locator (it follows the
    installed package, not the repository layout). Normal wheels are unpacked
    on disk, so the traversable materializes as a real directory; the module
    directory fallback keeps direct ``sys.path`` checkouts working unchanged.
    """
    traversable = resources.files(SCHEMA_PACKAGE).joinpath(SCHEMA_SUBPACKAGE)
    path = Path(str(traversable))
    if path.is_dir():
        return path
    return Path(__file__).resolve().parent / SCHEMA_SUBPACKAGE


# --------------------------------------------------------------------------- #
# Loading and $ref resolution
# --------------------------------------------------------------------------- #


class SchemaRegistry:
    def __init__(self, schema_dir: Optional[Path] = None) -> None:
        self.schema_dir = Path(schema_dir) if schema_dir is not None else bundled_schema_dir()
        self.schemas: Dict[str, Mapping[str, Any]] = {}
        for path in sorted(self.schema_dir.glob("*.schema.json")):
            stem = path.name[: -len(".schema.json")]
            try:
                self.schemas[stem] = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SchemaLoadError(f"{path}: invalid JSON: {exc}") from exc
        if not self.schemas:
            raise SchemaLoadError(
                f"no *.schema.json files under {self.schema_dir}; "
                "the v0.2 wire contract needs its bundled schema package data "
                "(run: python tools/schema/build.py)"
            )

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


def _ecma_pattern_to_python(pattern: str) -> str:
    """Rewrite ECMA-262 ``$`` anchors to Python's absolute end-of-string ``\\Z``.

    JSON Schema validates ``pattern`` with ECMA-262 semantics, where ``$``
    matches only the very end of the string. Python's ``re`` also matches just
    before a trailing newline, so the old ``re.search("^ou_[A-Za-z0-9_-]+$",
    "ou_peer\\n")`` returned a match and let a newline ride into an outbound
    ``<at user_id="ou_peer\\n">`` tag. Only unescaped ``$`` outside a character
    class is rewritten; every other construct is left untouched, so unanchored
    schema patterns keep their JSON Schema substring semantics.
    """
    out: List[str] = []
    index = 0
    in_class = False
    class_first = False
    class_negated = False
    while index < len(pattern):
        char = pattern[index]
        if char == "\\" and index + 1 < len(pattern):
            out.append(pattern[index : index + 2])
            index += 2
            if in_class:
                class_first = False
            continue
        if in_class:
            out.append(char)
            if class_first:
                if char == "^" and not class_negated:
                    # `[^` negation marker; the first literal still follows.
                    class_negated = True
                else:
                    # A leading `]` is a literal, not the class terminator.
                    class_first = False
            elif char == "]":
                in_class = False
            index += 1
            continue
        if char == "[":
            in_class = True
            class_first = True
            class_negated = False
            out.append(char)
        elif char == "$":
            out.append("\\Z")
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _schema_pattern_matches(pattern: str, instance: str) -> bool:
    """Apply a JSON Schema ``pattern`` with ECMA-262 end-of-string semantics."""
    return re.compile(_ecma_pattern_to_python(pattern)).search(instance) is not None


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
            pattern = str(schema["pattern"])
            try:
                if not _schema_pattern_matches(pattern, instance):
                    errors.append(
                        f"{path}: string does not match pattern {pattern!r}"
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
# Semantic checks (rules JSON Schema cannot express)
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
    """Return roster errors that a JSON Schema cannot enforce.

    * `peers[].logical_id` is the cross-node logical key: unique per roster.
    * `peers[].local_open_id` is seen from one `self_app_id`, so it is unique
      per roster too (the same human/bot has different open_ids in other apps).
    * `chat_overrides[].chat_id` is the per-chat override key: at most one
      entry per chat.
    * `chat_overrides[].default_peer_logical_id` MUST resolve in `peers`; a
      dangling default would silently degrade relay routing.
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
        if isinstance(peers, list):
            known = {
                peer["logical_id"]
                for peer in peers
                if isinstance(peer, Mapping)
                and isinstance(peer.get("logical_id"), str)
            }
            for index, override in enumerate(overrides):
                if not isinstance(override, Mapping):
                    continue
                target = override.get("default_peer_logical_id")
                if isinstance(target, str) and target not in known:
                    errors.append(
                        f"$.chat_overrides[{index}].default_peer_logical_id: "
                        f"{target!r} does not resolve in `peers[].logical_id`"
                    )
    return errors


def check_relay_state_semantics(instance: Any) -> List[str]:
    """Circuit-breaker counters must stay within `relay_max_turns`.

    The schema bounds `relay_max_turns` to 1..12, but it cannot express the
    relation between two integers, so `local_turn_count` (and the observed
    `last_peer_turn` when present) is checked here. A receiver that trusts a
    count above the cap would keep re-arming a tripped breaker.
    """
    if not isinstance(instance, Mapping):
        return []
    max_turns = instance.get("relay_max_turns")
    if not isinstance(max_turns, int) or isinstance(max_turns, bool):
        return []  # schema error, not a semantic one
    errors: List[str] = []
    local_turn_count = instance.get("local_turn_count")
    if (
        isinstance(local_turn_count, int)
        and not isinstance(local_turn_count, bool)
        and local_turn_count > max_turns
    ):
        errors.append(
            f"$.local_turn_count: {local_turn_count} exceeds "
            f"relay_max_turns {max_turns}"
        )
    last_peer_turn = instance.get("last_peer_turn")
    if (
        isinstance(last_peer_turn, int)
        and not isinstance(last_peer_turn, bool)
        and last_peer_turn > max_turns
    ):
        errors.append(
            f"$.last_peer_turn: {last_peer_turn} exceeds "
            f"relay_max_turns {max_turns}"
        )
    return errors


# A real Feishu <at> tag starts with "<at" followed by an attribute/space/`>`;
# `\b` keeps literal text such as "<attachment>" from being rejected.
#
# These two pattern strings are the SINGLE source of truth for mention residue:
# `check_outbound_plan_semantics()` (below) rejects them and
# `protocol.clean_mention_text()` imports the very same strings to strip them.
# They used to be duplicated with different flags/shapes, so the cleaner left
# `@_USER_1` / bare `@_user_` / an unclosed `<at>` in a guard plan body while
# the checker rejected it and `.to_wire()` raised WireError on a legal plan.
AT_TAG_PATTERN = r"<at\b"
# Mention placeholders are `@_user_<digits>` (or a bare `@_user_`). The
# lookahead is the word boundary that keeps `@_user_name` prose intact; the
# checker and cleaner both apply re.IGNORECASE, so `@_USER_1` is residue too.
USER_PLACEHOLDER_PATTERN = r"@_user_\d*(?![A-Za-z0-9_])"

_AT_TAG_RE = re.compile(AT_TAG_PATTERN, re.IGNORECASE)
_USER_PLACEHOLDER_RE = re.compile(USER_PLACEHOLDER_PATTERN, re.IGNORECASE)


def check_outbound_plan_semantics(instance: Any) -> List[str]:
    """`OutboundPlan.body` is tag-free in BOTH delivery modes.

    The adapter renders the single real `<at user_id=...>` from `at`; a plan
    that already carries a tag (or a raw `@_user_N` placeholder) would either
    duplicate or bypass that rendering. This rule applies to `to_wire()` and
    `from_wire()` alike because both call :func:`validate_with_semantics`.
    """
    if not isinstance(instance, Mapping):
        return []
    body = instance.get("body")
    if not isinstance(body, str):
        return []  # schema error, not a semantic one
    errors: List[str] = []
    if _AT_TAG_RE.search(body):
        errors.append(
            "$.body: must not contain an <at> tag; carry the target in `at` "
            "and let the adapter render it (body is tag-free)"
        )
    if _USER_PLACEHOLDER_RE.search(body):
        errors.append(
            "$.body: must not contain an @_user_N mention placeholder; "
            "strip mention residue before building the plan"
        )
    return errors


_SEMANTIC_CHECKS = {
    "peer_roster": check_peer_roster_semantics,
    "relay_state": check_relay_state_semantics,
    "outbound_plan": check_outbound_plan_semantics,
}


def semantic_errors(schema_stem: str, instance: Any) -> List[str]:
    """Dispatch the semantic checks declared for ``schema_stem``."""
    check = _SEMANTIC_CHECKS.get(schema_stem)
    if check is None:
        return []
    return check(instance)


# --------------------------------------------------------------------------- #
# Reusable entry points (fixtures AND the runtime wire layer use these)
# --------------------------------------------------------------------------- #

_REGISTRIES: Dict[Path, SchemaRegistry] = {}


def get_registry(schema_dir: Optional[Path] = None) -> SchemaRegistry:
    """Load (once) and return the schema registry for ``schema_dir``.

    ``schema_dir`` defaults to the schemas bundled inside this package, so an
    installed wheel never needs the repository checkout.
    """
    key = (
        Path(schema_dir).resolve()
        if schema_dir is not None
        else bundled_schema_dir().resolve()
    )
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
    # Semantic checks only apply to the payload ROOT; nested `$ref` validation
    # of PeerIdentity/AtTarget must not run the root rules again.
    semantic: List[str] = []
    if path == "$":
        semantic = semantic_errors(stem, instance)
    return schema_errors, semantic


def validate_with_semantics(
    instance: Any,
    schema: Any,
    registry: SchemaRegistry,
    stem: str,
    path: str = "$",
) -> List[str]:
    """Validate against the JSON Schema subset AND the semantic rules.

    This is the function fixtures and the runtime wire layer must share:
    calling plain :func:`validate` alone silently misses roster uniqueness and
    the counter/body rules (JSON Schema cannot express them).
    """
    schema_errors, semantic = _error_parts(instance, schema, registry, stem, path)
    return schema_errors + semantic


def validate_payload(
    schema_name: str,
    payload: Any,
    definition: Optional[str] = None,
    *,
    schema_dir: Optional[Path] = None,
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
