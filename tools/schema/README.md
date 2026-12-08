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
packages/core-py/.../wire.py             (handwritten wire layer: to_wire() / from_wire())
```

Uniqueness **by property** (JSON Schema cannot express it) is guaranteed by the
roster-specific checks in `validate.py`: duplicate `chat_overrides[].chat_id`,
`peers[].logical_id`, or `peers[].local_open_id` values are rejected.

The generator and validator use **Python 3.10+ standard library only** — no
`jsonschema`, no `datamodel-code-generator`, no npm dependency.

## Commands

```powershell
# Regenerate both artifacts after changing a schema
python tools/schema/build.py

# CI gate: fail (exit 1) when generated artifacts are stale
python tools/schema/build.py --check

# Validate every fixture against its schema (4 valid + 4 invalid counter-examples)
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
  `OutboundPlanForAdapter`, `InboundDecision`), which a data schema cannot
  describe.
* `models.py` re-exports generated enums, subclasses generated dataclasses to
  add guard-facing behavior (`PeerRoster.register`, `find_by_*`,
  `resolve_target`, `single_trusted_peer`), and keeps the v0.1 aliases:
  `local_app_id`, `relay_turn_count`, `footer_reason`.
* `wire.py` owns `to_wire()` / `from_wire()` for every model. It emits **only**
  schema-declared keys and omits `None` / empty-string / empty-list optional
  values, so `dataclasses.asdict` (which leaks `null` and the legacy runtime
  fields) is never used for the wire. Roster `peers` (a dict in memory) become
  a `logical_id`-sorted array, and `chat_overrides` are sorted by `chat_id`.
  `OutboundPlan.target_peer` is runtime-only and never serialized.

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
* `relay_state.invalid.json` must be **rejected** (counter-example guard). It
  keeps the v0.1 `relay_turn_count` field and an out-of-range
  `relay_max_turns`, so a silent schema rollback or a missing
  `additionalProperties: false` is caught.
* `inbound_group_message.invalid.json` uses `trust_level: "stranger"`, an enum
  value the tri-state contract forbids.
* `outbound_plan.invalid.json` declares `text_relay` without `at`, exercising
  the conditional `at` requirement.
* `peer_roster.invalid.json` is schema-valid on purpose: it duplicates
  `peers[].logical_id`, `peers[].local_open_id`, and
  `chat_overrides[].chat_id`, so only the roster semantic checks can reject it.
* `*.invalid.json` is expected to fail as a whole: either schema validation or
  the roster semantic check may reject it.
* A fixture whose schema stem does not exist is an error.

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

On top of the generic subset, `peer_roster` fixtures go through
`check_peer_roster_semantics()`: `chat_overrides[].chat_id`,
`peers[].logical_id`, and `peers[].local_open_id` must be unique. JSON Schema
has no "unique by property" keyword, so this rule lives in the validator: it
fails a violating `*.valid.json`, and its errors also count as a rejection
reason for an `*.invalid.json`.

## Runtime semantics not yet closed（运行时语义未闭环）

The canonical turn footer is **closed**: `protocol.format_relay_footer()` is the
single implementation

```text
—— 接力 <n>/<max> · peer_turn=<k> · id=<message_id>
```

(missing values become `?`), `guard.plan_outbound` uses it for every plan mode
(`text_relay` footer and the `card_report` footer tail), and
`format_text_relay_message` appends the same line when the adapter needs a fully
rendered text. No other footer wording exists in the reference core.

The following runtime behaviors are still follow-up implementation items;
consumers MUST NOT assume they are implemented on this branch:

* writing `last_peer_turn` back into `RelayState` after parsing a peer footer
  (the footer is emitted with the stored value, but nothing parses an inbound
  footer yet);
* `[PEER_STOP]` inbound interception at the inbound layer before any LLM call;
* honoring the `auto_relay_enabled` hard gate in the adapter.

The schemas, their `description` fields, and the fixtures are the contract those
implementations must converge on.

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
4. `npx -y -p typescript@5 tsc --strict --noEmit packages/dsh-adapter-spec/types.ts`
