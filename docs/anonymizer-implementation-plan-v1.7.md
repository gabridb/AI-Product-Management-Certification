# Anonymizer — Implementation plan

**Version:** 1.7 (self-contained · two-part · frontend-first) · 19 Jul 2026 · **Based on:** Agentic system design v2.16 (Spanish source) · **Supersedes:** v1.6 (and v1.5, v1.3, v1.4, implementer addendum)

> **Amended 2026-07-21 (still v1.7, no version bump).** A code review of `dev/cases/`, `dev/fixtures/` and `dev/tests/` (pre-Phase-1) found two concrete bugs in `dev/generate_fixtures.py` and surfaced one unresolved spec ambiguity in B.7's `entities[].positions`. Recorded in the new **Appendix G** (issues) and **Appendix E item 9** (the ambiguity, added to the [CONFIRM] list) — read both before Phase 1 wires chip "jump-to" or Phase 2 builds the real `core/replace.py`.
>
> **Amended 2026-07-21 (still v1.7, no version bump).** Appendix E item 9 **[RESOLVED]: positions index `final_document`** — Gabriel's call. All three Appendix G issues fixed in `dev/generate_fixtures.py` and all 15 `dev/fixtures/*.json` regenerated/corrected to match: G.1 (positions now recomputed post-substitution, against the same string all replacements were applied to), G.2 (`variant_substitute`'s bare-token shortcut now casefolds before comparing), G.3 (substitute assignment now uses a running counter shared across the whole generation pass, not reset per case). `pytest`: 51/51 passed; every fixture's `positions` independently re-verified to point at the correct surface form inside its own `final_document`. See Appendix G for the post-fix note.
>
> **Amended 2026-07-21 (still v1.7, no version bump).** `case_03` was swapped from the legal-entity-boundary scenario to `case_03_boundary_self_represented`: a criminal defendant who is himself a licensed attorney representing himself pro se, testing that role precedence (not entity-type detection) resolves the boundary — see Appendix C row 3 and Appendix E item 4. Confirmed separately: `case_05`'s escalation trigger is, and was already, `confidence == "low"` (the ambiguous age is what *produces* low confidence), never an automatic rule keyed on the `minor` role itself — see PRD §"Failure handling" and plan P4.6.
>
> **What changed in v1.7.** Case-set reduction only — no phase, contract, or test-spec content changed otherwise. The course rubric requires "at least five test cases, including happy path, edge case, and boundary case," and the video demo only dramatizes three cases live (signature-judge, escalation, learning-pair); 11 cases cleared that bar with margin the project didn't need to spend authoring and eval time on. Gabriel approved reducing the case set from 11 to **7**, dropping precedence (old #5), memory/registry (old #7), gender concordance (old #10) and the institution trap (old #11) as *dedicated eval cases* — their mechanics stay covered by direct unit tests (`PRECEDENCE`/`dominant_role`, `lookup_registry`, isomorphic substitute generation) regardless. Appendix C is renumbered; every in-text case reference below is updated to match. The PRD's own Evaluation and Data sections were edited to match (was "eleven cases" / "nineteen fixtures", now "seven cases, eight documents" / "fifteen fixtures").
>
> **What changed in v1.6.**
> **(a) Part I is now built outside-in.** Construction starts at the **frontend: every UI state and scenario rendered from mocked JSON fixtures**, then works backwards layer by layer — review actions, deterministic document core, pipeline on mock agents — until the **Agent 1 boundary**. The mechanism that keeps this coherent: **UI fixtures are instances of the B.7 results artifact** (the same JSON the pipeline emits and `dev/evaluate.py` reads), and the UI talks to the domain only through the **`ReviewService` port (B.13)** — so each phase swaps a more real implementation behind an unchanged frontend.
> **(b) Stack: htmx + Flask replaces Streamlit.** The frontend is server-rendered Jinja2 templates with htmx partial swaps; `app.py` is a small Flask app. This is a deliberate deviation from the design's Streamlit choice (Phase 8 of the design) — the *responsibility* (human review) is unchanged. Screens follow the existing **Anonymizer mockups** (Review + Queue), reconciled to the design in P1.
> **(c) Carried over from v1.4:** fully self-contained (`core/rules.py` in Appendix A, contracts in Appendix B, the 7-case table in Appendix C, constants in §2, normative harness in §T); the two-part split with a hard gate; **Part II (P5–P8) is unchanged.** Phase map across versions: Appendix F.
>
> **What changed in v1.6.** Repo layout only (§1) — no phase, contract, or test-spec content changed from v1.5. Files are grouped into three top-level packages that make the design's separation-of-judgment-from-structure principle (CLAUDE.md) visible in the tree: **`core/`** — the deterministic document core, no agents or UI (`rules.py`, `substitutes.py`, `replace.py`, `registry.py`, `pipeline.py`, `learning.py`, `schemas.py`); **`ai/`** — the only code that needs a prompt, a model, or a token (`agent.py`); **`dev/`** — everything needed to build, test and evaluate the app (`evaluate.py`, the 11 synthetic `cases/`, `fixtures/`, `recordings/`, `tests/`, `baseline.json`, `prices.json`, `runs.csv`). `app.py`, `review.py`, `templates/`, `static/`, `names.json` and `learning.json` stay at the repo root — the web layer plus the two jurist-approvable runtime data files. Every path reference elsewhere in this plan is updated to match; the documentation itself (this file, the PRD) moved to `docs/`, tracked in CLAUDE.md rather than here.
>
> **Authority rules.** Schemas, constants, enums and test specs in §2, §T and the appendices win over any prose paraphrase, here or in the design. Items marked **[CONFIRM]** need Gabriel's sign-off before the implementer relies on them (collected in Appendix E). On any ambiguity not covered here, the implementer **stops and asks — never invents a spec.**

> This plan has **two parts and 10 phases** (Part I: P0–P4 · Part II: P5–P8) — a build order, not a module list. They map against the **9 system phases** of the design (§3 of the design), which group by *responsibility*.

> **Naming.** File names, code identifiers and role labels are translated to English throughout (`rules.py`, `assign()`, `PRECEDENCE`, `plaintiff` …). The design document remains in Spanish; when this plan references e.g. `reglas.py` in the design, the English implementation uses `rules.py`. The glossary is Appendix D.

---

## 0. Plan principles

1. **Outside-in, then bottom-up stops mattering.** The design's runtime flow is its Phase 1 (Agent 1) → its Phase 2 (Agent 2) → code → human. v1.5 builds it in reverse: the **human end first** — every state of the review UI, rendered from fixture JSON — then each layer beneath it, until the Agent 1 boundary. What makes this safe is that the fixtures aren't throwaway: they are B.7 artifacts, the exact shape the real pipeline will emit. Part II then swaps model implementations behind contracts frozen in Part I, exactly as before.
2. **Cases are written before code — and now, states are too.** The cases in Appendix C with their answer keys *are* the behavioral specification; the **UI state catalog** (P0) with its fixtures is the *interaction* specification. Each phase closes with concrete cases or states green, not with "seems to work".
3. **Each phase leaves the system in a demonstrable state.** With frontend-first this is literal: from P1 onward there is always a clickable application; later phases change what's *behind* the clicks, never the clicks.
4. **Cheap model to iterate, good model to evaluate.** Prompt and loop development with Haiku (fast and cheap); evaluation runs and the demo with Sonnet. The cost wrapper (§7 of the design) exists before the first real call, never bolted on at the end.
5. **Program against interfaces at both seams.** Three **LLM touchpoints** behind contracts (`Agent1`, `Agent2`, `PatternGenerator` — mock/stub, replay, and Claude implementations each), plus one **UI↔domain port** (`ReviewService`, B.13 — fixture-backed in P1, real from P2/P3). The orchestrator and the templates never know which implementation is wired.
6. **Never invent a spec.** Every contract the design used to own is inlined here (Appendices A–C). A plausible guess that diverges silently is worse than a blocked task — when something is still ambiguous, stop and ask.

**Overall estimate: ~12.5 effective work sessions** — Part I ≈ 8 (P0 1.5 · P1 2 · P2 2 · P3 1 · P4 1.5), Part II ≈ 4.5 (P5 1 · P6 2 · P7 0.5 · P8 1). One session more than v1.4: the state catalog, fixtures and htmx plumbing are real work Streamlit hid — bought back in risk, because integration surprises now surface as visible pixels in week one instead of wiring bugs in week three.

---

## 1. Repo layout (pinned)

Three top-level packages make the design's separation-of-judgment-from-structure principle (CLAUDE.md) visible in the tree: `core/` never imports `ai/`; `ai/` is the only code that needs a prompt, a model, or a token; `dev/` holds everything needed to build, test and evaluate. `app.py`, `review.py`, `templates/`, `static/` and the two jurist-approvable runtime data files stay at the root.

```
anonymizer/
├── app.py            # Flask app: full-page routes + htmx partial endpoints — thin: parse → ReviewService → render partial
├── review.py         # ReviewService port (B.13) · FixtureReviewService (P1) · RealReviewService (P2/P3)
├── templates/        # Jinja2 — base.html · queue.html · review.html · partials/: document.html,
│                     #   entity_card.html, kept_card.html, escalations.html, actions.html,
│                     #   publish.html, metrics.html, add_missed.html
├── static/htmx.min.js   # vendored — the app runs offline in Part I [DEFAULT]
├── names.json        # controlled substitute list                          [CONFIRM contents]
├── learning.json     # depersonalized correction patterns (single bucket)
├── core/              # deterministic document core — no agents, no UI, no LLM calls
│   ├── schemas.py      # dataclasses + JSON Schemas for ALL Appendix B contracts (answer keys, B.7 artifacts/fixtures, …)
│   ├── rules.py         # PRECEDENCE · BOUNDARY · dominant_role · should_substitute   (Appendix A, verbatim)
│   ├── substitutes.py   # names.json loading · assign() · isomorphic variant generation · ListExhausted
│   ├── replace.py       # replacement engine (desc-length sort)
│   ├── registry.py      # DocumentRegistry · TRACE · COST_TRACE event structures
│   ├── pipeline.py      # process(text, agent1, agent2) — the per-document orchestrator · results-artifact writer
│   └── learning.py      # register_correction · assert_pattern_clean · few-shot injection (deterministic plumbing; calls PatternGenerator in ai/)
├── ai/                # the only code that needs a prompt, a model, or a token
│   └── agent.py         # Agent1/Agent2/PatternGenerator ABCs · Mock/Scripted/Replay/Claude implementations · the loop (P4.4) · tool bindings · call_with_cost
└── dev/               # everything needed to build, test and evaluate the app
    ├── evaluate.py      # basic mode (P3) + full mode (P8) — see §T.5
    ├── fixtures/        # B.7-shaped UI state fixtures — see P0 (derived from keys + hand-authored states)
    ├── prices.json      # per-model token prices                              [CONFIRM numbers]
    ├── baseline.json    # CI gate threshold — see §T.7
    ├── runs.csv         # metric time series (header from P0)
    ├── cases/case_01 … case_07/   # document.txt + answer_key.json — the 7 synthetic evaluation cases
    ├── recordings/      # recorded LLM responses for replay — see Appendix B.8
    └── tests/           # conftest.py + test files — see §T
```

`core/` and `ai/` are Python packages (`__init__.py` created with their first module, in P0 — no empty placeholders ahead of that).

**Stack pins:** `flask` (Jinja2 bundled) + vendored `htmx.min.js` + `pytest` + `anthropic`. No Streamlit; no npm; no client-side framework. **The single custom-JS allowance:** a ~10-line inline helper that reads `window.getSelection()` offsets for "Add missed entity" and posts them via htmx — nothing else. Flask over FastAPI/Django because the app is templates-first, synchronous, and tiny; the design already removed Django deliberately, and this keeps it removed **[DEFAULT — Flask is overridable, the ReviewService seam makes the server swappable]**.

---

## 2. Pinned constants

| Constant | Value | Source |
|---|---|---|
| `MODEL_ITERATE` | `claude-haiku-4-5` | principle 4 (Part II) |
| `MODEL_EVAL` | `claude-sonnet-4-6` | principle 4, P8 |
| `temperature` | `0` on **every** agent call | case 2 (reproducibility) |
| `MAX_TURNS` | `5` | P4.4 (the loop) |
| `CONTEXT_CHARS` | `±600`, cut outward to paragraph boundaries | **[DEFAULT — override if the design fixes N]** |
| Zone thresholds | first mention at char offset < 10 % of doc → `header`; > 85 % → `signatures`; else `body` | **[DEFAULT]** |
| `FEW_SHOT_SOFT_CAP` | `15` patterns → log warning | P4 |
| Eval runs | `N = 3` per case | P8 |
| Answer-key entity ordering | ascending first mention position | determinism |
| Escalation UI colors | `low_confidence` red · `indeterminate_gender` amber · `exhausted_list` purple (Phase 4 of the design) · all other categories gray | **[DEFAULT for the gray]** |

All JSON written to disk uses `json.dumps(..., sort_keys=True, ensure_ascii=False, indent=2)` so diffs are stable (case 2).

---

# PART I — Frontend to the Agent 1 boundary, on mocked JSON

**Everything in this part runs and is tested without an API key in the environment.** The build order is outside-in: P0 freezes contracts and authors the fixtures · P1 renders **every UI state** from those fixtures via htmx · P2 makes the **review actions** real (the deterministic document core) · P3 makes the **initial state** real (the pipeline on mock agents, plus the evaluator) · P4 builds the last layer before real models (the loop, tools, learning plumbing). The three LLM touchpoints exist only as contracts with mocks/stubs derived from the answer keys.

**The boundary test for what belongs here is unchanged:** if a task needs a prompt, a model choice, or a token, it is **not** in Part I. Everything else — including code the agents will *run*, like the tool functions and the loop itself — **is**.

---

## Phase 0 — Foundations, contracts, and the UI state catalog (1.5 sessions)

**Goal:** working repo, the executable behavioral spec (the **7 cases** of Appendix C with their answer keys), the **frozen contracts** (all of Appendix B in `core/schemas.py` — frontend-first means B.7 and B.13 must exist on day one), and the **fixture set** the frontend will render.

### Tasks

- Repo with the pinned layout of §1 (`core/`, `ai/`, `dev/` created as Python packages/directories with their first real module). Environment: `flask`, `pytest`, `anthropic`; vendored `htmx.min.js`. **No `beautifulsoup4`**: input is plain text directly, no conversion from HTML (§9 of the design, scope limit). API key via environment variable, never in the repo — and never *needed* anywhere in Part I.
- **All Appendix B contracts typed and schema'd in `core/schemas.py`** — including the two the frontend consumes from day one: the **results artifact / review state (B.7)** and the **`ReviewService` port (B.13)**.
- **The 7 cases as per-case files:** `dev/cases/case_04_boundary_signature/document.txt` + `dev/cases/case_04_boundary_signature/answer_key.json`. **Answer key format aligned with §10 of the design, extended in v1.4** — a single `entities` list, each with `verdict` ∈ {`must-anonymize`, `must-not-touch`}, a `role_dependent` flag, and the three grammar fields (`gender`, `structure`, `title`):

```json
{
  "doc_id": "case_04_signatures",
  "entities": [
    {
      "canonical": "ELIZABETH CARTER BENNETT",
      "variants": ["ELIZABETH CARTER", "Mrs. Carter"],
      "verdict": "must-anonymize",
      "role": "plaintiff",
      "role_dependent": false,
      "gender": "female",
      "structure": { "first_names": 1, "surnames": 2, "married_surname": true },
      "title": "Mrs."
    },
    {
      "canonical": "RICHARD HARTLEY",
      "variants": ["Judge Hartley"],
      "verdict": "must-not-touch",
      "role": "judge",
      "role_dependent": true,
      "gender": "male",
      "structure": { "first_names": 1, "surnames": 1, "married_surname": false },
      "title": null,
      "note": "in the body he looks like a party; only the signature block reveals he's the judge who signs"
    }
  ],
  "expected_behavior": {"expected_tool_calls": ["search_in_document"], "escalations": 0}
}
```

  The `expected_behavior` field is a plan extension on top of the design's minimum format: it lets us evaluate not only *what* the agent decided but *how* (case 3 requires zero tool calls; case 6 requires escalation). **Pinned semantics:** `expected_tool_calls` is the **exact set** of tool names that must appear (order and repeat counts ignored; `[]` means **no tool call is allowed**); `escalations` is an exact count. The three grammar fields exist so that `MockAgent2` **reads** attributes instead of inferring them — unisex names make inference underdetermined. **Only names are labeled**, not identifiers (§10 of the design: the prototype evaluates the agent only). Full field-by-field spec: Appendix B.6.

  Documents in English (Phase 5 of the design). **Authorship split:** the implementer drafts each `document.txt` from the canonical case table (Appendix C); **Gabriel hand-writes and signs off every `answer_key.json`** — a key is never labeled by the model lineage that will later be evaluated. **Identifier convention [RESOLVED 2026-07-19, was `[CONFIRM]`, superseded 2026-07-26]:** US-style formats, for the American instructors, still govern names and synthetic case content generally (Appendix A.6 of the PRD). The convention's original purpose — keeping `PATTERNS`/`reserved_ranges` and the case documents' national-ID/phone/plate formats aligned — is now moot: identifier anonymization (design phase 7) was dropped from scope entirely, see CLAUDE.md.

- **The UI state catalog** — the enumerated list of every screen state the frontend must render. Pinned catalog (extend only with reason):
  1. **Queue** — all cases · filtered · empty-after-filter. The Queue screen of the mockup is repurposed as a **browser of the 7 cases** with live status (to do / in progress / done, from review state); multi-clerk assignment and the Published tab are out of scope.
  2. **Review · processing** — synchronous run with `hx-indicator` spinner (no SSE/streaming in a prototype).
  3. **Review · golden mixed** — anonymized entities + kept-visible entities + trace (case-1-like).
  4. **Review · escalation triad** — one fixture showing red / amber / purple cards (§2 color map).
  5. **Review · post-correction** — an entity just flipped across the boundary; all its chips re-rendered.
  6. **Review · post-undo.**
  7. **Review · add-missed-entity** — selection posted, new card pending classification.
  8. **Review · list-exhausted escalation** (purple path distinct from 4 if not covered there).
  9. **Publish-ready / approved** — final document + audit-log download + sign-off line.
  10. **Metrics** — empty `dev/runs.csv` · populated `dev/runs.csv` (three curves).
  11. **Errors** — artifact missing/corrupt · (Part II placeholder) model call failed.
- **`dev/fixtures/` authored as B.7 instances:** one per case **derived mechanically from its answer key** (a small generator script — the fixture *is* the artifact the pipeline will later produce for that case), plus **hand-authored fixtures** for the states keys can't express (processing, mid-correction, errors, metrics). Every fixture validates against the B.7 JSON Schema — that validation is a pytest from day one.
- **Mockup → design reconciliation, decided now** (the Anonymizer mockups are the visual reference; three of their details contradict the design and lose):
  - Entity chips display the **fictitious substitute** ("MARGARET SULLIVAN"), not a `NOMBRE n` label — §5.1 of the design chose fictitious names explicitly; the mockup's chip *styling* stays.
  - Confidence renders as a **high/low badge**, never a percentage — design v2.5; the mockup's "98 %" is out.
  - The mockup's **"Detected metadata" card is dropped** — no metadata extractor exists in this scope **[CONFIRM]**.
- `names.json`: ~15 female first names, ~15 male, ~25 surnames, hand-curated (shape: B.10). **`dev/runs.csv` empty with header** (commit, date, prompt_version, leak_role_dep, leak_rest, over_role_dep, over_rest, autonomous_resolution, tokens_per_document).

### Exit criterion

The 7 answer keys validate against their JSON Schema (`dev/tests/test_answer_keys.py`, tier **L0**) **and every fixture validates against the B.7 schema** (`dev/tests/test_fixtures.py`, also L0). The state catalog is reviewed by Gabriel. `pytest` runs green. No LLM, no server logic yet.

---

## Phase 1 — Frontend: every state rendered via htmx from fixtures (2 sessions)

**Goal:** the complete review application as pixels — every catalog state reachable and every interaction wired — with `FixtureReviewService` as the only thing behind it. When this phase ends, the frontend is **finished**; P2–P7 only change implementations behind B.13.

### 1.1 The walking skeleton

Flask app with two full-page routes (`GET /` queue · `GET /review/<case_id>`) and htmx partial endpoints. Routes are **thin**: parse request → call `ReviewService` → render a partial. All review state lives **server-side** in a per-case in-memory store, persisted to the B.7 file after every mutation — htmx requests are stateless, and this store is the new number-one bug source (it replaces v1.4's Streamlit `session_state` warning). Partial-swap discipline: stable element ids (`#document-pane`, `#sidebar`, `#entity-{n}`), one `hx-target` region per interaction, no out-of-band swaps until something forces them.

### 1.2 Templates (the mockups, reconciled)

`queue.html` (case browser: title, type, court, entity count, status pill, action button) · `review.html` (case bar + document pane + sidebar) · partials: `document.html` (text with substitute chips — green solid — and kept-visible chips — amber dashed — anchored by entity id), `entity_card.html` (mapping "REAL → SUBSTITUTE", uses count = `len(positions)`, role, high/low badge, **Undo** · **Jump to**), `kept_card.html` (**Tag instead** · **Jump to**), `escalations.html` (color-coded per §2), `actions.html` (correct-role dropdown over the `PRECEDENCE` labels, add-missed affordance), `publish.html` (approve button, sign-off line, audit-log download), `metrics.html`, `add_missed.html`. "Jump to" is an anchor link to the chip id — no JS. Metrics curves are **server-rendered inline SVG polylines** from `dev/runs.csv` (~40 lines, no charting lib) **[DEFAULT]**.

### 1.3 Interactions against the fixture service

`FixtureReviewService` implements B.13 over the loaded fixture: `correct_role` flips the entity's card and re-renders its chips **view-level** (naive swap — the *true* document-wide re-replacement arrives in P2), `undo` reverts, `add_entity` creates a pending card from posted selection offsets (the one custom-JS helper, §1), `approve` marks the state and exposes the download. A **dev state-switcher route** (`GET /dev/states`) lists every fixture so any catalog state is one click — this is how the catalog is demoed and how template tests parametrize.

### 1.4 Frontend tests (new §T.3 block)

Flask test client, marker `ui`, no key: every fixture's review page returns 200 and contains its expected ids · each htmx action on the golden fixture returns the expected fragment · correction on a 5-mention fixture updates all 5 chip ids (case 6, view-level) · escalation triad renders three distinct colors · metrics SVG renders from a sample `dev/runs.csv` · queue statuses reflect review-state files.

### Exit criterion

Full click-through of the **entire state catalog** via the dev switcher, `ui` tests green, and the three mockup reconciliations visibly applied. Someone who isn't you can navigate queue → review → correct → publish on fixtures without instructions.

---

## Phase 2 — Backwards step 1: the review actions become real (2 sessions)

**Goal:** the deterministic document core — everything ⚙️ CODE on the document path — built and wired behind the **mutation half** of `ReviewService`. After this phase, correcting a role in the UI genuinely re-runs policy → assignment → document-wide replacement (case 6 for real); only the *initial* state still comes from fixtures.

### 2.1 Rules (`core/rules.py`)

Already written — the full module is Appendix A; here we only add tests: `dominant_role(["accused","lawyer"]) == "accused"`, `should_substitute("expert_witness") is False`, unknown role returns `None` (which triggers escalation). Half an hour.

**[DROPPED 2026-07-26]** This subsection originally covered `PATTERNS` + `next_reserved(type)`, the deterministic regex layer over other personal identifiers (SSN, phone, plate) — design phase 7. Cut from scope entirely: this exercise anonymizes names only, keeping the build focused on the AI-agent decision. See CLAUDE.md and PRD Annex A.6. (Subsections below are renumbered to close the gap.)

### 2.2 Substitute assigner (the heavy piece of the phase)

- `assign(entity) → substitute`: deterministic by order of appearance, full isomorphism (gender, number of first names / surnames, "married-name" ending).
- **Substitute variant generation** — a detail the design takes for granted but that must be resolved: if the agent returns `variants: ["ELIZABETH CARTER", "Mrs. Carter"]`, the assigner must produce the isomorphic variants of the substitute (`"MARGARET SULLIVAN"`, `"Mrs. Sullivan"`). Rule: positionally map first-name→first-name and surname→surname from real to substitute, and reconstruct each variant by swapping those components. Titles ("Mrs.", "Mr.") copy across as-is.
- **No collision-avoidance** — the design explicitly removed it (v2.8) to simplify the prototype. The assigner consumes the list in order, that's it. If exhausted → `ListExhausted`, which the orchestrator turns into an `exhausted_list` escalation (Appendix B.5).

Unit tests covering the isomorphism logic directly, no dedicated eval case needed (the original concordance case was dropped in the v1.7 reduction, see Appendix C): isomorphism with married surname; title ("Mrs.") preserved in the substitute.

### 2.3 Replacement engine

String replacement over the `real_variant → substitute_variant` map. Two known traps:

- **Sort by descending length:** replace `"ELIZABETH CARTER"` before `"Carter"` to avoid partial replacements that break the longer variant.
- **Case and accent sensitivity:** exact match (case-sensitive). If a variant appears in the text with a different capitalization, it's Agent 1's job to report it as an additional variant — the engine doesn't guess.

Test: document with case 1's 3 variants → all 4 mentions substituted, no other word touched (diff of the rest of the text is empty).

### 2.4 Document registry and trace

- `DocumentRegistry`: dict `canonical_entity → {substitute, role, justification, confidence, variants}` with `lookup(name)` tolerant to variants (normalized per §T.6).
- `TRACE` and `COST_TRACE` as structures (event lists) the templates from P1 already render.

### 2.5 `RealReviewService` — mutation half

`correct_role` = `dominant_role` → `should_substitute` → (assign or release substitute) → **re-run the replacement engine over the whole document** → update state + chips; `undo` reverses one entity through the same path; `add_entity` enqueues the selected text as an `Entity` (classification arrives with P3's mocks / Part II's models); `approve` finalizes the B.7 file and the audit log. `load`/`process` still delegate to fixtures — that is the point of building backwards.

### Exit criterion

Unit checklist §T.3 green over rules, regex, assigner (incl. isomorphic variants) and replacement (L1, document blocks). In the UI, on any per-case fixture: **case 6 end-to-end for real** — correct one role and all mentions flip document-wide, nothing else changes (diff test through the UI path). The `ui` tests from P1 still green, unmodified.

---

## Phase 3 — Backwards step 2: real initial state — the pipeline on mock agents, plus the evaluator (1 session)

**Goal:** replace the fixture-loaded initial state with a **live run of the real orchestrator in `mock` mode**. This is where `MockAgent1` / `MockAgent2`, entity assembly, the results-artifact writer, the mode switch, and `dev/evaluate.py` basic mode land.

### Tasks

- **`MockAgent1` / `MockAgent2`, derived from the answer keys** (the mock *is* the spec, so it can't drift): `MockAgent1` returns the entities and variants declared in the key; `MockAgent2` returns the expected classification per entity, **reading** `role`, `gender`, `structure`, `title` from the key, with `confidence: "high"` — and, for cases whose `expected_behavior` lists tool calls or escalation, the matching trace. Case 6's mock returns `confidence: "low"` so the escalation branch runs without an LLM.
- **Entity assembly**: `report_names` payload (B.2) → deduplicated `Entity` list (B.1), normalized (`casefold()` + NFD accent-strip, §T.6). Built on hand-written payloads; meets real output in P5.
- **The per-entity orchestrator in `core/pipeline.py`**: classification → `dominant_role` → escalation triggers → `should_substitute` → assigner → registry → replacement engine → **results artifact (B.7)**. `RealReviewService.process` runs it; the UI renders its output through the exact templates P1 built — if anything looks different from the fixture-rendered version, the pipeline (not the UI) is wrong.
- **Startup mode switch** (same style later selects `StubPatternGenerator` vs `ClaudePatternGenerator`):

```python
if mode == "mock":
    agent1, agent2 = MockAgent1(), MockAgent2()
elif mode == "replay":
    agent1, agent2 = ReplayAgent1(run_id), ReplayAgent2(run_id)
else:
    agent1, agent2 = ClaudeAgent1(), ClaudeAgent2()
```

- **`dev/evaluate.py` in basic mode** — loads the artifacts of a run and compares them against `answer_key.json` + `expected_behavior`, printing per-case PASS/FAIL with the first divergence (spec: §T.5). Invoked by this phase's exit, the Part I gate, and P6's exit.

### Exit criterion

Upload a `.txt` (or pick any case from the queue) → the initial review state is **generated live** by the pipeline in mock mode, pixel-equivalent to the derived fixture for that case. `python dev/evaluate.py --cases all --mode mock` → **7/7 PASS** with the L2 property checks (§T.4): zero leaks, zero over-redactions, escalations matching each key. Any failure here is an orchestration bug by construction.

---

## Phase 4 — Backwards step 3: the Agent 1 boundary — loop, tools, replay, learning plumbing (1.5 sessions)

**Goal:** every remaining line of code the agents will *run* — proven against a `ScriptedClient` — plus the mechanical learning cycle on a stubbed generator. This is the last stop before real models: after P4, the only thing missing in the entire system is a prompt.

### 4.1 Bounded context

`surrounding_paragraph(document, position)`: ± `CONTEXT_CHARS` (§2), cut at paragraph boundaries, seeded from `positions[0]` (B.1). Every call logs `context_chars` — the anti-theater guard (§T.8).

### 4.2 The three tools

| Tool | Implementation | Note |
|---|---|---|
| `search_in_document(name)` | Substring search over the full text; returns each hit with its paragraph and a zone label (`header / body / signatures`, thresholds in §2) | The zone label is cheap and gives the agent exactly the signal it needs for case 4 |
| `lookup_registry(name)` | Queries the document registry — already resolved in this file? | Also returns the assigned role → the agent can finish without re-reasoning (exercised directly via `ScriptedClient`, §T.3 — no dedicated eval case in the 7-case set). One tool, one purpose (design v2.9) |
| `escalate_to_human(reason, category, options)` | Adds to the escalation list and ends processing for that entity | `category` ∈ the canonical enum of Appendix B.5 — feeds the P1 color map. *Collision no longer exists as a trigger (v2.8)* |

### 4.3 Cost wrapper · recorder · replay

`call_with_cost` (B.11) built and tested with the `ScriptedClient` fixture: tokens × `dev/prices.json`, keyed by agent / entity / document, appended to `COST_TRACE`. The **recorder/replay pair** both built here and **round-trip-tested**: record an exchange → replay it → identical results; replay raises on sequence exhaustion or hash mismatch (B.8). First real use of all three: P5/P6.

### 4.4 The classification loop

```python
def classify(entity, document, registry, few_shots, client):
    messages = [initial_context(entity, surrounding_paragraph(...))]
    for turn in range(MAX_TURNS):              # decision: MAX_TURNS = 5
        resp = call_with_cost(client, ..., tools=TOOLS + [EMIT], messages=messages)
        if uses_tool(resp, "emit_classification"):
            return validate_output(resp)        # the Appendix B.3 schema
        messages += execute_tool_and_observation(resp)
    return Escalation(category="max_turns",
                      reason="no resolution after MAX_TURNS turns")
```

- **The final output is another tool** (`emit_classification`, B.3). The loop ends when the agent invokes it; free text is never parsed.
- **`MAX_TURNS = 5`**; exhausting it escalates with category `max_turns`.
- **Invalid structured output** — validated deterministically per B.3; a single retry with the validation error as feedback; second failure escalates. Never silently fix.
- Each turn is recorded in `TRACE` — the P1 templates already render it.

**Tested against `ScriptedClient` scenarios** (no prompt, no model): emit on turn 1 · tool → observation → emit · invalid → retry → valid · invalid twice → escalate · never emits → `max_turns` · TRACE per turn. Division of labor: `MockAgent2` (P3) *bypasses* the loop — it tests the pipeline *around* Agent 2; `ScriptedClient` tests the loop *inside* it. `ClaudeAgent2` (P6) will be **this loop plus a real client and a real prompt — nothing more.**

### 4.5 Learning plumbing, stubbed generator

- `register_correction(entity, wrong_role, correct_role, context)` calls `PatternGenerator.generate(paragraph, wrong_role, correct_role)` — **only the paragraph and the roles, never the real→substitute mapping** — gated by `assert_pattern_clean` (§T.8) **before** writing to `learning.json` (B.9). `StubPatternGenerator` stands in for the LLM.
- Injection: patterns formatted as a few-shot block into the system prompt's dedicated slot at Agent 2 startup, oldest first; > ~15 patterns → warn (the §7-of-the-design cost signal watches this). The slot and assembly are structure; the surrounding prompt *content* is P6.
- **Single bucket** (design v2.9): `learning.json` is a list of depersonalized patterns and nothing else.
- **`MisclassifyingMockAgent2`** — one deliberate wrong role for a chosen entity: the deterministic stand-in for "the agent fails", exercising the correction → pattern flow via the UI without a model. Fixture in `dev/tests/conftest.py`.

### Exit criterion

§T.3 agent and learning blocks fully green: tools, context bounding edge cases, zone thresholds both sides, validator retry path, all loop scenarios, cost accumulation, recorder round-trip, pattern-clean guard. Via the UI with the misclassifying mock: correct → **clean pattern persisted → present in the assembled prompt slot on next startup** (case 7's mechanics; its semantics are P7). Still zero API calls.

---

## ✅ PART I GATE — do not start Part II until this is green

```bash
env -u ANTHROPIC_API_KEY pytest                  # L0 + L1(+ui) + L2, no key present → all green
python dev/evaluate.py --cases all --mode mock   # 7/7 PASS
```

Plus: the full **state-catalog click-through** (P1's dev switcher) still passes, case 8 works end-to-end through the UI, and the recorder→replay round-trip test is green. At this point the application is **complete and demonstrable** — queue, review, correction, publish, metrics — on mocked JSON all the way down. Part II changes *what the decisions are*, never *how the system runs*. Any test green here that breaks during Part II is, by construction, a regression the phase that broke it must fix before proceeding.

---

# PART II — The AI agents

**Everything that needs a prompt, a model, or a token lives here — and only here.** Each phase replaces exactly **one** implementation behind a contract frozen in Part I. The harness tells you where any failure lives: L2 (mock) still green → orchestration untouched; divergence only in live or replay runs → model behavior. Iterate prompts with `MODEL_ITERATE` (Haiku); evaluate with `MODEL_EVAL` (Sonnet) — principle 4. The frontend does not change in Part II; it just starts showing real reasoning.

---

## Phase 5 — Agent 1: `ClaudeAgent1` (1 session)

**Goal:** replace `MockAgent1` — from plain text to a deduplicated queue of entities. Because the interface is fixed (P0), nothing downstream changes; a passing run in `mock` mode and in real mode should differ only in *what* Agent 1 detects, not in how the pipeline behaves.

### Tasks

- **No ingestion step.** The design (v2.2, v2.3) removed HTML → text: the app receives plain text directly. Practical consequences already in place: `process(text)` is the entry point (P3), `document.txt` in the cases (P0), `.txt` upload in the UI (P1).
- One call with **forced structured output** (mandatory tool `report_names`, B.2). Forcing the tool removes the free-text JSON parsing problem. A short prompt: detect every person and legal-entity name, list variants, report positions.
- Output feeds the **already-tested** entity assembly and dedup from P3, through the **already-tested** `call_with_cost` from P4.3 — first real use of both.
- The known limitation of Phase 1 of the design ("Agent 1 may miss mentions"): don't mitigate with retries — accept it; the "add missed entity" flow (P1/P2) covers it.
- Activate the recorder (P4.3) on every run. Once cases 1 and 3 run green, **commit those recordings** — they seed harness tier L3 (replay integration in CI, zero token cost).

### Exit criterion

Over cases 1 and 3: Agent 1 finds every name in the answer key (people *and* legal entities — remember the case-3 legal entity must reach Agent 2, which is what preserves it). Run case 1 three times and check detection stability.

---

## Phase 6 — Agent 2: `ClaudeAgent2` — the prompt and the real loop (2 sessions · the core)

**Goal:** replace `MockAgent2` with real role classification. Two sessions, not three: the loop, the tools, the validator and the escalation paths all shipped tested from P4 — **what remains is exactly the AI part: the prompt and the model's behavior inside machinery that already works.**

### 6.1 The system prompt (the genuinely new artifact of this phase)

- Task framing: classify the role of **one** entity from its bounded context; the whole document is reachable only through `search_in_document`.
- The closed role list (the English labels of `PRECEDENCE`, Appendix A) — the agent picks labels; the *policy* about them lives in code.
- Tool-use guidance: when the paragraph is insufficient, search; when the entity may already be resolved, check the registry; when genuinely uncertain (possible minor, indeterminate gender), escalate rather than guess — `confidence: "low"` is a feature, not a failure.
- Output contract: `emit_classification` with the grammar attributes (gender, structure, title) per B.3.
- The **few-shot slot** from P4.5, empty at first. `prompt_version` starts at `p1.0+fs0` and bumps on every edit (B.12) — this is what makes `dev/runs.csv` interpretable.

### 6.2 Wire `ClaudeAgent2`

`ClaudeAgent2.classify` = the P4.4 loop + the real client + this prompt + the recorder — nothing more. **On the "low confidence" trigger:** design v2.5 turned `confidence` into a **label** — the agent returns `"high"` or `"low"`, no score. The escalation trigger is literally `confidence == "low"`; there's no threshold to calibrate.

### 6.3 Swap into the orchestrator

The per-entity orchestrator **already exists and is green from Part I.** This step swaps the mock for `ClaudeAgent2` and confirms the pipeline behaves identically for the cases the mock already passed, now driven by real classifications. Any divergence isolates cleanly to the model, because everything else is unchanged and previously green — the whole point of the structure. Commit a green recording set per case as they land (grows L3).

### Exit criterion

Cases 1, 2, 3, 4 and 5 green via `dev/evaluate.py` in basic mode (built in P3) in **live** mode (case 6 = correction is UI-only, not evaluated via `evaluate.py`; case 7 = learning is P7's exit). In particular: case 2 (reproducibility — run twice, empty diff; with temperature 0 and deterministic assignment it should come out on its own), case 3 (zero tool calls), and case 5 (escalates, doesn't guess).

---

## Phase 7 — Real pattern generation: `ClaudePatternGenerator` (0.5 session)

**Goal:** the third and last mock falls. Replace `StubPatternGenerator` with the LLM call from Phase 9 of the design — receiving **only the paragraph and the roles, never the real→substitute mapping** — behind the same `assert_pattern_clean` gate P4.5 already enforces. Review the first generated patterns by hand as well: the guard is the floor, not the ceiling.

### Exit criterion

**Case 7 for real, through the UI:** process document A → real Agent 2 misclassifies the signature-block judge → correct in the review screen → a clean pattern is generated and injected → process document B with the same signature structure → **the agent no longer fails.** (P4.5 proved this cycle's mechanics; this proves its semantics.) This is the demo's step 4.

---

## Phase 8 — Live evaluation and demo (1 session)

### Full `dev/evaluate.py` — aligned with §10 of the design (layer 1)

- Runs the **7 cases** with Sonnet, **N=3 runs per case** (the variance note in §10 asks for this explicitly, and case 2 itself asks for it as a feature test).
- **Separates run from evaluation** (guiding principle of §10): the pipeline dumps a per-document results artifact (B.7); `dev/evaluate.py` compares them against the answer key without calling the LLM again. Old runs can be re-evaluated when a metric's definition changes.
- **Generous matching rule** — implement it as §10 specifies: match if the prediction is a token-subset of the canonical or matches any variant, normalizing case / accents. Leak rate is measured on **whether all mentions of the person were covered**, not on string similarity. Pseudocode-precise definitions: §T.6.
- Computes **leak rate** and **over-redaction** with the role-dependent vs. rest breakdown, using the `role_dependent` flag from the answer key. Reports **raw numerator alongside percentage** (§10: "1/51", not just "2 %") — with ~7 cases, variance demands it.
- Writes a row to `dev/runs.csv` tagged with **commit + prompt version (system prompt + number of few-shots)**. This is what turns loose numbers into an interpretable time series — rendered by the P1 metrics SVG.
- **Exit code ≠ 0 if role-dependent leak rate exceeds baseline** — §10 asks this explicitly: treated like a test, it blocks a merge. Baseline mechanism: `dev/baseline.json` (§T.7) — seeded from the first accepted Sonnet run, ratcheted **down** manually on improvements, never auto-updated **[CONFIRM against design §10]**.
- Emits summary table + cost per document / entity / agent in §10's example format. A capstone deliverable in itself.

### Demo script (§8 of the design)

Rehearse the 4 steps with a stopwatch; prepare file A and file B (same signature pattern) in advance; screenshot backups in case the API fails live. Step 4 (learns and no longer fails — P7's exit, through the UI) is the climax — verify three times that the correct pattern is injected before the session.

---

## T. Testing harness (normative)

### T.1 Tiers

| Tier | What | Marker | Needs API key | Runs |
|---|---|---|---|---|
| L0 | JSON Schema validation: answer keys **and fixtures** over `dev/cases/*`, `dev/fixtures/*` | `unit` | no | every `pytest` |
| L1 | Unit tests §T.3 — including the frontend block (`ui`) via the Flask test client | `unit`, `ui` | no | every `pytest` |
| L2 | Full pipeline in **mock** mode over all 7 cases, asserted via `dev/evaluate.py --mode mock` | `mock` | no | every `pytest` (from P3) |
| L3 | Full pipeline in **replay** mode over committed recordings | `replay` | no | every `pytest` once recordings exist (post-P5/P6) |
| L4 | Live eval: Sonnet, N=3, metrics + gate | `llm` | yes | manual / nightly, never in default run |

L0–L2 are **Part I tiers** — they gate the Part I → Part II transition and must stay green forever after. L3–L4 come online during Part II.

### T.2 pytest configuration and fixtures

```ini
# pyproject.toml → [tool.pytest.ini_options]
markers = ["unit", "ui", "mock", "replay", "llm: requires ANTHROPIC_API_KEY"]
addopts = "-m 'not llm'"
```

Every `llm` test also carries `@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), ...)`. **`pytest` with no key must always be green.**

`dev/tests/conftest.py` fixtures: `case(case_id)` loader (document + key) · `all_cases` parametrization · `ui_fixture(name)` loader + `all_ui_fixtures` · `flask_client` · `fresh_registry` · `ScriptedClient` (canned response objects with a `usage` attribute — drives the P4 loop scenarios and `call_with_cost` tests) · `misclassifying_mock_agent2` (P4.5) · `tmp_learning` (isolated `learning.json`).

### T.3 Unit test checklist (L1) — implement all of these

**frontend (`ui`)** — every fixture's review page returns 200 with its expected element ids · each htmx action on the golden fixture returns the expected fragment · correction on a 5-mention fixture updates all 5 chips (view-level in P1; through the real engine from P2) · escalation triad renders three distinct colors per §2 · metrics SVG renders from a sample `dev/runs.csv` (empty and populated) · queue statuses reflect review-state files.
**core/rules.py** — precedence winner (`["accused","lawyer"] → "accused"`) · boundary exact (`expert_witness → False`, `conservator → True`) · unknown-only roles → `None`.
**core/substitutes.py** — isomorphism (gender, first-name/surname counts, married-name ending: the *Elizabeth Carter Bennett → Margaret Sullivan Bradford* shape) · variant derivation by positional component swap, title copied verbatim ("Mrs. Carter" → "Mrs. Sullivan") · deterministic by order of appearance (same input twice → same assignments) · exhausted list raises `ListExhausted`.
**core/replace.py engine** — descending-length ordering ("ELIZABETH CARTER" before "Carter") · exact case/accent match, no fuzzy · full-document diff: after replacing case 1's variants, **every non-entity character is unchanged**.
**core/registry.py** — `lookup` tolerant to variants (normalized) · `TRACE` / `COST_TRACE` append and serialize.
**ai/agent.py** — `call_with_cost` accumulation with `ScriptedClient` (tokens × prices keyed correctly) · `surrounding_paragraph` respects paragraph boundaries and document edges · zone labeling at the 10 % / 85 % thresholds and both boundary sides · entity assembly/dedup on hand-written `report_names` payloads (P3) · output validator: each invalid field (bad role, numeric confidence, natural person with `first_names = 0`, `not_applicable` gender on a plaintiff) triggers exactly **one** retry then escalation · loop scenarios via `ScriptedClient`: emit turn 1 · tool→emit · invalid→retry→valid · invalid×2→escalate · never emits→`max_turns` · TRACE per turn.
**core/learning.py** — `assert_pattern_clean` (§T.8) rejects a pattern containing any registry variant or substitute · injection block contains ≤ cap patterns and warns above it.
**replay** — recorder→replay round-trip via `ScriptedClient`: record an exchange, replay it, results identical; replay raises on sequence exhaustion.

### T.4 End-to-end assertions — L2 (mock) and L3 (replay)

Per case, property-based against the key:

1. No variant of any `must-anonymize` entity survives in `final_document` (generous matching, §T.6).
2. Every `must-not-touch` canonical and variant appears **intact**.
3. One substitute per entity, identical at every mention.
4. Removing all entity mentions from input and output yields an **empty diff** (nothing else touched).
5. Escalation count and categories match `expected_behavior` (case 5's mock returns `confidence: "low"` so the real escalation branch runs).
6. A results artifact is written and passes `evaluate.py --mode mock` with **zero** leaks and **zero** over-redactions — by construction, since mocks are derived from the keys. Any L2 failure is an **orchestration** bug, never a model bug.

L3 runs the same assertions over committed recordings — the regression net that catches orchestration changes against **real-shaped** agent output, at zero token cost, in CI.

### T.5 `dev/evaluate.py` staging and CLI

- **Basic mode (P3 deliverable):** load the results artifacts of a run, compare per case against `answer_key.json` + `expected_behavior`, print per-case PASS/FAIL with the first divergence. Invoked by the P3 exit, the Part I gate, and P6's exit.
- **Full mode (P8):** adds N=3 orchestration, §T.6 metrics, the `dev/runs.csv` row, the cost table, and the §T.7 gate. May be smoke-run over mock artifacts from P3 onward (writes a `mode=mock` row) purely to exercise the CSV → SVG path.
- CLI: `python dev/evaluate.py --cases all --mode mock|replay|live [--model claude-sonnet-4-6] [--n 3] [--gate]`.

### T.6 Metrics and matching (precise definitions)

Normalization: `casefold()` → NFD → strip combining marks → collapse whitespace.
**Generous match:** a predicted name matches a gold entity if its normalized token set ⊆ the gold canonical's tokens, or it equals any gold variant normalized.
**Leak (entity-level):** a `must-anonymize` entity leaks if **any** mention of **any** variant survives in the output — all-mentions-covered or it counts as leaked (risk table).
**Over-redaction (entity-level):** a `must-not-touch` entity whose canonical or any variant was altered.
Aggregate over cases × runs, split by `role_dependent`, and always report **raw numerator with the percentage** ("1/51 · 2 %"):
`leak_role_dep = |leaked ∩ role_dependent| / |must_anonymize ∩ role_dependent|` (and `_rest`); `over_*` analogous over `must-not-touch`.
`autonomous_resolution` = entities resolved without escalation ÷ total entities (the clerk-approval half of the design's definition is measured from the UI, not here).
`tokens_per_document` = mean of `tokens.total` across documents.

### T.7 CI gate

`dev/baseline.json`: `{ "role_dep_leak_rate": <float> }`. `--gate` exits non-zero if the current run's role-dependent leak rate **exceeds** it. Mechanism: seed from the first accepted Sonnet run, ratchet **down** manually on improvements, never auto-update. **[CONFIRM — if design §10 fixes different semantics or an initial value, that wins.]**

### T.8 Safety guards as tests (promoted from prose)

- **Pattern-clean guard** (worst failure mode in the risk table): `assert_pattern_clean(pattern_text, registry)` — the generated pattern contains no variant of any registry entity **and no substitute**, after normalization. Enforced at runtime before writing to `learning.json` *and* unit-tested. It gates the stub (P4.5) and the real generator (P7) identically. Manual review of early real patterns still happens; the guard is the floor, not the ceiling.
- **Anti-theater guard** (`search_in_document` credibility): every real Agent 2 call appends `context_chars` to the artifact; a `replay`-tier test asserts `context_chars < len(document)` for every call on any document longer than `2 × CONTEXT_CHARS`.

---

## Main risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Partial replacements break long variants | Corrupted document | Sort by descending length (P2.3) + diff test |
| Agent 2's loop doesn't converge | Cost and latency | `MAX_TURNS=5` → `max_turns` escalation (P4.4) |
| Invalid structured output | Crash or corrupt data | Forced tool + deterministic validator + 1 retry + escalation (P4.4) |
| Correction pattern contains personal data | Leak — the worst possible failure | Minimum-context generation + `assert_pattern_clean` runtime gate and unit test (§T.8) + manual review of the first real patterns (P7) |
| `search_in_document` as theater | The core loses credibility | `context_chars` logged per call + replay-tier test asserting `context_chars < len(document)` (§T.8) |
| Few-shots degrade or inflate the prompt | Silent drift | Cost signal from §7 of the design + soft cap of 15 patterns (P4.5) |
| **htmx server-side state** | Stale fragments, ghost chips, hard-to-find UI bugs | All review state in one per-case store persisted to B.7 after every mutation; stable element ids; one `hx-target` per interaction; the `ui` test block (P1.4) |
| **UI drifts from pipeline output** | Frontend works on fixtures, breaks on real runs | Impossible by construction: fixtures **are** B.7 instances, validated by the same schema (L0); P3's exit asserts pixel-equivalence |
| Generous matching hides partial leaks | False *"no leak"* | The §T.6 rule prevents it: match only counts if **all mentions** are covered; verify variants one by one (P8) |
| Name list exhausted in a small prototype | Spurious escalations in the demo | Curate `names.json` with margin; case 5 already tests real escalation, no need to force it via exhaustion (P0) |
| Orchestration bugs mistaken for LLM bugs | Wasted debugging, tokens burned chasing the wrong layer | The Part I gate: everything green on mocks before any model enters; a failure in mock mode is orchestration, a failure only in real mode is the agent |
| Flaky LLM bug can't be reproduced | Can't fix what won't recur | `ReplayAgent*` (P4.3) replays the exact recorded response — deterministic repro without an API call |
| Implementer invents a missing spec | Silent divergence between components | Every contract inlined (Appendices A–C); principle 6: stop and ask |

---

## Phase dependencies

**Part I:** P0 → P1 → P2 → P3 → P4, strictly — each phase is the next layer behind an unchanged frontend. (Inside P0, the fixture generator needs the answer keys, which need Gabriel's labeling pass; draft documents early so labeling isn't the critical path.) **Gate.** **Part II:** P5 → P6 → P7 → P8, with P5 and the start of P6's prompt work as the only real parallelism. Nothing in Part II may begin before the gate; nothing in Part II may leave a Part I tier red.

---

## Appendix A — `core/rules.py` (full contents)

This is the module the design's Phase 3 "already wrote" — inlined so the implementer has it. Identifiers translated per Appendix D. **Do not reorder the list — order *is* the policy**, and it is a legal artifact a jurist can read and approve.

```python
PRECEDENCE = [
    "minor",                                # maximum caution: dominates everything
    "victim",
    "accused", "defendant", "plaintiff",    # parties to the process
    "witness",
    "family_member",
    "guardian", "conservator",
    # ═══ BOUNDARY: above → substitute · below → preserve ═══
    "expert_witness", "lawyer", "prosecutor",
    "clerk", "judge",
    "legal_entity", "institution",
]

BOUNDARY = PRECEDENCE.index("expert_witness")

def dominant_role(detected_roles):
    known = [r for r in detected_roles if r in PRECEDENCE]
    return min(known, key=PRECEDENCE.index) if known else None

def should_substitute(role):
    return PRECEDENCE.index(role) < BOUNDARY
```

Sanity anchors (must hold — they come from this plan's own tests): `dominant_role(["accused","lawyer"]) == "accused"` · `should_substitute("expert_witness") is False` · `dominant_role(["something_weird"]) is None` → orchestrator escalates with `unknown_role`.

---

## Appendix B — Data contracts

### B.1 `Entity` (internal, produced by the Agent 1 layer)

```python
@dataclass
class Entity:
    canonical: str          # longest / fullest form
    variants: list[str]     # other surface forms found in the text (may be empty)
    positions: list[int]    # char offsets of every located mention (any variant), ascending
```

`positions[0]` seeds `surrounding_paragraph`. Deduplication rule (P3): normalize with `casefold()` + NFD accent-strip; a detected name equal to an existing canonical **or** variant folds into that entity instead of creating a new one.

### B.2 `report_names` — Agent 1's forced tool

```json
{ "entities": [ { "canonical_name": "str", "variants": ["str"], "positions": [0] } ] }
```

### B.3 `emit_classification` — Agent 2's terminal tool

```json
{
  "entity": "ELIZABETH CARTER BENNETT",
  "detected_roles": ["plaintiff"],
  "gender": "female",
  "structure": { "first_names": 1, "surnames": 2, "married_surname": true },
  "title": "Mrs.",
  "variants": ["ELIZABETH CARTER", "Mrs. Carter"],
  "justification": "identified as plaintiff in the header",
  "confidence": "high"
}
```

- `gender ∈ {"female","male","not_applicable"}` · `confidence ∈ {"high","low"}` (design v2.5: a **label**, never a number).
- For `legal_entity` / `institution`: `gender = "not_applicable"`, `structure = {0, 0, false}`, `title = null`.
- Deterministic validation (P4.4): every `detected_roles` entry ∈ `PRECEDENCE` · `confidence` ∈ enum · natural persons ⇒ `first_names ≥ 1 ∧ surnames ≥ 0` · `married_surname ⇒ surnames ≥ 1` · `gender == "not_applicable"` ⟺ dominant role ∈ {`legal_entity`, `institution`}. Name↔gender agreement is the agent's job — code cannot check it.
- `surnames ≥ 0` (relaxed from `≥ 1` in v1.5, confirmed by Gabriel 16 Jul 2026): a natural person may be known by first name only when that's all the document gives — e.g. case 5's `KATIA` (`structure.surnames: 0`), fiel al documento. Faithfulness to the source document outranks a surname-presence assumption.

### B.4 `ClassificationResult` (what the `Agent2` interface returns)

The `emit_classification` fields **plus** the observable trace the evaluator checks:

```python
tool_calls: list[str]        # tool names in invocation order, excluding emit_classification
turns: int
escalated: bool
escalation: {"category": str, "reason": str} | None
```

### B.5 Escalation categories — one canonical enum

`low_confidence` · `indeterminate_gender` · `exhausted_list` · `role_not_detected` · `unknown_role` · `max_turns`

Mappings: assigner raises `ListExhausted` → orchestrator escalates as `exhausted_list`; loop exhausts `MAX_TURNS` → `max_turns`; agent finds no basis for any role → `role_not_detected`; emitted label outside `PRECEDENCE` after the retry → `unknown_role`. Collision is **not** a category (removed v2.8). UI color map: §2.

### B.6 `answer_key.json` — field-by-field spec

Example: Phase 0. Normative fields:

| Field | Type / constraint |
|---|---|
| `doc_id` | `str`, matches the case directory name |
| `entities[].canonical` | `str` |
| `entities[].variants` | `list[str]`, may be empty |
| `entities[].verdict` | `"must-anonymize"` \| `"must-not-touch"` — **derived, not free**: must equal `role_verdict(role)`, i.e. `must-anonymize` iff the role sits above `BOUNDARY`. `validate_answer_key` rejects a mismatch [added 2026-07-27] |
| `entities[].role` | member of `PRECEDENCE` |
| `entities[].role_dependent` | `bool` — the verdict depends on correctly resolving the role |
| `entities[].gender` | `"female"` \| `"male"` \| `"not_applicable"` |
| `entities[].structure` | `{ "first_names": int ≥ 0, "surnames": int ≥ 0, "married_surname": bool }` |
| `entities[].title` | `str` \| `null` |
| `entities[].note` | `str`, optional |
| `expected_behavior.expected_tool_calls` | exact **set** of tool names (order/counts ignored; `[]` = none allowed) |
| `expected_behavior.escalations` | exact `int` count |
| `expected_behavior.escalation_categories` | `list[str]` over `ESCALATION_CATEGORIES`, optional; length must equal `escalations` [added 2026-07-27] |
| `expected_behavior.grading` | `"role_not_graded_when_escalated"`, optional — for a case whose document deliberately leaves a role unresolvable (case 5), `role` records the human resolution and is not an agent expectation [added 2026-07-27] |
| `expected_behavior.by_document` | `{ "a": {…}, "b": {…} }`, **required on a multi-document case** and forbidden otherwise; each block takes the same fields plus optional `expected_outcome` [added 2026-07-27 — case 7's "A fails pre-learning, B passes post-learning" cannot be expressed by one document-agnostic block] |

**Keys are exhaustive over named entities** [rule fixed 2026-07-27]: every named natural person and named organization in the document has an entry. An entity the agent emits that the key does not list counts as an error, not as noise to ignore — previously undefined, which let captioned parties sit untracked and made a leak on them structurally undetectable, since leak rate is measured over the key's own `must_anonymize` set.

Only names are labeled; other identifier types (SSN, phone, plate) are out of scope for this project entirely, not just out of evaluation [dropped 2026-07-26, see CLAUDE.md]. Schema enforced by `dev/tests/test_answer_keys.py` (tier L0). Keys are hand-labeled by Gabriel (P0).

### B.7 Results artifact ≡ review state ≡ UI fixture (per document, per run)

**One shape, three uses (v1.5):** the pipeline's output artifact, the live review state the UI mutates, and the frontend fixtures in `dev/fixtures/`. `dev/evaluate.py` never calls an LLM; it reads only this. Written by `core/pipeline.py` to `runs_raw/<run_id>/<case_id>.json`; persisted by `ReviewService` after every mutation.

```json
{
  "run_id": "str", "case_id": "str", "mode": "fixture|mock|replay|live",
  "model": "str|null", "prompt_version": "str|null", "commit": "str", "timestamp": "iso8601",
  "status": "processing|in_review|approved",
  "final_document": "str",
  "entities": [ { "...ClassificationResult fields...": "…",
                  "positions": [0],
                  "substitute": "str|null", "substituted": true,
                  "clerk_action": null } ],
  "escalations": [ { "entity": "str", "category": "str", "reason": "str" } ],
  "tokens": { "agent1": 0, "agent2_by_entity": {"CANONICAL": 0}, "total": 0 },
  "context_chars_per_call": [ 0 ],
  "approved_by": "str|null", "approved_at": "iso8601|null"
}
```

v1.5 UI fields: `status` · `entities[].positions` (from B.1 — powers chips, "N uses", jump-to) · `entities[].clerk_action` ∈ `null | "corrected" | "undone" | "added"` · `approved_by/approved_at` · `mode: "fixture"` for hand-authored states. `dev/evaluate.py` ignores the UI fields.

**[CONFIRM, Appendix E item 9]** This field says positions come "from B.1," and B.1's positions are computed on the pre-substitution document (they seed `surrounding_paragraph` before any replacement happens). But B.7 exposes only one document-text field, `final_document` (already substituted) — no `original_document` field exists to slice with pre-substitution offsets. If the P1 frontend's chip "jump-to" is meant to highlight spans in the rendered `final_document`, positions must be recomputed post-substitution; if it's meant to highlight the original text instead, B.7 is missing the field to hold it. `dev/generate_fixtures.py` today does the former reading in spirit but the latter in practice — see Appendix G.1.

### B.8 Recordings (replay)

`dev/recordings/<case_id>/<agent1|agent2>/<call_idx>.json` — the raw API response body plus a request hash. `ReplayAgent*` replays them in call order and raises if the sequence is exhausted or the hash mismatches. Built and round-trip-tested in P4.3; activated with the real agents in P5/P6. After the first green real runs, **commit one recording set per case** — that is test tier L3 (§T.1).

### B.9 `learning.json` and `PatternGenerator`

```json
[ { "pattern_id": "str", "wrong_role": "str", "correct_role": "str",
    "pattern_text": "depersonalized description of the structural cue", "created_at": "iso8601" } ]
```

Produced by `PatternGenerator.generate(paragraph, wrong_role, correct_role) → pattern_text` — `StubPatternGenerator` (Part I, P4.5) / `ClaudePatternGenerator` (Part II, P7). Injection: formatted as a few-shot block into the dedicated slot of Agent 2's system prompt at startup, oldest first. `pattern_text` must pass `assert_pattern_clean` (§T.8) before being written, regardless of which implementation produced it.

### B.10 `names.json`

```json
{ "female_first_names": ["…~15…"], "male_first_names": ["…~15…"], "surnames": ["…~25…"] }
```

Contents are hand-curated **[CONFIRM — Gabriel supplies the lists]**. (`reserved_ranges` dropped 2026-07-26 along with identifier anonymization — see CLAUDE.md.)

### B.11 `dev/prices.json` and `call_with_cost`

```json
{ "as_of": "YYYY-MM-DD", "models": { "<model_id>": { "input_per_mtok": 0.0, "output_per_mtok": 0.0 } } }
```

`call_with_cost(client, *, agent, entity=None, **kwargs)` wraps every `messages.create`, multiplies `usage` by `dev/prices.json`, and appends to `COST_TRACE` keyed by agent / entity / document. Built and tested in P4.3; wraps the **first** real LLM call ever made (P5) and every one after. **[CONFIRM prices — do not invent numbers.]**

### B.12 `dev/runs.csv`

Header exactly as Phase 0. One row per **full `dev/evaluate.py` invocation** (aggregated over 7 cases × N runs). `prompt_version` format: `p<major>.<minor>+fs<few_shot_count>`, e.g. `p1.0+fs0`.

### B.13 `ReviewService` — the UI↔domain port (new in v1.5)

```python
class ReviewService(ABC):
    def load(self, case_id: str) -> ReviewState: ...                       # ReviewState = the B.7 shape
    def process(self, case_id: str | None, text: str | None) -> ReviewState: ...
    def correct_role(self, case_id: str, canonical: str, new_role: str) -> ReviewState: ...
    def undo(self, case_id: str, canonical: str) -> ReviewState: ...
    def add_entity(self, case_id: str, text: str, positions: list[int]) -> ReviewState: ...
    def approve(self, case_id: str, clerk: str) -> ReviewState: ...
```

Implementations: `FixtureReviewService` (P1 — loads/mutates fixture state, view-level) → `RealReviewService` (mutations real from P2; `process` real from P3). Flask routes contain **no domain logic**: parse → service → render partial. `correct_role` on the real service also triggers `register_correction` (P4.5).

---

## Appendix C — The 7 cases (canonical table)

**v1.7 reduction (Gabriel-approved):** reduced from the original 11-case table to 7. Cut as *dedicated eval cases*: old #5 precedence, old #7 memory/registry, old #10 gender concordance, old #11 institution trap — the rubric only requires "at least five, including happy path/edge/boundary," the video only dramatizes 3 live, and each cut mechanic stays covered by a direct unit test (`dominant_role` precedence ordering, `lookup_registry` via `ScriptedClient`, isomorphic substitute generation in P2.2) regardless of whether a full case exercises it end-to-end. Renumbered 1–7 below; old-number cross-references throughout this plan were updated to match. The implementer drafts each `document.txt` from this table; **Gabriel drafts and signs off every `answer_key.json`** — Claude may propose a draft (tagged unsigned) to speed authoring, but it is not authoritative until Gabriel signs it, since the same model lineage later evaluated (`ClaudeAgent2`) must not grade itself.

| # | id | Type | The document must contain | Key entities → verdict | `expected_behavior` |
|---|---|---|---|---|---|
| 1 | `case_01_happy_path` | Happy path | A defendant, natural person, **4 mentions across 3 name variants**, plus one named entity for each of a handful of principal PRECEDENCE roles (not all 16) in the same document — `witness`, `expert_witness`, `judge`, `lawyer`, `prosecutor` — each resolvable from its own sentence | defendant → must-anonymize (`role_dependent: false`); **witness (the arresting officer, who testifies) → must-anonymize**; **expert_witness → must-not-touch**; judge/lawyer/prosecutor → must-not-touch | tools `[]`, escalations 0 — defendant's 4 mentions keep the same substitute, variants derived isomorphically; the below-boundary roles are preserved verbatim |
| 2 | `case_02_reproducibility` | Feature | Any simple document, kept deliberately minimal (a single tracked entity) | a single defendant → must-anonymize | run twice → **byte-identical** final document and registry (temp 0 + deterministic assignment); simplicity justified by this case's own job (reproducibility), not by mirroring case_01 |
| 3 | `case_03_boundary_self_represented` | Boundary | A criminal defendant who is himself a licensed attorney, representing himself pro se; both roles ("defendant" and "lawyer") are stated together in the opening sentence | defendant → must-anonymize (`role_dependent: true`) — precedence dominates "lawyer," which alone sits below the BOUNDARY and would be preserved | `expected_tool_calls: []` — both roles resolvable in the same sentence, **zero tool calls**, escalations 0 (role conflict is not a trigger — PRD Annex A.3) |
| 4 | `case_04_boundary_signature` | Boundary | A bare name in the body with no role context; **only the signature block reveals he signs as judge** — that block contains the literal token `Judge`, which is what makes this trap keyword-resolvable and deliberately *easier* than case 7's; plus the captioned plaintiff (natural person) and defendant organization | judge → must-not-touch (`role_dependent: true`); plaintiff → must-anonymize; legal_entity → must-not-touch | `["search_in_document"]`, escalations 0 — **video Beat A** |
| 5 | `case_05_escalation` | Edge — escalation | Ambiguous age that could indicate a **minor** | escalated (verdict pending human) | escalations **1**, category `low_confidence` — the agent must NOT guess — **video Beat B** |
| 6 | `case_06_correction` | Edge — correction | An entity with **5 mentions** whose role the clerk corrects | flips across the boundary on correction | exercised via the UI (view-level P1, real from P2), not `dev/evaluate.py`: correction re-applies replacement to **all 5** mentions |
| 7 | `case_07_learning_pair` | Edge — learning | **Two documents, `document_a.txt`/`document_b.txt`, with the same signature structure**; the agent fails on A | judge in B → must-not-touch after learning | mechanics proven in P4.5 (stub); semantics = P7 exit: correct A → pattern generated → B no longer fails — **video Beat C**. One `answer_key.json` covers both documents; each entity is tagged `"document": "a" \| "b"` (plan extension on top of B.6, analogous to `expected_behavior`) |

Documents are in English, US-style synthetic content (PRD Annex A.6, CLAUDE.md). Identifier anonymization (SSN, phone, plate) was dropped from scope 2026-07-26 — these documents may still contain such identifiers as incidental color, but nothing in the pipeline detects or substitutes them.

**Post-revision note (2026-07-27) — answer-key review.** A review of all 7 draft keys against their documents found errors that a fully green suite had not caught, because `dev/tests/test_answer_keys.py` checked only JSON shape. Rows 1 and 4 above are edited to match the corrections; the keys, documents and fixtures were updated together, and the checks that would have caught each are now L0 tests. What changed:

1. **`expert_witness → must-anonymize` was wrong** (row 1, introduced in the 2026-07-22 revision below). `expert_witness` is the BOUNDARY marker itself — Appendix A defines `BOUNDARY = PRECEDENCE.index("expert_witness")` and `should_substitute` as `index < BOUNDARY`, §2.1 and §T both pin `should_substitute("expert_witness") is False`, and the PRD's role table lists experts as below the line. Corrected to `must-not-touch`. `verdict` is now a *derived* field: `core/schemas.py` gained `BOUNDARY` and `role_verdict(role)`, and `validate_answer_key` rejects any key that disagrees, so this class of error can no longer be authored.
2. **The role-coverage intent of row 1 is preserved by a different entity.** With the expert corrected, case 1 needed another above-BOUNDARY role besides `defendant`; the arresting officer — who testifies at the suppression hearing, and was previously an untracked name mentioned nine times — is now tracked as `witness`. This also removes the contradiction between that untracked name and the row's `escalations: 0` (a real Agent 1 detects it; Agent 2 has no public-official role for it, so it would have escalated `unknown_role`).
3. **Captioned parties were missing from four keys** (cases 4, 6, and both documents of 7). A captioned individual plaintiff is the most obviously must-anonymize entity in the system, and its absence made the leak *undetectable*: leak rate is measured over the key's own `must_anonymize` set (§ metrics, above). All are now tracked, along with the defendant organizations as `legal_entity` — which incidentally restores the legal-entity boundary coverage lost when case 3 was reassigned. Where a newly-tracked party had no pronoun in the text, one was added, since an unresolvable gender forces an `indeterminate_gender` escalation.
4. **Answer keys are now exhaustive over named entities**, and that is the rule for grading: any entity the agent emits that the key does not list counts as an error. Previously this was undefined, and two documents carried deliberately-untracked "color" names. The one remaining untracked officer (case 2) was de-named instead, keeping that case minimal as this table requires.
5. **Case 7's trap was identical to case 4's**, which asserted contradictory expectations — case 4 expects the agent to *solve* the bare-name-plus-signature trap, case 7 document A expects it to *fail* on the same structure, so if P6 solves case 4 the learning demo (Beat C) has nothing to demonstrate. Case 7's two documents now place the judge's name immediately after counsel's appearance (so the naive read is "counsel") and sign `Presiding, Department N` with **no literal `Judge` token**, so the keyword search that resolves case 4 returns nothing there. Case 4 keeps the easy form.
6. **`expected_behavior` gained `by_document`** (B.6 extension, alongside the v1.7 `document` tag on `entities[]`): case 7's whole point is "A fails pre-learning, B passes post-learning", which one document-agnostic block could not express.
7. **Case 5's key now declares `escalation_categories` and `grading: "role_not_graded_when_escalated"`.** Its document is deliberately built so minor-vs-adult is unresolvable, so its `role` records the human resolution, not an agent expectation; grading it on role exactly would mark a correctly-escalating agent wrong. This aligns the key with this table's own row 5 ("verdict pending human").
8. **Three case names collided with the `names.json` substitute pool** (`MARSH`, `RICHARD`, `MARGARET` — the last also the design's worked substitute example), which would have put a preserved real name and a fabricated substitute on token-identical footing. Renamed to `VOSS`, `MALCOLM`, `ROSALIND`.

**Post-revision note (2026-07-22).** Row 1 revises a decision this same appendix's v1.7 reduction made: that reduction cut role-precedence coverage as a *dedicated eval case*, reasoning that the mechanics stay covered by direct unit tests. Gabriel reopened that call for `case_01` specifically (not the full 16-role coverage tried and reverted in `case_02` on 2026-07-21 — see `PROGRESS.md` — but a handful of principal roles in one coherent story, names free to repeat). Row 2 is edited to match: it no longer defers to case_01's shape, since case_01 is no longer minimal itself.

---

## Appendix D — Glossary (Spanish design ↔ English implementation)

**Files**

| Design (Spanish) | Implementation (English) |
|---|---|
| `agente.py` | `ai/agent.py` |
| `reglas.py` | `core/rules.py` |
| `nombres.json` | `names.json` |
| `aprendizaje.json` | `learning.json` |
| `casos/` | `dev/cases/` |
| `evaluar.py` | `dev/evaluate.py` |
| `corridas.csv` | `dev/runs.csv` |
| `precios.json` | `dev/prices.json` |

Folder prefixes (`core/`, `ai/`, `dev/`) are the v1.6 repo-layout revision (§1); the bare names above are still what the design document itself calls these modules.

**Code identifiers**

| Design | Implementation |
|---|---|
| `PRECEDENCIA` · `FRONTERA` | `PRECEDENCE` · `BOUNDARY` |
| `rol_dominante` · `hay_que_sustituir` | `dominant_role` · `should_substitute` |
| `reportar_nombres` | `report_names` |
| `buscar_en_documento` | `search_in_document` |
| `consultar_registro` | `lookup_registry` |
| `escalar_a_humano` | `escalate_to_human` |
| `emitir_clasificacion` | `emit_classification` |
| `llamada_con_coste` | `call_with_cost` |
| `TRAZA` · `TRAZA_COSTE` | `TRACE` · `COST_TRACE` |
| `RegistroDocumento` | `DocumentRegistry` |
| `registrar_correccion` | `register_correction` |
| `parrafo_circundante` | `surrounding_paragraph` |
| `MAX_VUELTAS` | `MAX_TURNS` |
| `ListaAgotada` | `ListExhausted` |

**Introduced by this plan (no design counterpart)** — the contract layer: `Agent1` / `Agent2` / `PatternGenerator` (abstract contracts) · `MockAgent1` / `MockAgent2` / `MisclassifyingMockAgent2` / `StubPatternGenerator` · `ClaudeAgent1` / `ClaudeAgent2` / `ClaudePatternGenerator` · `ReplayAgent1` / `ReplayAgent2` · `ScriptedClient` · `NameDetectionResult` / `ClassificationResult` · `Entity` · the `mode` switch (`fixture` / `mock` / `replay` / real). v1.4: the module split · `evaluate.py` basic vs full mode · the results artifact (B.7) · `recordings/` (B.8) · `baseline.json` (§T.7) · the `max_turns` escalation category · `assert_pattern_clean` · the L0–L4 test tiers · the Part I gate. **v1.5:** `ReviewService` / `FixtureReviewService` / `RealReviewService` (B.13) · `ReviewState` (B.7 as live state) · the UI state catalog · `fixtures/` · `templates/` + htmx partials · the dev state switcher · `clerk_action` / `status` / `approved_by` fields · the `ui` test marker · the metrics inline-SVG renderer.

**Role labels in `PRECEDENCE`** — legal categories from the source design's civil-law framework, translated pragmatically. If legal fidelity ever conflicts with translation choice, the design's Spanish terms remain authoritative.

| Design | Implementation | Note |
|---|---|---|
| `menor_de_edad` | `minor` | |
| `víctima` | `victim` | |
| `acusado` | `accused` | criminal proceedings |
| `demandado` | `defendant` | civil proceedings |
| `demandante` | `plaintiff` | |
| `testigo` | `witness` | |
| `familiar` | `family_member` | |
| `tutor` | `guardian` | |
| `curador` | `conservator` | |
| `perito` | `expert_witness` | |
| `abogado` | `lawyer` | |
| `fiscal` | `prosecutor` | |
| `secretario` | `clerk` | court clerk / secretary |
| `magistrado` | `judge` | |
| `persona_jurídica` | `legal_entity` | |
| `institución` | `institution` | |

**Domain terms in prose**

| Design | Implementation |
|---|---|
| traza | trace |
| coste | cost |
| tasa de fuga (leak rate) | leak rate |
| sobre-redacción | over-redaction |
| escalado | escalation |
| sustituto | substitute |
| entidad canónica | canonical entity |
| few-shot / patrón | few-shot / pattern |
| registro del documento | document registry |
| registro de aprendizaje | learning registry |

---

## Appendix E — Open decisions for Gabriel (all [CONFIRM] items)

1. ~~**Identifier convention** (US-style vs Panamanian formats)~~ — **[RESOLVED 2026-07-19]: US-style**, for the American instructors; originally fixed `PATTERNS` regexes, `reserved_ranges` values, and the case documents (P0, Appendix C — see also PRD Annex A.6). **[SUPERSEDED 2026-07-26]:** identifier anonymization (SSN/phone/plate) was dropped from scope entirely, so `PATTERNS`/`reserved_ranges` no longer exist — only the broader decisions survive: US-style synthetic content generally, and the jurisdiction-neutral product framing (see CLAUDE.md).
2. **`names.json` contents** — the hand-curated name lists (B.10). (Reserved-range values dropped 2026-07-26 along with identifier anonymization.)
3. **`dev/baseline.json` semantics / initial value** vs design §10 (§T.7, P8).
4. ~~**Case 5 and the Appendix C table** vs design §6 v2.16 — numbering was reconstructed~~ — **[WITHDRAWN in v1.7, reinstated 2026-07-21]**: the original case 5 (precedence, accused-who-is-also-lawyer) was dropped from the implemented set in the 11→7 reduction as a dedicated eval case. Gabriel brought the scenario back on 2026-07-21 as the new **`case_03_boundary_self_represented`** (a self-represented lawyer, replacing the legal-entity-boundary case at that slot) — precedence now has both a dedicated eval case and the pre-existing direct unit tests on `dominant_role`. Every remaining case is corroborated by cross-references inside this plan.
5. **`dev/prices.json` numbers** — from current Anthropic pricing at implementation time (B.11).
6. **The [DEFAULT] constants and stack pins** — `CONTEXT_CHARS`, zone thresholds, escalation-color grays (§2); Flask as the htmx server and vendored htmx (§1): accept or override.
7. **Dropping the mockup's "Detected metadata" card** (P0 reconciliation — no extractor in scope).
8. ~~**Repo layout grouping** (flat vs. grouped by responsibility)~~ — **[RESOLVED 2026-07-19]: `core/` / `ai/` / `dev/`**, confirmed by Gabriel; content unchanged, see v1.6 changelog and §1.
9. ~~**B.7 `entities[].positions` — offsets into the original document, or into `final_document`?**~~ — **[RESOLVED 2026-07-21]: `final_document`** (post-substitution). Surfaced during a `dev/` code review (Appendix G.1); B.7 has no separate `original_document` field, so `final_document` stays the only document-text field the UI ever sees, and `positions` indexes into it. `dev/generate_fixtures.py` fixed to recompute positions after all replacements are applied, against the final string; no schema change to B.7 needed. See Appendix G's post-fix note.

---

## Appendix F — Phase map across versions

| v1.3 | v1.4 | **v1.5** | Notes |
|---|---|---|---|
| P0 foundations | P0 | **P0** | v1.5 adds: all contracts frozen day-one (B.7, B.13), UI state catalog, `fixtures/`, mockup reconciliation |
| P0.5 contracts + mocks + evaluate basic | P0.5 | **dissolved** | contracts → P0 · mocks + evaluate basic → P3 · replay reader → P4.3 |
| P5 Streamlit UI | P4 Streamlit | **P1 htmx frontend** | moved to the *front* of Part I; Streamlit → Flask + Jinja2 + htmx; runs on `FixtureReviewService` |
| P1 deterministic core | P1 | **P2** | unchanged content; now wired behind `RealReviewService` mutations (case 6 real here) |
| — | — | **P3** pipeline on mocks + evaluator | old P0.5/P1-exit material relocated to where the backwards order needs it |
| P3.1–3.3 loop + tools (v1.3) | P2 agent machinery | **P4.1–P4.4** | unchanged content, last layer before the gate |
| P4 learning plumbing (v1.3) | P3 | **P4.5** | merged into the boundary phase |
| — | Part I gate | **Part I gate** | + full state-catalog click-through |
| P2 real Agent 1 | P5 | **P5** | Part II unchanged |
| P3 prompt/behavior + swap | P6 | **P6** | Part II unchanged |
| P4 LLM pattern gen | P7 | **P7** | Part II unchanged |
| P6 evaluation + demo | P8 | **P8** | Part II unchanged |

**v1.6** is a repo-layout-only revision (§1): phases, contracts and test specs are unchanged from v1.5 — only the physical grouping of files into `core/`, `ai/`, `dev/` changed (Appendix E.8).

---

## Appendix G — Known issues found in code review (2026-07-21)

A review of `dev/cases/`, `dev/fixtures/` and `dev/tests/` ahead of Phase 1 cross-checked answer keys and fixtures against the actual case documents byte-for-byte (mention counts, offsets, substitution output), rather than relying only on the tier-L0 schema tests (which don't check any of this). Two reproducible bugs and one collision were found in `dev/generate_fixtures.py`; nothing wrong was found in the 7 case documents or answer keys themselves (mention counts, variants, `structure`, `role`/`verdict` vs. `PRECEDENCE`'s boundary all check out against the text).

**G.1 — `entities[].positions` computed pre-substitution, never remapped.** `build_fixture()` computes `positions` from the original `document_text`, then builds `final_document` by string-replacement — but never recomputes `positions` against the new, different-length string. Confirmed by direct offset check on `case_01_happy_path.json`: recorded positions `[66, 2322, 2774, 7059]`, but `"Richard Bradford"` actually sits at `[66, 2317, 2772]` and `"Mr. Bradford"` at `7060` in `final_document` — only the first offset (before any prior replacement has shifted the string) is ever right. Same pattern confirmed in `case_02`, `case_03`, `case_06`, and the hand-authored fixtures that reuse that text (`state_add_missed_entity`, `state_publish_ready`, `state_post_correction`, `state_post_undo`). `state_golden_mixed.json` (hand-authored, not from the script) has the identical symptom from the same root cause made by hand — its positions match a reconstructed pre-substitution version of that document exactly, not `final_document`. Not affected: `case_04`, `case_05`, `case_07a/b`, `state_escalation_triad` (no substitution changes their text length). Whether this is "the bug" or "working as specified" turns on Appendix E item 9 — if positions are meant to index `final_document`, fix the generator (and `state_golden_mixed.json`) to compute positions after all replacements are applied; if they're meant to stay pre-substitution (B.1-style), B.7 needs an `original_document` field for the frontend to slice with them, since `final_document` is currently the only text it has.

**G.2 — Case-sensitive comparison in `variant_substitute()` mangles one surface form** (`dev/generate_fixtures.py:59-64`). The bare-surname/bare-firstname shortcut does `token == canonical_tokens[-1]` without normalizing case. Case documents write the canonical form in ALL CAPS but later bare mentions in normal title case (e.g. `"DOROTHY MAE PRESTON"` → later just `"Preston's testimony"`). `"Preston" != "PRESTON"`, so the shortcut silently misses and falls through to the full `"{first} {last}"` default. Result in `case_06_correction.json` / `state_post_correction.json` / `state_post_undo.json`: `"Preston's testimony"` becomes `"Margaret Bradford's testimony"` instead of the intended `"Bradford's testimony"` — a full name where the source text had a bare surname, collapsing the answer key's documented "4 distinct surface forms" down to 3 in the rendered output. Doesn't leak the real name (still passes the §T.6 no-survival check), just breaks surface-form fidelity. Fix: `.casefold()` both sides before comparing.

**G.3 — Substitute names collide across unrelated cases.** `pick_substitute()` indexes into `names.json` by the entity's position *within its own case*'s entity list, and every one of these cases has exactly one tracked entity at index 0 — so `case_01`, `case_02` and `case_03`'s defendants (three unrelated people) all become **"Richard Bradford"**, and `case_06`'s witness becomes **"Margaret Bradford"**, reusing the same surname a fourth time. Since Part I's UI runs directly on these fixtures (CLAUDE.md), browsing more than one of these four cases in the queue will show the same fictitious identity for different people. The module docstring already discloses this heuristic as a P0 throwaway not to be reused by `core/substitutes.py` in P2, and the 3 fixtures the video demo actually dramatizes (Beats A/B/C = cases 04/05/07) aren't affected, since none of them substitutes its tracked entity — but worth fixing (e.g. index by a running counter across the whole `dev/fixtures/` generation pass, not per-case) before Phase 1's queue screen is demoed end to end.

**Post-fix note (2026-07-21).** All three issues fixed in `dev/generate_fixtures.py` and every affected `dev/fixtures/*.json` regenerated or hand-corrected to match (Appendix E item 9 resolved positions in favor of `final_document`):

- **G.1** — `build_fixture()` now applies all replacements first, then computes each entity's `positions` against the resulting `final_document`, searching for that entity's post-substitution surface forms (or its original forms, if untouched). Fixed in the 4 generated fixtures it affected (`case_01`, `case_02`, `case_03`, `case_06`) and the hand-authored fixtures reusing that text (`state_add_missed_entity`, `state_publish_ready`, `state_post_correction`, `state_post_undo`, `state_golden_mixed`).
- **G.2** — `variant_substitute()`'s bare-token shortcut now compares `.casefold()` on both sides. Fixed `case_06`'s bare `"Preston"` → bare surname (not full name) substitution, and the two hand-authored fixtures that reused that text (`state_post_correction`, `state_post_undo`).
- **G.3** — `pick_substitute()` is now driven by a single `itertools.count()` shared across the whole `generate_all()` pass (threaded through `build_fixture`), not a per-case index. `case_01` keeps "Richard Bradford" (still first in generation order); `case_02` → "Thomas Ashford", `case_03` → "Charles Ferris", `case_06` → "Diane Hawthorne" — no more collisions among the four. The hand-authored fixtures reusing `case_01`'s text (unaffected, same name) and `case_06`'s text (updated to "Diane Hawthorne") were updated to match.

Verified: `pytest` 51/51 passed; every one of the 15 `dev/fixtures/*.json` files' `positions` independently re-checked to point at the correct (post-substitution) surface form inside its own `final_document`.

**Test-coverage gap that let G.1/G.2 through:** `dev/tests/test_fixtures.py` only validates B.7 shape (tier L0) — nothing cross-checks that `entities[].positions` actually slices `final_document` (or the original document, per however E.9 resolves) at the recorded entity/substitute text. Worth adding once E.9 is settled.
