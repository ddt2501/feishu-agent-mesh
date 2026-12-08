# Schema single-source tooling (`tools/schema/`)

`protocol/schema/*.schema.json` is the **single source of truth** for the v0.2
protocol. Everything else is derived or checked:

```text
protocol/schema/*.schema.json  (draft 2020-12, additionalProperties: false)
        │
        ├─ tools/schema/build.py ──► packages/dsh-adapter-spec/types.generated.ts
        │                        ├─► packages/core-py/feishu_agent_mesh/models_generated.py
        │                        └─► packages/core-py/feishu_agent_mesh/schema/*.schema.json
        │                            (byte-identical package data for the installed wheel)
        │
        └─ tools/schema/validate.py ──► protocol/fixtures/*.{valid,invalid}.json
                 └── thin CLI over feishu_agent_mesh/contract.py (the one kernel)

packages/core-py/.../contract.py         (validator kernel + semantic rules)
packages/dsh-adapter-spec/types.ts       (handwritten thin layer: re-export + adapter)
packages/core-py/.../models.py           (handwritten thin layer: re-export + legacy aliases + behavior)
packages/core-py/.../wire.py             (handwritten wire layer: to_wire() / from_wire())
```

Uniqueness **by property** (JSON Schema cannot express it) and the other
relational rules are guaranteed by the semantic checks in
`packages/core-py/feishu_agent_mesh/contract.py`:

* duplicate `peers[].logical_id`, `peers[].local_open_id`, or
  `chat_overrides[].chat_id` are rejected;
* every `chat_overrides[].default_peer_logical_id` must resolve in `peers`;
* `relay_state.local_turn_count` (and `last_peer_turn` when present) must not
  exceed `relay_max_turns`;
* `outbound_plan.body` must not contain an `<at>` tag or `@_user_N`
  placeholder in either direction.

Those checks are exposed as `validate_with_semantics()` (schema + semantics)
and `validate_payload(schema_name, payload)`; fixtures, tests, and the runtime
`wire.py` all call the same functions, so the fixture gate and runtime decoding
cannot drift apart. `tools/schema/validate.py` is only the CLI driver: it adds
`packages/core-py` to `sys.path` and re-exports the kernel.

The schema files are also **package data**: `build.py` mirrors
`protocol/schema/*.schema.json` into
`packages/core-py/feishu_agent_mesh/schema/`, and `build.py --check` fails
(exit 1) when the two copies differ byte-for-byte, so an installed wheel always
validates against the same contract as the fixture gate.

The generator and validator use **Python 3.10+ standard library only** — no
`jsonschema`, no `datamodel-code-generator`, no npm dependency.

## Commands

```powershell
# Regenerate both artifacts after changing a schema
python tools/schema/build.py

# CI gate: fail (exit 1) when generated artifacts or the packaged schema
# copy are stale
python tools/schema/build.py --check

# Validate every fixture against its schema (4 valid + 6 invalid counter-examples)
python tools/schema/validate.py

# Full test suite (drift + fixtures + packaging + wire contract)
python -m unittest discover -s tests -v
```

`--out PATH` overrides the destination: a directory writes both files there, a
`.ts` or `.py` path writes just that artifact. `--out` intentionally does not
touch the packaged schema copy (it is only meaningful for the default layout).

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
* `wire.py` owns `to_wire()` / `from_wire()` for every model. Both directions
  are **contract-checked** against the schemas (see “Wire validation” below):
  it emits **only** schema-declared keys and omits `None` / empty-string /
  empty-list optional values, so `dataclasses.asdict` (which leaks `null` and
  the legacy runtime fields) is never used for the wire. Roster `peers` (a dict
  in memory) become a `logical_id`-sorted array, and `chat_overrides` are
  sorted by `chat_id`. `OutboundPlan.target_peer` is runtime-only and never
  serialized.

## Wire validation (`wire.py`)

`from_wire()` is a **validator**, not a permissive projector. Before touching
any key it runs the matching schema plus the semantic checks and raises
`WireError` for every violation:

* missing required keys (never `KeyError`), wrong JSON types, unknown keys;
* booleans must be real JSON booleans — `"false"` / `"true"` strings are
  rejected instead of being flipped by `bool()`;
* integers must be integers and in range — `relay_max_turns=99` or `"4"` is
  rejected, never silently clamped to 12;
* enums must be declared values (`trust_level="stranger"` is rejected);
* duplicate `peers[].logical_id`, `peers[].local_open_id`, or
  `chat_overrides[].chat_id` are rejected, and a chat override whose
  `default_peer_logical_id` does not resolve is rejected (same function as the
  fixture gate);
* `local_turn_count` / `last_peer_turn` above `relay_max_turns` are rejected;
* `body` carrying `<at ...>` or an `@_user_N` placeholder is rejected in
  **both** directions (the same `check_outbound_plan_semantics()` call);
* `schema_version` must be exactly `"0.2"`; a `"0.1"` payload raises
  `WireError` with a migration hint — there is no silent v0.1 compatibility.

`to_wire()` re-validates its **own output** with the same function before
returning it, so a hand-built plan cannot bypass the “adapter renders the tag”
rule and a model that violates the contract fails at the wire boundary instead
of producing an invalid payload. The exported leaf helpers
(`at_target_to_wire()`, `mention_to_wire()`, `chat_override_to_wire()`, …) run
the same `_check_to_wire()` gate, and the generic `to_wire()` dispatch also
covers `AtTarget` / `Mention` / `ChatOverride`, so no public encoder skips
validation. Both directions are covered by `tests/test_wire_validation.py`,
including one assertion per `*.invalid.json` fixture.

The schemas are resolved through `importlib.resources` from the **installed
package**, so a wheel needs no repository checkout; `tests/test_packaging.py`
copies the package (and separately `pip install`s it into a temp dir) and
asserts `to_wire()` / `from_wire()` still work with no `cannot locate` error.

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
protocol/fixtures/<schema_stem>[.<label>].<valid|invalid>.json
```

The optional label lets several counter-examples target the same schema
(`relay_state.invalid.json` + `relay_state.over_max.invalid.json`); the stem
must still name an existing schema.

* `relay_state.valid.json` must validate against `relay_state.schema.json`.
* `relay_state.invalid.json` must be **rejected** (counter-example guard). It
  keeps the v0.1 `relay_turn_count` field and an out-of-range
  `relay_max_turns`, so a silent schema rollback or a missing
  `additionalProperties: false` is caught.
* `relay_state.over_max.invalid.json` is schema-valid on purpose
  (`local_turn_count=10`, `relay_max_turns=4`): only the counter semantic check
  can reject it.
* `inbound_group_message.invalid.json` uses `trust_level: "stranger"`, an enum
  value the tri-state contract forbids.
* `outbound_plan.invalid.json` declares `text_relay` without `at`, exercising
  the conditional `at` requirement.
* `peer_roster.invalid.json` is schema-valid on purpose: it duplicates
  `peers[].logical_id`, `peers[].local_open_id`, and
  `chat_overrides[].chat_id`, so only the roster semantic checks can reject it.
* `peer_roster.dangling_default.invalid.json` is schema-valid on purpose: a
  `chat_overrides[].default_peer_logical_id` points at a peer that is not in
  `peers`.
* `*.invalid.json` is expected to fail as a whole: either schema validation or
  the semantic checks may reject it.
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

`pattern` matching follows ECMA-262 `$` semantics: every unescaped `$` outside
a character class is compiled as Python's absolute end-of-string `\Z`, so an id
ending in a newline (`"ou_peer\n"`, `"cli_agy\n"`) is rejected instead of
matching just before the final newline.

On top of the generic subset, `peer_roster` payloads go through
`check_peer_roster_semantics()`: `chat_overrides[].chat_id`,
`peers[].logical_id`, and `peers[].local_open_id` must be unique and every
`chat_overrides[].default_peer_logical_id` must resolve in `peers`.
`relay_state` payloads go through `check_relay_state_semantics()` (counter
ceiling), and `outbound_plan` payloads through
`check_outbound_plan_semantics()` (tag-free body). JSON Schema has no
"unique by property" or integer-relation keyword, so these rules live in
`contract.py`: they fail a violating `*.valid.json`, and their errors also
count as a rejection reason for an `*.invalid.json`. The very same checks are
applied by `validate_with_semantics()` / `validate_payload()`, which `wire.py`
uses for both directions, so the fixture gate and runtime decoding share one
implementation.

## Canonical turn footer（已闭环）

`protocol.format_relay_footer()` is the single implementation:

```text
—— 接力 <n>/<max> · peer_turn=<k> · id=<message_id>
```

(missing values become `?`). `guard.plan_outbound` uses it for every plan mode
(`text_relay` footer and the `card_report` footer tail), and
`format_text_relay_message` appends the same line when the adapter needs a fully
rendered text. No other footer wording exists in the reference core.

## `[PEER_STOP]` control frame（已定死）

`[PEER_STOP]` is the owner-triggered cross-node stop frame. Its exact **outbound**
wire form is one plain-text Feishu message (`msg_type=text`, never a card):

```text
<at user_id="ou_...">名字</at>
[PEER_STOP]
```

`protocol.parse_peer_stop(text, mentions=None, self_open_id=None)` accepts two
forms because Feishu rewrites the tag on the way in:

1. **Raw / outbound form** — one literal lowercase
   `<at user_id="ou_...">名字</at>` tag followed by a single uppercase
   `[PEER_STOP]` line, no extra prose, no newline inside the tag. When
   `self_open_id` is supplied it MUST equal the tag's `user_id`
   (`ou_...`), so a frame addressed to Peer C cannot stop Peer B.
2. **Feishu inbound form** — `im.message.receive_v1` delivers
   `content.text = "@_user_N\n[PEER_STOP]"` plus a resolved `mentions[]`
   entry. Accepted only when the last line is exactly `[PEER_STOP]`, the
   lines before it are mention residue only, and `mentions` resolves to
   `self_open_id` (or, with no `self_open_id`, to exactly one mention whose
   id is `ou_...`).

Everything else is `False`: a bare `[PEER_STOP]` mentioned inside normal text,
prose before/after the marker, a differently-cased `[peer_stop]`, more than one
`<at>` tag, an unresolved `@_user_N` with no matching mention, and a `cli_...`
target. The receiving node MUST call this predicate at the inbound layer BEFORE
any LLM call, set `RelayState.peer_stop_received=true`, and swallow the message
silently (no prompt, no counter increment). The flag is cleared by the owner's
next message.

## Runtime semantics closure (PR #4 vs host adapters)

Closed in the `feishu_agent_mesh` reference core (PR #4 / `feat/runtime-v0.2-closure`):

* canonical turn footer formatting and parsing (`protocol.format_relay_footer()`,
  `protocol.ParsedRelayFooter`, `protocol.parse_relay_footer()`) with
  last-non-empty-line control marker enforcement and CommonMark single-line
  backtick fence handling (`protocol.parse_control_markers()`);
* `[PEER_STOP]` outbound rendering/planning (`protocol.format_peer_stop_message()`,
  `protocol.build_peer_stop_plan()`) and post-dedup / pre-LLM inbound
  interception in `MeshRelayGuard.evaluate_inbound()` (sets
  `RelayState.peer_stop_received=True` and optionally fails closed on
  `auto_relay_enabled` when `RelayPolicy.fail_closed_auto_relay_on_peer_stop=True`),
  plus clearing `peer_stop_received` on the owner's next non-`/stop` message;
* `/stop` and `/pause` emergency-stop handling generating `InboundDecision.peer_stop_plans`
  for every chat-trusted peer;
* `message_id` idempotency dedup (`MeshRelayGuard.is_duplicate_message()` /
  bounded FIFO cache via `max_dedup_cache`) running before state mutations or
  LLM turns;
* authoritative `trust_level` classification (`MeshRelayGuard.classify_trust_level()`,
  ignoring caller-supplied `InboundMessage.trust_level` and recording the
  verdict on `InboundDecision.trust_level`);
* per-chat `chat_overrides` trust & default peer resolution
  (`PeerRoster.is_peer_trusted_in_chat()`, `default_peer_for_chat()`,
  `single_trusted_peer(chat_id)`), honored by both `evaluate_inbound()` and
  `plan_outbound()`;
* `last_peer_turn` write-back and `local_turn_count` reconciliation from inbound
  footers in `MeshRelayGuard.evaluate_inbound()`;
* `auto_relay_enabled` hard gate in `evaluate_inbound()` and `plan_outbound()`,
  owner-only `MeshRelayGuard.set_auto_relay_enabled(..., read_only_session_ready=...)`,
  and `MeshRelayGuard.reset_on_restart_or_config_change()`;
* `MAX_TEXT_RELAY_CHARS = 4000` single-message cap (never split) in
  `MeshRelayGuard.plan_outbound()` and `extract_card_ast_text()` depth guard
  (`MAX_CARD_WALK_DEPTH = 64`) + Feishu Card 2.0 `list` AST support
  (`MAX_LIST_INDENT_LEVEL = 8`);
* explicit v0.1 → v0.2 migration helpers (`migrate.migrate_v01_peer_roster()`,
  `migrate.migrate_v01_relay_state()`); `wire.from_wire()` still strictly
  rejects `schema_version="0.1"`.

Remaining host-adapter wiring (`feishu-agy-bridge` / `dsh-im-connect`):

* calling `evaluate_inbound()` / `plan_outbound()` on live Feishu events and
  persisting `RelayState` / `PeerRoster` via `to_wire()` / `from_wire()` (running
  `migrate.py` helpers explicitly for any legacy v0.1 files);
* dispatching `InboundDecision.peer_stop_plans` as `msg_type=text` messages via
  `format_peer_stop_message()` and rendering `text_relay` / `card_report` plans;
* verifying that the host's dedicated read-only peer session is ready before
  calling `set_auto_relay_enabled(..., enabled=True, read_only_session_ready=True)`,
  and calling `reset_on_restart_or_config_change()` on process restart or config
  reload;
* converting inbound `interactive` card payloads with `extract_card_ast_text()`
  before constructing `InboundMessage`.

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

1. `python tools/schema/build.py --check` (generated artifacts + packaged schema
   copies)
2. `python tools/schema/validate.py`
3. `python -m unittest discover -s tests -v` (includes the packaging tests)
4. `npx -y -p typescript@5 tsc --strict --noEmit packages/dsh-adapter-spec/types.ts packages/dsh-adapter-spec/type-tests.ts`
   (the negative `@ts-expect-error` cases are compile-time gates)
