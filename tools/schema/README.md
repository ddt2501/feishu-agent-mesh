# Schema single-source tooling (`tools/schema/`)

`protocol/schema/*.schema.json` is the **single source of truth** for the v0.2
protocol. Everything else is derived or checked:

```text
protocol/schema/*.schema.json  (draft 2020-12, additionalProperties: false)
        │
        ├─ tools/schema/build.py ──► packages/dsh-adapter-spec/types.generated.ts
        │                        └─► packages/core-py/feishu_agent_mesh/models_generated.py
        │
        └─ tools/schema/validate.py ──► protocol/fixtures/*.{valid,invalid}.json

packages/dsh-adapter-spec/types.ts       (handwritten thin layer: re-export + adapter)
packages/core-py/.../models.py           (handwritten thin layer: re-export + legacy aliases + behavior)
```

The generator and validator use **Python 3.10+ standard library only** — no
`jsonschema`, no `datamodel-code-generator`, no npm dependency.

## Commands

```powershell
# Regenerate both artifacts after changing a schema
python tools/schema/build.py

# CI gate: fail (exit 1) when generated artifacts are stale
python tools/schema/build.py --check

# Validate every fixture against its schema (4 valid + 1 invalid counter-example)
python tools/schema/validate.py

# Full test suite (includes drift + fixture tests)
python -m unittest discover -s tests -v
```

`--out PATH` overrides the destination: a directory writes both files there, a
`.ts` or `.py` path writes just that artifact.

## Generated artifacts: never edit by hand

* `packages/dsh-adapter-spec/types.generated.ts`
* `packages/core-py/feishu_agent_mesh/models_generated.py`

Both start with `AUTO-GENERATED FILE - DO NOT EDIT BY HAND.` Any manual edit is
erased by the next build and fails `--check` in CI.

The handwritten files are deliberately thin:

* `types.ts` re-exports the generated data shapes and keeps only the adapter
  runtime contract (`MeshRelayAdapter`, `PeerTurnParams`, `TurnEvent`,
  `InboundDecision`), which a data schema cannot describe.
* `models.py` re-exports generated enums, subclasses generated dataclasses to
  add guard-facing behavior (`PeerRoster.register`, `find_by_*`,
  `resolve_target`, `single_trusted_peer`), and keeps the v0.1 aliases:
  `local_app_id`, `relay_turn_count`, `footer_reason`.

## Adding or changing a field

1. Edit the schema file under `protocol/schema/` (field names are `snake_case`).
2. Regenerate: `python tools/schema/build.py`.
3. Update the handwritten behavior layer only if it needs a new method/alias;
   never duplicate the field definition there.
4. Add or update a fixture under `protocol/fixtures/`.
5. Run `python tools/schema/validate.py` and
   `python -m unittest discover -s tests -v`.
6. Commit the schema + regenerated files + fixture + tests together.

## Drift: what to do when `--check` fails

```
DRIFTED  packages/dsh-adapter-spec/types.generated.ts
--- ... (on disk)
+++ ... (regenerated)
```

The schema changed after the artifacts were generated (or someone hand-edited
an artifact). Run `python tools/schema/build.py`, review the diff, and commit
the regenerated files. Do **not** silence the check by editing the artifact.

## Generator rules (the supported subset)

| JSON Schema | TypeScript | Python |
|---|---|---|
| `string` / `number` / `integer` / `boolean` / `null` | `string` / `number` / `number` / `boolean` / `null` | `str` / `float` / `int` / `bool` / `None` |
| `array` + `items` | `T[]` | `List[T]` |
| `object` + `properties` | `interface` | `@dataclass` |
| `enum` + `title` | named literal union | `class X(str, Enum)` |
| `const` | literal type | base type + value |
| `$ref` (`#/$defs/X` or `./file.schema.json#/$defs/X`) | named type | named type |
| `required` | non-optional property | field without default |
| optional property | `prop?: T` | `Optional[T] = None` (unless schema `default` exists) |
| schema `default` | not emitted | emitted as the Python default |

Naming:

* TS fields are `camelCase` (`self_app_id` → `selfAppId`, `peer_app_id` →
  `peerAppId`); Python stays `snake_case`.
* Root class name comes from the file name (`peer_roster.schema.json` →
  `PeerRoster`).
* `$defs` entries **must** declare a `title`; it becomes the emitted type name.
* Every `enum` subschema **must** declare a `title` so Python can emit a named
  `Enum`; reusing a title with different values is an error.
* Objects must be declared in `$defs` and referenced with `$ref`; inline nested
  objects are rejected (keeps both outputs predictable).
* Python dataclass fields are ordered **required first**, then optional, each
  group in schema declaration order (Python's dataclass ordering rule).

Rendering choice: schema `description` becomes JSDoc in TypeScript and class
docstrings / `#` comments in Python. This is why protocol semantics such as the
canonical turn footer and the `[PEER_STOP]` inbound interception rule live in
`description` and still reach both language bindings.

## Fixtures

Naming is the mapping:

```
protocol/fixtures/<schema_stem>.<valid|invalid>.json
```

* `relay_state.valid.json` must validate against `relay_state.schema.json`.
* `relay_state.invalid.json` must be **rejected** (counter-example guard).
* A fixture whose schema stem does not exist is an error.

The current counter-example deliberately keeps the v0.1 field
`relay_turn_count` and an out-of-range `relay_max_turns`, so a silent schema
rollback or a missing `additionalProperties: false` is caught.

## Validator keyword subset

`tools/schema/validate.py` implements exactly what the protocol schemas use:
`type`, `enum`, `const`, `required`, `properties`, `additionalProperties`,
`items`, `minLength`, `maxLength`, `pattern`, `minimum`, `maximum`, `minItems`,
`maxItems`, `uniqueItems`, `allOf`, `if`/`then`/`else`, `not`, and `$ref`
(local or sibling file). Unknown keywords are ignored. It also checks schema
hygiene (draft 2020-12, object root, `additionalProperties: false`, required
fields declared).

It is intentionally **not** a general JSON Schema implementation. If a new
keyword is needed, add it here, add a fixture that exercises it, and document
it in this table.

## v0.2 renames enforced by the schemas

| v0.1 | v0.2 schema | v0.2 Python legacy alias |
|---|---|---|
| `PeerRoster.local_app_id` | `self_app_id` | `PeerRoster.local_app_id` |
| `PeerIdentity.local_app_id` | `peer_app_id` | `PeerIdentity.local_app_id` |
| `RelayState.relay_turn_count` | `local_turn_count` | `RelayState.relay_turn_count` |
| `OutboundPlan.footer_reason` | `footer` | `OutboundPlan.footer_reason` |
| `InboundGroupMessage.untrusted: true` | `trust_level` enum | (no alias; default `group_member`) |
| `chat_id` on the roster | `chat_overrides[].chat_id` | `PeerRoster.chat_id` kept for the reference guard |

## CI

`.github/workflows/schema.yml` runs on every push / pull request:

1. `python tools/schema/build.py --check`
2. `python tools/schema/validate.py`
3. `python -m unittest discover -s tests -v`
