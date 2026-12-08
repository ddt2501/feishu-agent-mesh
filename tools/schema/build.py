#!/usr/bin/env python3
"""Single-source code generator for the Feishu Agent Mesh protocol.

`protocol/schema/*.schema.json` is the ONLY source of truth. This script renders
its object/enum subset into:

  * packages/dsh-adapter-spec/types.generated.ts       (TypeScript, camelCase)
  * packages/core-py/feishu_agent_mesh/models_generated.py (Python, snake_case)

The handwritten `types.ts` / `models.py` files import from the generated files;
they are never overwritten by this tool.

Usage:
    python tools/schema/build.py            # (re)generate both artifacts
    python tools/schema/build.py --check    # fail (exit 1) if artifacts drifted
    python tools/schema/build.py --out DIR  # write both files into DIR
    python tools/schema/build.py --out FILE.ts | FILE.py   # write one artifact

Zero third-party dependencies (Python 3.10+ standard library only).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = REPO_ROOT / "protocol" / "schema"
DEFAULT_TS_OUT = REPO_ROOT / "packages" / "dsh-adapter-spec" / "types.generated.ts"
DEFAULT_PY_OUT = (
    REPO_ROOT / "packages" / "core-py" / "feishu_agent_mesh" / "models_generated.py"
)
# The wheel needs the schemas at runtime (`feishu_agent_mesh.contract` resolves
# them with importlib.resources), so the repo source of truth is mirrored
# byte-for-byte into package data. `--check` compares both copies.
PACKAGE_SCHEMA_DIR = (
    REPO_ROOT / "packages" / "core-py" / "feishu_agent_mesh" / "schema"
)

# Stable emission order; any additional schema file is appended alphabetically.
SCHEMA_ORDER: Tuple[str, ...] = (
    "peer_roster",
    "relay_state",
    "inbound_group_message",
    "outbound_plan",
)

HEADER = "AUTO-GENERATED FILE - DO NOT EDIT BY HAND."


class SchemaGenError(RuntimeError):
    """Raised when a schema uses a construct this generator cannot represent."""


# --------------------------------------------------------------------------- #
# Naming helpers
# --------------------------------------------------------------------------- #


def pascal_case(value: str) -> str:
    parts = [p for p in re.split(r"[^0-9A-Za-z]+", value) if p]
    if not parts:
        raise SchemaGenError(f"Cannot derive a class name from {value!r}")
    return "".join(part[:1].upper() + part[1:] for part in parts)


def camel_case(value: str) -> str:
    head, *rest = value.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest if part)


def enum_member_name(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return f"VALUE_{value}"
    token = re.sub(r"[^0-9A-Za-z]+", "_", str(value)).strip("_").upper() or "VALUE"
    if token[0].isdigit():
        token = f"VALUE_{token}"
    return token


def unique_member_names(values: Sequence[Any]) -> List[str]:
    used: Dict[str, int] = {}
    names: List[str] = []
    for value in values:
        base = enum_member_name(value)
        count = used.get(base, 0)
        used[base] = count + 1
        names.append(base if count == 0 else f"{base}_{count + 1}")
    return names


def render_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _doc_lines(text: str, indent: str) -> List[str]:
    lines = text.splitlines() or [""]
    safe = [line.replace("*/", "* /") for line in lines]
    return [f"{indent}/**"] + [f"{indent} * {line}".rstrip() for line in safe] + [
        f"{indent} */"
    ]


def _py_docstring(text: str, indent: str) -> List[str]:
    """Render a schema description as an exact Python docstring literal.

    A raw triple-quoted string keeps a backslash sequence such as ``\\n`` or
    ``\\+`` in the description as the two characters the schema wrote, instead
    of letting Python turn ``\\n`` into a real newline (or warn about an
    unknown escape). The ``repr`` fallback covers the only two shapes a raw
    literal cannot represent exactly: an embedded triple quote and a trailing
    backslash.
    """
    lines = text.splitlines() or [""]
    # Only descriptions that actually contain a backslash need the raw prefix;
    # keeping plain descriptions as plain literals avoids noise in regenerated
    # files that have no escape sequence at all.
    raw = "\\" in text
    if '"""' in text or (raw and text.endswith("\\")):
        return [f"{indent}{text!r}"]
    prefix = "r" if raw else ""
    if len(lines) == 1:
        return [f'{indent}{prefix}"""{lines[0]}"""']
    return [f'{indent}{prefix}"""'] + [f"{indent}{line}" for line in lines] + [
        f'{indent}"""'
    ]


# --------------------------------------------------------------------------- #
# Schema loading / reference resolution
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class NamedEnum:
    name: str
    values: Tuple[Any, ...]
    description: str


class SchemaSet:
    def __init__(self, schemas: Mapping[str, Mapping[str, Any]]) -> None:
        self.schemas: Dict[str, Mapping[str, Any]] = dict(schemas)
        self.roots: Dict[str, str] = {
            stem: pascal_case(stem) for stem in self.schemas
        }
        self.defs: Dict[Tuple[str, str], str] = {}
        seen: Dict[str, str] = {}
        for stem, schema in self.schemas.items():
            for key, definition in (schema.get("$defs") or {}).items():
                name = definition.get("title") or pascal_case(key)
                previous = seen.get(name)
                if previous is not None and previous != f"{stem}#{key}":
                    raise SchemaGenError(
                        f"Duplicate generated type name {name!r} "
                        f"({previous} vs {stem}#{key})"
                    )
                seen[name] = f"{stem}#{key}"
                self.defs[(stem, key)] = name

    def ordered_stems(self) -> List[str]:
        known = [stem for stem in SCHEMA_ORDER if stem in self.schemas]
        extra = sorted(stem for stem in self.schemas if stem not in SCHEMA_ORDER)
        return known + extra

    def pointer_get(self, document: Any, pointer: str) -> Any:
        if pointer in ("", "/"):
            return document
        current = document
        for raw in pointer.lstrip("/").split("/"):
            token = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(current, list):
                current = current[int(token)]
            else:
                if not isinstance(current, Mapping) or token not in current:
                    raise SchemaGenError(f"Unresolvable JSON pointer {pointer!r}")
                current = current[token]
        return current

    def resolve_ref(self, ref: str, current_stem: str) -> Tuple[str, str, Any]:
        if not isinstance(ref, str) or not ref:
            raise SchemaGenError(f"Invalid $ref: {ref!r}")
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
            raise SchemaGenError(
                f"$ref {ref!r} points to unknown schema {stem!r} (from {current_stem})"
            )
        target = self.pointer_get(self.schemas[stem], pointer)
        return stem, pointer, target

    def ref_name(self, ref: str, current_stem: str) -> str:
        stem, pointer, _target = self.resolve_ref(ref, current_stem)
        if pointer in ("", "/"):
            return self.roots[stem]
        key = pointer.rstrip("/").split("/")[-1].replace("~1", "/").replace("~0", "~")
        name = self.defs.get((stem, key))
        if name is None:
            raise SchemaGenError(
                f"$ref {ref!r} does not point at a named $defs entry "
                f"(add a title to the definition)"
            )
        return name


def collect_enums(schema_set: SchemaSet) -> List[NamedEnum]:
    found: Dict[str, NamedEnum] = {}
    order: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("enum"), list) and node["enum"]:
                title = node.get("title")
                if not title:
                    raise SchemaGenError(
                        "Every enum subschema MUST declare a `title` so the "
                        "generator can emit a named TS union / Python Enum: "
                        + json.dumps(node, ensure_ascii=False)[:200]
                    )
                named = NamedEnum(
                    name=title,
                    values=tuple(node["enum"]),
                    description=str(node.get("description") or ""),
                )
                previous = found.get(title)
                if previous is None:
                    found[title] = named
                    order.append(title)
                elif previous.values != named.values:
                    raise SchemaGenError(
                        f"Enum {title!r} reuses its title with different values"
                    )
                return
            for key, value in node.items():
                if key in ("enum", "const", "default"):
                    continue
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for stem in schema_set.ordered_stems():
        walk(schema_set.schemas[stem])
    return [found[name] for name in order]


# --------------------------------------------------------------------------- #
# Type rendering
# --------------------------------------------------------------------------- #


def _enum_name(prop: Mapping[str, Any]) -> str:
    title = prop.get("title")
    if not title:
        raise SchemaGenError(
            "Enum property is missing `title`: "
            + json.dumps(prop, ensure_ascii=False)[:200]
        )
    return str(title)


def _without_type(prop: Mapping[str, Any], type_name: str) -> Dict[str, Any]:
    clone = dict(prop)
    clone["type"] = type_name
    return clone


def ts_type(prop: Mapping[str, Any], schema_set: SchemaSet, stem: str) -> str:
    if "$ref" in prop:
        return schema_set.ref_name(str(prop["$ref"]), stem)
    if isinstance(prop.get("enum"), list) and prop.get("title"):
        return str(prop["title"])
    if "const" in prop:
        return json.dumps(prop["const"], ensure_ascii=False)
    type_name = prop.get("type")
    if isinstance(type_name, list):
        rendered: List[str] = []
        for item in type_name:
            text = ts_type(_without_type(prop, str(item)), schema_set, stem)
            if text not in rendered:
                rendered.append(text)
        return " | ".join(rendered)
    if type_name == "array":
        items = prop.get("items") or {}
        inner = ts_type(items, schema_set, stem)
        if " | " in inner:
            inner = f"({inner})"
        return f"{inner}[]"
    if type_name == "object":
        if isinstance(prop.get("properties"), Mapping):
            raise SchemaGenError(
                "Inline object properties are not supported by the generator; "
                "move the object into `$defs` and use `$ref`."
            )
        return "Record<string, unknown>"
    if type_name == "string":
        if isinstance(prop.get("enum"), list):
            return " | ".join(render_string(v) for v in prop["enum"])
        return "string"
    if type_name in ("integer", "number"):
        return "number"
    if type_name == "boolean":
        return "boolean"
    if type_name == "null":
        return "null"
    if "const" in prop:
        return json.dumps(prop["const"], ensure_ascii=False)
    if isinstance(prop.get("enum"), list):
        return " | ".join(
            json.dumps(v, ensure_ascii=False) for v in prop["enum"]
        )
    raise SchemaGenError(
        "Unsupported property for TS generation: "
        + json.dumps(prop, ensure_ascii=False)[:200]
    )


def _py_base_type(prop: Mapping[str, Any], schema_set: SchemaSet, stem: str) -> str:
    if "$ref" in prop:
        return schema_set.ref_name(str(prop["$ref"]), stem)
    if isinstance(prop.get("enum"), list) and prop.get("title"):
        return str(prop["title"])
    type_name = prop.get("type")
    if isinstance(type_name, list):
        has_null = "null" in type_name
        non_null = [t for t in type_name if t != "null"]
        if len(non_null) == 1:
            inner = _py_base_type(_without_type(prop, str(non_null[0])), schema_set, stem)
            return f"Optional[{inner}]" if has_null else inner
        inners = [
            _py_base_type(_without_type(prop, str(t)), schema_set, stem)
            for t in non_null
        ]
        union = "Union[" + ", ".join(dict.fromkeys(inners)) + "]"
        return f"Optional[{union}]" if has_null else union
    if type_name == "array":
        items = prop.get("items") or {}
        return f"List[{_py_base_type(items, schema_set, stem)}]"
    if type_name == "object":
        if isinstance(prop.get("properties"), Mapping):
            raise SchemaGenError(
                "Inline object properties are not supported by the generator; "
                "move the object into `$defs` and use `$ref`."
            )
        return "Dict[str, Any]"
    if type_name == "string":
        return "str"
    if type_name == "integer":
        return "int"
    if type_name == "number":
        return "float"
    if type_name == "boolean":
        return "bool"
    if type_name == "null":
        return "None"
    if "const" in prop:
        value = prop["const"]
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int"
        if isinstance(value, float):
            return "float"
        return "str"
    if isinstance(prop.get("enum"), list):
        return "str"
    raise SchemaGenError(
        "Unsupported property for Python generation: "
        + json.dumps(prop, ensure_ascii=False)[:200]
    )


def py_type(
    prop: Mapping[str, Any], schema_set: SchemaSet, stem: str, *, optional: bool
) -> str:
    base = _py_base_type(prop, schema_set, stem)
    if not optional or "default" in prop:
        return base
    if base.startswith("Optional["):
        return base
    return f"Optional[{base}]"


def py_default(prop: Mapping[str, Any], rendered_type: str) -> str:
    if "default" in prop:
        value = prop["default"]
        if isinstance(value, list):
            return "field(default_factory=list)"
        if isinstance(value, dict):
            return "field(default_factory=dict)"
        if isinstance(prop.get("enum"), list) and prop.get("title"):
            members = unique_member_names(prop["enum"])
            index = list(prop["enum"]).index(value)
            return f"{prop['title']}.{members[index]}"
        if isinstance(value, bool):
            return "True" if value else "False"
        if isinstance(value, (int, float)):
            return repr(value)
        return render_string(str(value))
    if rendered_type.startswith("Optional["):
        return "None"
    if rendered_type.startswith("List["):
        return "field(default_factory=list)"
    if rendered_type.startswith("Dict["):
        return "field(default_factory=dict)"
    if rendered_type == "bool":
        return "False"
    if rendered_type == "int":
        return "0"
    if rendered_type == "float":
        return "0.0"
    if rendered_type == "str":
        return '""'
    return "None"


# --------------------------------------------------------------------------- #
# Emission
# --------------------------------------------------------------------------- #


def emit_ts(schema_set: SchemaSet, enums: Sequence[NamedEnum]) -> str:
    lines: List[str] = [
        "/**",
        f" * {HEADER}",
        " *",
        " * Source of truth: protocol/schema/*.schema.json (v0.2, draft 2020-12).",
        " * Regenerate: python tools/schema/build.py",
        " * Verify in CI: python tools/schema/build.py --check",
        " */",
    ]

    for named in enums:
        if named.description:
            lines.extend(_doc_lines(named.description, ""))
        values = " | ".join(render_string(str(v)) for v in named.values)
        lines.append(f"export type {named.name} = {values};")
        lines.append("")

    for stem in schema_set.ordered_stems():
        schema = schema_set.schemas[stem]
        for key, definition in (schema.get("$defs") or {}).items():
            lines.extend(_emit_ts_object(schema_set, enums, stem, schema_set.defs[(stem, key)], definition))
            lines.append("")
        lines.extend(
            _emit_ts_object(schema_set, enums, stem, schema_set.roots[stem], schema)
        )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _emit_ts_object(
    schema_set: SchemaSet,
    enums: Sequence[NamedEnum],
    stem: str,
    name: str,
    schema: Mapping[str, Any],
) -> List[str]:
    if schema.get("type") != "object":
        raise SchemaGenError(f"Generated root/definition {name!r} must be an object")
    lines: List[str] = []
    description = schema.get("description")
    if description:
        lines.extend(_doc_lines(str(description), ""))
    lines.append(f"export interface {name} {{")
    required = set(schema.get("required") or [])
    properties = schema.get("properties") or {}
    for prop_name, prop in properties.items():
        field_name = camel_case(prop_name)
        optional = prop_name not in required
        if prop.get("description"):
            lines.extend(_doc_lines(str(prop["description"]), "  "))
        lines.append(
            f"  {field_name}{'?' if optional else ''}: "
            f"{ts_type(prop, schema_set, stem)};"
        )
    lines.append("}")
    return lines


def emit_py(schema_set: SchemaSet, enums: Sequence[NamedEnum]) -> str:
    lines: List[str] = [
        f'"""{HEADER}',
        "",
        "Source of truth: protocol/schema/*.schema.json (v0.2, draft 2020-12).",
        "Regenerate: python tools/schema/build.py",
        "Verify in CI: python tools/schema/build.py --check",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from dataclasses import dataclass, field",
        "from enum import Enum",
        "from typing import Any, Dict, List, Optional, Union",
        "",
    ]

    for named in enums:
        lines.append("")
        lines.append(f"class {named.name}(str, Enum):")
        if named.description:
            lines.extend(_py_docstring(named.description, "    "))
        members = unique_member_names(named.values)
        for member, value in zip(members, named.values):
            lines.append(f"    {member} = {render_string(str(value))}")
        lines.append("")

    for stem in schema_set.ordered_stems():
        schema = schema_set.schemas[stem]
        for key, definition in (schema.get("$defs") or {}).items():
            lines.extend(
                _emit_py_dataclass(
                    schema_set, stem, schema_set.defs[(stem, key)], definition
                )
            )
        lines.extend(
            _emit_py_dataclass(schema_set, stem, schema_set.roots[stem], schema)
        )

    return "\n".join(lines).rstrip() + "\n"


def _emit_py_dataclass(
    schema_set: SchemaSet,
    stem: str,
    name: str,
    schema: Mapping[str, Any],
) -> List[str]:
    if schema.get("type") != "object":
        raise SchemaGenError(f"Generated root/definition {name!r} must be an object")
    required = list(schema.get("required") or [])
    properties = schema.get("properties") or {}
    required_set = set(required)
    ordered = [prop for prop in properties if prop in required_set] + [
        prop for prop in properties if prop not in required_set
    ]

    lines: List[str] = ["", "@dataclass", f"class {name}:"]
    description = schema.get("description")
    if description:
        lines.extend(_py_docstring(str(description), "    "))
    if not ordered:
        lines.append("    pass")

    for prop_name in ordered:
        prop = properties[prop_name]
        is_required = prop_name in required_set
        rendered = py_type(prop, schema_set, stem, optional=not is_required)
        if prop.get("description"):
            for line in str(prop["description"]).splitlines() or [""]:
                lines.append(f"    # {line}".rstrip())
        if is_required:
            lines.append(f"    {prop_name}: {rendered}")
        else:
            lines.append(
                f"    {prop_name}: {rendered} = {py_default(prop, rendered)}"
            )
    lines.append("")
    return lines


# --------------------------------------------------------------------------- #
# Driver
# --------------------------------------------------------------------------- #


def load_schemas(schema_dir: Path = SCHEMA_DIR) -> SchemaSet:
    schemas: Dict[str, Mapping[str, Any]] = {}
    for path in sorted(schema_dir.glob("*.schema.json")):
        stem = path.name[: -len(".schema.json")]
        try:
            schemas[stem] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SchemaGenError(f"{path}: invalid JSON: {exc}") from exc
    if not schemas:
        raise SchemaGenError(f"No *.schema.json files found under {schema_dir}")
    return SchemaSet(schemas)


def generate(schema_dir: Path = SCHEMA_DIR) -> Tuple[str, str]:
    schema_set = load_schemas(schema_dir)
    enums = collect_enums(schema_set)
    return emit_ts(schema_set, enums), emit_py(schema_set, enums)


def _targets(out: str | None) -> List[Tuple[Path, int]]:
    """Return (path, generated-index) pairs; 0 = TS, 1 = Python."""
    if not out:
        return [(DEFAULT_TS_OUT, 0), (DEFAULT_PY_OUT, 1)]
    path = Path(out)
    if path.suffix == ".ts":
        return [(path, 0)]
    if path.suffix == ".py":
        return [(path, 1)]
    return [(path / "types.generated.ts", 0), (path / "models_generated.py", 1)]


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def package_schema_drift(
    schema_dir: Path = SCHEMA_DIR,
    package_dir: Path = PACKAGE_SCHEMA_DIR,
) -> List[str]:
    """Return byte-level problems between the repo schemas and the wheel copy."""
    problems: List[str] = []
    repo_files = {
        path.name: path for path in sorted(Path(schema_dir).glob("*.schema.json"))
    }
    package_files = {
        path.name: path for path in sorted(Path(package_dir).glob("*.schema.json"))
    }
    for name, source in repo_files.items():
        copy = package_files.get(name)
        if copy is None:
            problems.append(f"{name}: missing from {_rel(package_dir)}")
        elif source.read_bytes() != copy.read_bytes():
            problems.append(f"{name}: copy differs from {_rel(schema_dir)}")
    for name in sorted(set(package_files) - set(repo_files)):
        problems.append(f"{name}: stale copy in {_rel(package_dir)}")
    return problems


def sync_packaged_schemas(
    schema_dir: Path = SCHEMA_DIR,
    package_dir: Path = PACKAGE_SCHEMA_DIR,
) -> List[str]:
    """Mirror the schema directory into package data byte-for-byte.

    Returns the copied file names. Stale files (schemas that were deleted or
    renamed) are removed so the wheel cannot ship a retired contract.
    """
    package_dir = Path(package_dir)
    package_dir.mkdir(parents=True, exist_ok=True)
    repo_files = {
        path.name: path for path in sorted(Path(schema_dir).glob("*.schema.json"))
    }
    for name, source in repo_files.items():
        target = package_dir / name
        source_bytes = source.read_bytes()
        if not target.is_file() or target.read_bytes() != source_bytes:
            target.write_bytes(source_bytes)
    for stale in package_dir.glob("*.schema.json"):
        if stale.name not in repo_files:
            stale.unlink()
    return sorted(repo_files)


def _diff_summary(expected: str, actual: str, target: Path, limit: int = 120) -> str:
    diff = list(
        difflib.unified_diff(
            actual.splitlines(),
            expected.splitlines(),
            fromfile=_rel(target) + " (on disk)",
            tofile=_rel(target) + " (regenerated)",
            lineterm="",
        )
    )
    if len(diff) > limit:
        diff = diff[:limit] + [f"... diff truncated after {limit} lines ..."]
    return "\n".join(diff)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the on-disk generated artifacts; exit 1 on drift",
    )
    parser.add_argument(
        "--out",
        metavar="PATH",
        default=None,
        help="write both artifacts into this directory, or a single .ts/.py file",
    )
    parser.add_argument(
        "--schema-dir",
        metavar="DIR",
        default=str(SCHEMA_DIR),
        help="schema directory (default: protocol/schema)",
    )
    args = parser.parse_args(argv)

    try:
        ts_content, py_content = generate(Path(args.schema_dir))
    except SchemaGenError as exc:
        print(f"schema generation failed: {exc}", file=sys.stderr)
        return 2

    contents = (ts_content, py_content)
    targets = _targets(args.out)
    default_schema_dir = Path(args.schema_dir).resolve() == SCHEMA_DIR.resolve()

    if args.check:
        drifted = False
        for path, index in targets:
            expected = contents[index]
            actual = path.read_text(encoding="utf-8") if path.exists() else ""
            if actual == expected:
                print(f"OK       {_rel(path)}")
                continue
            drifted = True
            print(f"DRIFTED  {_rel(path)}", file=sys.stderr)
            print(_diff_summary(expected, actual, path), file=sys.stderr)
        # The wheel copy only mirrors the repository's default schema dir.
        if args.out is None and default_schema_dir:
            problems = package_schema_drift()
            if problems:
                drifted = True
                for problem in problems:
                    print(f"DRIFTED  {problem}", file=sys.stderr)
                print(
                    "packaged schema copies are stale; run: "
                    "python tools/schema/build.py",
                    file=sys.stderr,
                )
            else:
                count = len(list(PACKAGE_SCHEMA_DIR.glob("*.schema.json")))
                print(
                    f"OK       {_rel(PACKAGE_SCHEMA_DIR)} "
                    f"({count} file(s), byte-identical)"
                )
        if drifted:
            print(
                "generated models are stale; run: python tools/schema/build.py",
                file=sys.stderr,
            )
            return 1
        print(f"generated models are up to date ({len(targets)} file(s)).")
        return 0

    for path, index in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents[index], encoding="utf-8", newline="\n")
        print(f"generated {_rel(path)} ({len(contents[index].splitlines())} lines)")
    if args.out is None and default_schema_dir:
        synced = sync_packaged_schemas()
        print(
            f"synced {len(synced)} schema file(s) -> {_rel(PACKAGE_SCHEMA_DIR)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
