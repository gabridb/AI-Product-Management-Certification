# Code Architecture — Anonymizer

Technical documentation of the actual code in this repository, as of 2026-08-01 (post
Phase 8, see [PROGRESS.md](../PROGRESS.md) for the authoritative status/next-step log).
This document describes **what the code does and how it fits together**; it does not
restate product decisions already recorded in [CLAUDE.md](../CLAUDE.md) or design
rationale already recorded in the source documents under `docs/`. Where a module's own
docstring already explains a decision well, this document points at it rather than
re-explaining it — read the module docstrings; they are normative, not decorative, in
this codebase.

## 1. Guiding principle, in code terms

> Separation of judgment from structure. The LLM decides only what requires
> interpreting natural language; everything else is deterministic code.

Concretely, this shows up as an import boundary: **`core/` never imports `ai/`.**
Every function in `core/` that needs a model's output takes it as a plain argument
(a dict, a dataclass, an injected `agent1`/`agent2` object) — never as an import.
This is what makes the whole deterministic half of the system (`core/pipeline.py`,
`core/replace.py`, `core/substitutes.py`, `core/learning.py`) unit-testable with
zero-line stubs and runnable with no `anthropic`/`httpx` package installed at all.
`ai/agent.py` is the one module in the repo that ever constructs a prompt, calls a
model, or reads an API key.

## 2. Repo layout

```
core/       deterministic document core — no agents, no UI, no prompts
ai/         the only module that needs a prompt, a model, or a token
dev/        evaluation harness, synthetic cases, fixtures, recordings, pytest suite
review.py   ReviewService port + Flask-facing presentation helpers (root, not core/)
app.py      Flask app — thin routes only
templates/  Jinja2 + htmx partials
static/     htmx.min.js, logo
names.json  jurist-approvable substitute list (root)
learning.json   accumulated correction patterns (root, ships as [])
```

`dev/` is never imported by `core/`, `ai/`, `app.py` or `review.py` at runtime —
Part I's UI ran directly on `dev/fixtures/`; from Phase 3 on it runs on `dev/cases/`
through the real pipeline, but always as data, never as an import.

## 3. Data contracts — `core/schemas.py`

The one file every other module ultimately agrees with. No `jsonschema` dependency:
validation is hand-written Python returning a list of error strings (`[]` = valid).

- **`PRECEDENCE`** — the 16-role list, in order. Order *is* policy: `role_verdict()`
  and the module-level `BOUNDARY = PRECEDENCE.index("expert_witness")` derive
  "must-anonymize" vs. "must-not-touch" purely from list position. Everything else
  in the codebase that needs this list imports it from here rather than restating
  it — `core/rules.py`, `core/replace.py`'s `NON_NAME_TOKENS`, and every tool schema
  in `ai/agent.py` all import `PRECEDENCE` by reference.
- **`Entity`** (B.1) — `canonical`, `variants`, `positions`. What `assemble_entities`
  produces from Agent 1's raw output.
- **`ClassificationResult`** (B.4) — what `Agent2.classify()` returns: roles, gender,
  structure, title, variants, justification, confidence, tool_calls, turns, escalation.
- **`ReviewService`** (B.13, `ABC`) — the UI↔domain port: `load`, `process`,
  `correct_role`, `undo`, `add_entity`, `approve`, plus a concrete (non-abstract)
  `undoable()` defaulting to `[]`.
- **Validators** — `validate_answer_key`/`validate_answer_key_entity` (checks a
  `dev/cases/*/answer_key.json`, including the multi-document `case_07` shape and
  the `role_verdict`/BOUNDARY cross-check) and `validate_results_artifact`/
  `validate_results_entity` (checks the B.7 results shape shared by pipeline output,
  live review state, and `dev/fixtures/*.json`). Both are exercised heavily by
  `dev/tests/test_answer_keys.py` and `dev/tests/test_fixtures.py`; both catch real
  shape drift that a merely-passing test suite has missed at least twice (see the
  comments at [core/schemas.py:38](../core/schemas.py#L38) and
  [core/schemas.py:496](../core/schemas.py#L496) for the two documented incidents).

## 4. Precedence rules — `core/rules.py`

50 lines. Re-exports `PRECEDENCE`/`BOUNDARY` from `schemas.py` (a single list, not
two copies) and adds the two functions that actually consume the ordering:

- **`dominant_role(detected_roles)`** — the most-protective known role among several,
  or `None`. Unknown labels are dropped rather than fatal (one hallucinated role
  alongside a real one still classifies); `None` is the deliberate signal the
  pipeline turns into a `role_not_detected`/`unknown_role` escalation.
- **`should_substitute(role)`** — `True` iff the role sits above `BOUNDARY`. Raises
  (does not default to `False`) on a role outside `PRECEDENCE`, because silently
  preserving a name on an unrecognized label would be the one failure mode this
  function must never produce.

## 5. Substitute assignment — `core/substitutes.py`

Pure structure, no model. Two responsibilities:

1. **`SubstituteAssigner`** — hands out names from `names.json` in list order, one
   document (or shared corpus) at a time. No collision-avoidance, no wraparound
   (design v2.8): running off the end raises `ListExhausted` → `exhausted_list`
   escalation. `used` seeds the assigner with substitutes already standing in the
   document so two entities in the *same* document can never be handed the same
   fictitious name — this is the arithmetic that keeps the per-document map
   injective, not the semantic collision-avoidance the design explicitly removed.
2. **Isomorphic variant generation** (`split_canonical`, `parse_substitute`,
   `variant_map`, `_swap`) — a substitute mirrors the real name's *shape*: same
   gender pool, same first-name/surname count, married-surname carried by the
   second surname. This is what keeps the real→substitute map **injective**, which
   is what makes `restore_original` (§7) an exact inverse rather than a lossy guess.
   Titles (`TITLE_TOKENS`) copy across verbatim — they carry no personal data.

`IndeterminateGender` and `ListExhausted` are the two escalation-triggering
exceptions this module raises; `core/pipeline.rebuild_state` catches both.

## 6. Registry and traces — `core/registry.py`

- **`normalize(text)`** — the one normalization used everywhere identity matching
  matters: casefold → NFD → strip combining marks → collapse whitespace (§T.6).
- **`DocumentRegistry`** — canonical entity → `{substitute, role, justification,
  confidence, variants}`, with a normalized-surface-form index so `lookup_registry`
  (an Agent 2 tool) can find an entity by any of its written forms, not just the
  canonical.
- **`Trace`** / **`CostTrace`** — append-only event lists. `CostTrace` is the one
  place per-call token/cost accounting lands (`tokens_by_agent`, `tokens_by_entity`,
  `cost_by_agent`, `cost_by_entity`); `call_with_cost` (`ai/agent.py`) is its only
  writer. A module-level `TRACE`/`COST_TRACE` pair exists but callers that want real
  numbers must pass their own trace explicitly — the shared global caused test
  pollution five separate times (logged in `PROGRESS.md`), so nothing defaults to it
  silently anymore (`core/pipeline.process`'s `cost_trace` parameter, in particular).

## 7. Replacement engine — `core/replace.py`

The string-substitution layer over a whole document, plus its inverse:

- **`is_surface_form(canonical, form)`** — is `form` a way of writing this person's
  name, and *nothing more*? Implemented as token **containment**, not overlap: every
  name-word in `form` must be one of the canonical's. This is the guard that keeps a
  role noun like "the defendant" (matched 15 times in one real corpus run before this
  existed) from being accepted as a surface form and rewriting the whole document
  around it — see the docstring at [core/replace.py:67](../core/replace.py#L67) for
  the two live incidents (over-substitution; a company's name partially matching a
  role phrase) that shaped this rule.
- **`fullest_name(forms)`** — ranks by name-word count, then by absence of
  non-name words (so a title doesn't inflate a form past a plainer, fuller one),
  then by length. This is what `assemble_entities` uses to pick a canonical on a fold.
- **`apply_replacements(document, mapping)`** — one regex alternation, longest-key-first,
  single left-to-right pass (never a chained `str.replace`, which would rescan its own
  output and double-replace).
- **`invert_mapping`** / **`restore_original`** — the exact inverse, used every time a
  clerk releases a substitution (B.7 persists only `final_document`, so this is the
  only way to recover the real text). Raises if the map isn't injective; falls back to
  a longest-real-form heuristic only for a legacy non-isomorphic artifact.
- **`find_entity_positions`** / **`entity_forms`** — locate every physical mention of
  an entity's current surface forms (substitute forms if substituted, real forms if
  not), longest-form-first so a short variant nested in a longer one isn't double-counted.

## 8. The orchestrator — `core/pipeline.py`

The design's 9-phase sequence, in one function, `process()`:

```
report_names → assemble_entities → classify (per entity) → dominant_role
→ escalation triggers → should_substitute → assign substitute → register
→ apply_replacements → B.7 artifact
```

Key pieces:

- **`assemble_entities(payload, document)`** — deduplicates Agent 1's raw entities
  by normalized surface-form overlap, picks the fullest surviving form as canonical
  **only on a fold** (an unmerged single report stands as-is, since Agent 1 is
  already told not to include titles), and orders entities by first-appearance
  position (this order is what determines which substitute each entity draws).
- **`rebuild_state(state, original_document, assigner)`** — the single substitution
  rule shared by the pipeline's initial run *and* every clerk mutation in
  `review.RealReviewService`: an entity is substituted **iff** it has a known
  dominant role above `BOUNDARY` **and** is not escalated. Re-derives the *whole*
  document from the entity list on every call (not just the touched entity) — this
  is what makes "correct one role, every mention of that name flips" true without
  the caller tracking spans. `review.rebuild_state` is a re-export of this same
  function, asserted equal by test — there is exactly one copy of this rule.
- **`apply_escalation_triggers(entity)`** — the three escalations the orchestrator
  itself raises (`role_not_detected`, `unknown_role`, `low_confidence`); the
  assigner's two (`exhausted_list`, `indeterminate_gender`) are raised later, inside
  `rebuild_state`, because they're only knowable once a name is actually being handed
  out. An agent that already escalated is left untouched.
- **`sync_root_escalations(state)`** — B.7 records every escalation twice (on the
  entity, and in the root `escalations[]` list `dev/evaluate.py` reads for
  `autonomous_resolution`); this rebuilds the root list from the entities after every
  mutation so the two can never disagree (`validate_results_artifact` rejects an
  artifact where they do).
- **`process_corpus(items, assigner=None, **meta)`** — several documents through one
  shared `SubstituteAssigner`, so no two cases in the demo queue draw the same
  fictitious name (a cosmetic property of a fixed, known corpus — not required for
  correctness of any single document).
- **`tokens` field** — populated by snapshotting `cost_trace`'s event count before and
  after this document's own agent calls, so a shared corpus-wide `CostTrace`'s running
  total doesn't leak into one document's reported tokens (a real bug fixed in Phase 8,
  see PROGRESS.md — the field silently reported zero for every live artifact from P5
  through P7).

## 9. Correction learning — `core/learning.py`

Deterministic plumbing around one LLM call (`PatternGenerator.generate`, in `ai/`):
generate → **check** → write → format → inject. The most load-bearing function in
this file is **`assert_pattern_clean(pattern_text, registry)`**: it rejects a
generated pattern that contains the full surface form, individual name token, *or*
substitute of anything in the document's registry. This runs at write time, not just
in a test — the risk it guards is real (the paragraph a `PatternGenerator` is shown
can itself carry a real name), and it deliberately over-rejects (an organization's
ordinary word can trip it) because a lost learning opportunity is a far cheaper
mistake than a leaked name propagating into every future prompt.

- **`register_correction(...)`** — turns one clerk correction into a stored pattern
  dict (`pattern_id`, `wrong_role`, `correct_role`, `pattern_text`, `created_at`),
  appended to `learning.json`. Order is generate → check → write, never write-then-check.
- **`few_shot_block(patterns, cap=FEW_SHOT_SOFT_CAP=15)`** — formats stored patterns
  for Agent 2's prompt slot, oldest-first, trimming to the most recent `cap` with a
  `warnings.warn` (not a silent drop) above the soft cap.
- **`registry_from_state(state)`** — rebuilds a `DocumentRegistry` from a persisted
  B.7 state, since the pipeline's live registry doesn't survive the request.

## 10. The agent boundary — `ai/agent.py`

The largest module (~2,070 lines) and the only one that ever touches a prompt, a
model, or a token. Organized in the phases the implementation plan defines:

### 10.1 Contracts and mocks (Part I, no model)

- **`Agent1`/`Agent2`** (ABCs) — `report_names(document) -> dict` /
  `classify(entity, document, registry) -> ClassificationResult`.
- **`MockAgent1`/`MockAgent2`** — derived directly from `answer_key.json`. **The mock
  is the spec**: it cannot drift from what the evaluator grades against, because it
  reads the same file. `MockAgent2` deliberately returns `confidence: "low"` rather
  than a pre-baked escalation, so the pipeline's own escalation branch is what
  actually runs even in mock mode.
- **`MisclassifyingMockAgent2`** — `MockAgent2` with a deliberately wrong answer
  injected, the deterministic stand-in that drives the correction→pattern→few-shot
  cycle through the UI with no model involved.

### 10.2 Bounded context and tools (Phase 4)

- **`surrounding_paragraph`/`paragraph_bounds`** — the ±`CONTEXT_CHARS` (600) window
  Agent 2 is handed for one entity: whole paragraphs where they fit, a hard character
  cutoff where a single paragraph is longer than the window. This is deliberately
  *not* the whole document — `search_in_document` (below) only means anything if the
  agent doesn't already have everything.
- **`zone_label(position, document_length)`** — `header`/`body`/`signatures` from
  fixed thresholds (10% / 85% of document length, `[DEFAULT]` per the plan §2) — the
  signal case 4 (judge-vs-party-by-signature-position) is built on.
- **Three tools** (`SEARCH_IN_DOCUMENT`, `LOOKUP_REGISTRY`, `ESCALATE_TO_HUMAN`) plus
  the two terminal tools (`EMIT_CLASSIFICATION` for Agent 2, `REPORT_NAMES` forced on
  Agent 1). `ToolBox.search_in_document` answers **per distinct paragraph, not per
  occurrence** — deliberately changed after a real case (20 mentions of one name)
  returned 15,167 characters of repeated paragraphs and buried the decisive one.
- **`ToolBox`** — scoped to one document + registry, so no tool call can ever reach a
  different document's data.

### 10.3 Transport (Phase 4.3)

- **`Message`/`TextBlock`/`ToolUseBlock`/`Usage`** — a minimal stand-in for the
  Anthropic SDK's response types, existing only because replay has to *reconstruct*
  a response from JSON, which the SDK's own classes don't support directly.
- **`call_with_cost`** — the one and only path every `messages.create` call goes
  through; there is no unwrapped path, so the cost table can't miss a call by
  construction.
- **`wire_block`** — reduces any content block (real SDK type or this module's own)
  to the API's documented wire form before it's echoed back into message history.
  Exists because the SDK's and the replay dataclass's serializations differ enough
  to break request hashing across a multi-turn exchange — found the first time a
  full corpus was recorded.
- **`request_hash`** — a strict (no `default=str` fallback) JSON fingerprint of a
  request, used by `ReplayClient` to verify a replayed exchange is answering the
  request that was actually recorded.
- **`Recorder`** / **`ReplayClient`** — write/serve `dev/recordings/<case_id>/<agent>/<n>.json`.
  `ReplayClient` raises `ReplayHashMismatch` rather than silently serving a
  response to the wrong request, and `ReplayExhausted` rather than looping.

### 10.4 The classification loop (Phase 4.4) — `classify()`

Module-level function, up to `MAX_TURNS` (5) turns, always ending in a tool call
(`emit_classification`, `escalate_to_human`) or a `max_turns` escalation — free text
is never parsed as an answer. Notable details:

- **`validate_classification_output`** — deterministic B.3 validation of the model's
  `emit_classification` payload (role membership in `PRECEDENCE`, gender/structure
  consistency for organizations vs. persons, etc.). On the first failure the loop
  feeds the error strings back as a `tool_result` and lets the model retry once; a
  second failure escalates (`unknown_role` if the role itself was bad, `low_confidence`
  otherwise) rather than looping forever.
- **`merged_variants`** — Agent 2's echoed variant list can only **add**, never
  **drop**, forms Agent 1 already found (bounded by the same `is_surface_form` floor
  `ClaudeAgent1` applies to itself). This closes a leak class found in the first live
  run: a model that silently drops one true variant while otherwise looking correct
  leaves every mention written that way un-substituted in the final document.
- **Canonical name never drifts** — the returned `ClassificationResult.entity` is
  always `entity.canonical` (Agent 1's finding), never whatever string Agent 2 happened
  to echo back — another leak class found live (the model "cleaning up" one canonical
  but not another, so `positions`/substitute-shape/clerk card ended up describing three
  different names for what should be one entity).

### 10.5 Real agents (Phases 5–7)

- **`ClaudeAgent1`** — one forced-tool call (`report_names`), no retry (Agent 1
  misses are accepted, not mitigated — the clerk's "add missed entity" flow already
  covers them). Post-processes the model's raw entities through `name_tokens`/
  `is_surface_form`/`find_entity_positions` so a hallucinated non-name (`"the
  defendant"`) or a name with no locatable position can never become an entity.
- **`ClaudeAgent2`** — `classify()` (10.4) plus a real client plus `AGENT2_SYSTEM`,
  and nothing else — every other line of Phase 6 (loop, tools, validation, retry,
  escalation mapping, cost accounting, recording/replay) was already green before
  this class existed, isolating any live/mock divergence to the model's actual
  judgment. `prompt_version` is a derived property (`AGENT2_PROMPT_VERSION` +
  `+fs{n}` for the number of learned patterns actually injected), so the recorded
  version and the prompt that ran can never disagree.
- **`ClaudePatternGenerator`** (Phase 7) — the third and last LLM touchpoint. One
  forced-tool call (`generate_pattern`), given only the paragraph and the two roles
  — never the real→substitute mapping. Its output is only ever trusted after
  `core.learning.assert_pattern_clean` clears it.
- **The two prompts** (`AGENT1_SYSTEM`, `AGENT2_SYSTEM`) are versioned in-file with a
  changelog comment above each constant (`AGENT1_PROMPT_VERSION`/`AGENT2_PROMPT_VERSION`)
  recording exactly what each revision fixed and what live failure motivated it — read
  those comments before touching either prompt; they are the project's record of
  prompt-engineering history, not just a version string.

### 10.6 Provider plumbing

- **`build_client`** — Anthropic SDK pointed at OpenRouter's Anthropic-compatible
  endpoint, `auth_token` only (never also `api_key`, which double-sends the auth
  header and gets rejected). Only valid for `anthropic/*` model ids.
- **`OpenRouterChatClient`** / **`openai_request_body`** / **`message_from_openai_response`**
  — a from-scratch translation layer to OpenRouter's *general* (OpenAI-shaped)
  chat-completions API, for every non-`anthropic/*` model in `dev/prices.json`. This
  is the only place in the module that knows a second wire format exists; everything
  above it (`ToolBox`, the loop, `call_with_cost`, `Recorder`/`ReplayClient`) only ever
  produces/reads the Anthropic Messages shape. `.messages.create(**kwargs)` is the
  uniform surface both clients expose.
- **`build_client_for(model)`** — the one dispatch point deciding which client a
  model id needs; `agents_for_mode`, `review.run_corpus`, and `LiveReviewService`
  all route through it.
- **`agents_for_mode(mode, ...)`** — the startup switch building an `(Agent1, Agent2)`
  pair for `"mock"` (from an answer key), `"replay"` (real agent classes over a
  `ReplayClient`), or `"live"` (real agents, real client, optionally wrapped in a
  `Recorder`). Never falls back to mocks on missing credentials — `live` mode fails
  loudly (`MissingCredentials`) instead.
- **`load_env_file`** — a 20-line hand-rolled `.env` reader (no `python-dotenv`
  dependency), reading `ENV_FILE` at call time rather than at import/default-binding
  time (a trap this repo hit once already — see the docstring). A real environment
  variable always wins over the file.

## 11. The review layer — `review.py`

Sits at the repo root (not `core/`), because it's the UI-facing port plus
presentation, not the deterministic document core itself — though its mutation logic
runs entirely on `core/`.

### 11.1 `ReviewService` implementations, in build order

| Class | Initial state comes from | Mutations |
|---|---|---|
| `FixtureReviewService` | `dev/fixtures/<case_id>.json` | abstract (none) |
| `RealReviewService` | (inherits fixture read) | real: `correct_role`/`undo`/`add_entity`/`approve`, all through `core.pipeline.rebuild_state` |
| `MockPipelineReviewService` | `core.pipeline.process_corpus` over `dev/cases/` with mock agents | inherited from `RealReviewService` |
| `LiveReviewService` | `core.pipeline.process` over `dev/cases/` with `ClaudeAgent1`/`ClaudeAgent2`, **no `answer_key.json` in the path** | inherited, plus `ClaudePatternGenerator` behind the learning cycle |

- **`RealReviewService.correct_role`** — the mutation that matters most: overwrite
  `detected_roles`, clear any pending escalation, `rebuild_state` over the *whole*
  document (so every mention of that name flips, not just the touched span), persist,
  then feed the correction into `_learn_from_correction` (which calls
  `core.learning.register_correction`, swallowing `PatternLeak` — the correction
  itself must not fail because the *optional* learning step produced something unusable).
- **Undo** — a sidecar JSON stack (`<case_id>.undo.json`), not a field on the entity
  (an earlier `_prev` key on the entity itself was flagged as contract drift and
  removed). `undoable(case_id)` is the read side the UI uses to decide which cards
  get an Undo button.
- **Staleness rules** — `FixtureReviewService._read` prefers persisted state only
  while it's newer than the seed it was derived from (regenerating fixtures or
  editing a case document invalidates any state mutated from the older version).
  `LiveReviewService._read` adds a second, live-only rule: a state computed with
  fewer learned patterns than currently exist is stale even though the document file
  never changed (a *different* document's correction just taught Agent 2 something
  this one was classified without) — **unless** a clerk has already acted on this
  case (a correction, or approval), in which case it is never silently re-run
  regardless of pattern count. This two-part rule is what makes the P7 learning demo
  (process A, correct it, process B, B gets it right) actually reliable through the
  UI's normal load path — see the long comment block at
  [review.py:718](../review.py#L718) for the two failure modes it closes.
- **`service_for_mode(mode)`** — the UI-side mirror of `agents_for_mode`: `"fixture"`,
  `"mock"`, `"live"` return a `ReviewService`; `"replay"` raises deliberately
  (`dev/evaluate.py`'s reproducibility check has no UI use for a `ReviewService`).

### 11.2 Presentation helpers

Pure, deterministic transforms over an already-decided B.7 state — no judgment, no
LLM — which is why they live here rather than in `app.py`:

- **`present(state, undoable)`** — derives the queue/review view: case-bar fields
  (court, case number, **real** caption — recovered via `restore_original`, since
  `final_document` already carries substitutes by this point), entity buckets
  (`anonymized`/`kept`/`escalated`/`pending`), escalation colors.
- **`render_document_html(state)`** — renders `final_document` with `<span class="chip">`
  entity markers, escaping everything through `markupsafe`. Spans are computed by
  `_entity_spans`/`_resolve_span_end` against the entity's *current* surface forms
  (`core.replace.entity_forms`), not guessed from the substitute's first/last word —
  an earlier P0-era heuristic this replaced.
- **`metrics_series(rows)`** — builds raw SVG polyline point strings for `/metrics`
  (no charting library), tracking `leak_role_dep`/`over_role_dep` from `dev/runs.csv`.

## 12. Flask app — `app.py`

Deliberately thin (194 lines): routes parse the request, call one `ReviewService`
method, and render a template or a `partials/review_main.html` htmx swap. No domain
logic lives here.

| Route | Method | Does |
|---|---|---|
| `/` | GET | Queue: lists every case via `review.list_case_ids()` + `present()`, with q/type/status filtering |
| `/review/<case_id>` | GET | Full review page |
| `/review/<case_id>/correct_role` | POST | `svc.correct_role` |
| `/review/<case_id>/undo` | POST | `svc.undo` |
| `/review/<case_id>/add_entity` | POST | `svc.add_entity`, with a same-text/offset sanity check against the browser's selection math |
| `/review/<case_id>/approve` | POST | `svc.approve` |
| `/review/<case_id>/audit` | GET | Downloads the B.7 artifact itself as the audit log (it already carries `approved_by`/`approved_at`/every `clerk_action`) |
| `/dev/states` | GET | Hand-authored UI-state fixture switcher |
| `/metrics` | GET | Reads `dev/runs.csv`, renders the SVG trend chart |

`create_app(service=None, mode=None)` takes an injectable `ReviewService`, which is
what lets `dev/tests/test_app.py` drive the whole Flask app against a fixture or mock
service without ever touching a real model. `DEFAULT_MODE` is `mock` unless
`ANONYMIZER_MODE` is set in the environment (`fixture` restores Part I's behavior).

## 13. Frontend — `templates/`, `static/`

Server-rendered Jinja2 + [htmx](https://htmx.org/) (`static/htmx.min.js`, vendored,
no build step, no bundler, no JS framework) — every mutation (`correct_role`, `undo`,
`add_entity`, `approve`) is a POST that swaps back `partials/review_main.html`.

- `base.html` — shell, including the browser-side `window.getSelection()` math that
  produces the `start`/`text` fields `POST /add_entity` checks server-side.
- `queue.html` / `review.html` — the two full pages.
- `partials/entity_card.html` / `kept_card.html` / `escalations.html` / `add_missed.html`
  / `actions.html` / `undo.html` / `publish.html` / `review_main.html` — the
  review-page's card types and the container that re-renders after every mutation.
- `metrics.html` / `dev_states.html` / `error.html` — the two dev-facing pages and
  the 404 page.
- Visual chrome (colors, type scale, spacing, radii) comes from the design-token
  system in [design/DESIGN.md](../design/DESIGN.md), not from ad hoc CSS values —
  see CLAUDE.md's DESIGN.md entry for the resolution history.

## 14. Evaluation harness — `dev/`

`dev/` holds everything needed to build, test, and grade the app; it is not imported
by any runtime module.

- **`dev/cases/case_0{1..7}*/`** — the 7 synthetic evaluation documents (`document.txt`
  or `document_a.txt`/`document_b.txt` for the learning pair) + one hand-signed-off
  `answer_key.json` each.
- **`dev/fixtures/*.json`** — B.7-shaped JSON, some generated from the corpus
  (`dev/generate_fixtures.py`), some hand-authored `state_*` files for UI states the
  answer keys can't express on their own (used by `/dev/states`).
- **`dev/recordings/<case_id>/<agent>/*.json`** — committed L3 replay fixtures
  (recorded request hash + response), what `--mode replay` reproduces exactly.
- **`dev/prices.json`** — per-model `$/Mtok` rates, `_signed_off`, plus a
  `_non_anthropic_note` recording which non-Anthropic models were actually tried and
  why they were rejected (leaks, tool-choice incompatibility, rate limits) — a
  negative-result log kept so a future session doesn't re-spend rediscovering the
  same dead ends.
- **`dev/baseline.json`** — `{"role_dep_leak_rate": 0.0}`, Gabriel-accepted from the
  Phase 8 N=3 Sonnet run; what `--gate` checks a new run against.
- **`dev/evaluate.py`** (843 lines) — the grading engine:
  - `grade`/`grade_detailed` — per-case pass/fail and itemized divergence messages
    (leaks, over-redactions, missing entities, tool-call/escalation mismatches)
    against an answer key, generous-matched via `core.registry.normalize`.
  - `entity_outcomes` — one boolean record per key entity (`role_dependent`,
    `must_anonymize`, `leaked`, `over_redacted`), a separate pass from
    `grade_detailed` built specifically so aggregate rates don't double-count an
    entity that produces two divergence *messages*.
  - `aggregate_metrics` — §T.6's four rates (`leak_role_dep`, `leak_rest`,
    `over_role_dep`, `over_rest`), each split by the entity's own `role_dependent`
    flag, plus `autonomous_resolution` and `tokens_per_document`.
  - `write_runs_csv_row` / `load_baseline` / `gate_passes` — the `dev/runs.csv` row
    writer and the `--gate` mechanism (distinct exit codes: 0 pass, 1 fail, 3 "no
    baseline configured yet").
  - `build_runs` / `evaluate` / `main` — CLI orchestration: `--cases`, `--mode
    {mock,replay,live}`, `--model`, `--full --n 3` (N-run aggregation), `--gate`,
    `--record` (opt-in; live mode defaults to **not** overwriting committed
    recordings mid-grading-run — a real near-miss this default was added to prevent,
    see PROGRESS.md).

## 15. Test suite — `dev/tests/`

Test-first throughout (CLAUDE.md convention): no logic file exists without its test
file already in place. Pytest markers (`unit`, `ui`, `mock`, `replay`, `llm`) gate
which tests need network access; `addopts = "-m 'not llm'"` means the default run is
always free and deterministic. As of the most recent recorded run (PROGRESS.md,
2026-07-31): **831 tests passing**, covering every module in `core/`, `ai/agent.py`
(request shape, loop mechanics, tool schemas, the OpenRouter translation layer, the
recorder/replay pair — all against `ScriptedClient`, no live calls), `review.py`
(all four `ReviewService` classes, staleness rules, the learning-cycle propagation),
`app.py` (full Flask test-client coverage), and `dev/evaluate.py` itself (grading
logic, CSV writing, the gate, all in mock mode so the harness's own plumbing is
proven before a model's judgment enters).

## 16. Where to look for what

| Question | File |
|---|---|
| What order do roles get anonymized in, and why | [core/schemas.py](../core/schemas.py) (`PRECEDENCE`, `BOUNDARY`) |
| How is a substitute name chosen and shaped | [core/substitutes.py](../core/substitutes.py) |
| How does a mention actually get replaced in text | [core/replace.py](../core/replace.py) |
| What happens end-to-end for one document | [core/pipeline.py](../core/pipeline.py) (`process`) |
| How does a clerk correction become a learned pattern | [core/learning.py](../core/learning.py) |
| What does Agent 1 / Agent 2 actually see and say | [ai/agent.py](../ai/agent.py) (`AGENT1_SYSTEM`, `AGENT2_SYSTEM`) |
| How does mock/replay/live get selected | [ai/agent.py](../ai/agent.py) (`agents_for_mode`), [review.py](../review.py) (`service_for_mode`) |
| How does the UI mutate state | [review.py](../review.py) (`RealReviewService`) |
| What does a route actually do | [app.py](../app.py) |
| How is a run graded against ground truth | [dev/evaluate.py](../dev/evaluate.py) |
| What's done, what's pending, what's next | [PROGRESS.md](../PROGRESS.md) |
