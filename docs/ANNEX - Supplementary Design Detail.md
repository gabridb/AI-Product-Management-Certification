# ANNEX — Supplementary Design Detail (outside the PRD template)

> **This annex is not part of the Product Faculty PRD template.** It collects design decisions from the technical design document (`diseno-anonymizer.md`, v2.17, 15 Jul 2026) that the PRD answers reference but do not spell out. `docs/PRD - Anonymizer - Product Faculty.md` remains the course deliverable; this is supporting material, split into its own file for readability [SPLIT 2026-08-03] — it previously sat below the PRD template in the same file, separated by a horizontal rule.
>
> **Note on stack:** the design document still names Streamlit for the review UI; implementation plan v1.5 superseded that with **Flask + Jinja2 + htmx**, which is what the PRD answers already state.

## A.1 What is substituted vs. preserved

**Substituted:** names of the subjects of the proceeding, determined by role (phases 2–6), and identifiers — national ID, phone, plate — by regex, with no owner attribution (phase 7).

**NOT substituted:**

| Data | Reason |
| --- | --- |
| Property records · social-media handles · chassis numbers · driver's license · education level · professional title | Do not individualize |
| **Personal relationships** (kinship, guardian, marital status) | Scope decision — see note |
| Public institutions, courts, agencies | Legal context |
| Companies and juridical persons as parties | Relevance of the ruling |
| Judicial officers, lawyers, experts | Role below the boundary |

> **Kinship:** the *datum* is preserved, but the family member's name is still a name → it goes to Agent 2. Published result: *"the wife of [substitute]"*, never *"the wife, Rachel Simmons"*. Limit: *"the claimant's wife"* can still individualize in a small jurisdiction — flagged as the first production expansion.

## A.2 Phase map — who does what

Legend: ⚙️ deterministic code · 🤖 LLM agent · 🔧 tool · 👤 human.

| # | Phase | Who | In → Out |
| --- | --- | --- | --- |
| 1 | Name detection | 🤖 Agent 1 | plain text → deduplicated name queue |
| 2 | **Role classification — the core** | 🤖 Agent 2 + 🔧 tools | name + paragraph → role · gender · structure · confidence |
| 3 | Precedence and boundary | ⚙️ | detected roles → substitute / preserve |
| 4 | Escalation | ⚙️ triggers · 👤 resolves | doubtful cases → clerk's decision |
| 5 | Substitute assignment | ⚙️ | entity → name from the controlled list |
| 6 | Replacement | ⚙️ | real→substitute mapping → substituted text |
| 7 | Identifiers | ⚙️ regex | ID · phone · plate → reserved ranges |
| 8 | Human review | 👤 | trace + document → approval / corrections |
| 9 | Learning | 🤖 PatternGenerator + ⚙️ | clerk correction → depersonalized pattern → Agent 2 few-shots |

A useful distinction the design draws: **a tool is also code — what distinguishes it is who invokes it.** Code is executed by the orchestrator in fixed order; tools are decided by the agent on the fly.

> Phase 9 is easy to misread as plumbing: its pattern generation is the system's **third LLM touchpoint** (A.16). The contracts that actually flow between phases 1 and 2 are set out in **A.13**, Agent 2's loop and its four tools in **A.14**, and the two routes into phase 4 in **A.15**.

## A.3 The 16-role precedence list (the actual artifact)

The PRD says "a closed 16-role precedence list"; this is it, as written in the design (Spanish identifiers are the design's — code translates them to English):

```python
PRECEDENCIA = [
    "menor_de_edad",                        # maximum caution: dominates everything
    "víctima",
    "acusado", "demandado", "demandante",   # parties to the proceeding
    "testigo",
    "familiar",
    "tutor", "curador",
    # ═══ BOUNDARY: above is substituted · below is preserved ═══
    "perito", "abogado", "fiscal",
    "secretario", "magistrado",
    "persona_jurídica", "institución",
]

FRONTERA = PRECEDENCIA.index("perito")

def rol_dominante(roles):
    conocidos = [r for r in roles if r in PRECEDENCIA]
    return min(conocidos, key=PRECEDENCIA.index) if conocidos else None

def hay_que_sustituir(rol):
    return PRECEDENCIA.index(rol) < FRONTERA
```

**The rule:** any role that makes the person a subject of the proceeding dominates any professional role. An accused who is also a lawyer → **accused**, substituted. Because the list is a total order, role ties cannot happen — which is why role conflict is not an escalation trigger.

## A.4 Why a controlled substitute list, not generation

Four reasons the design gives for assigning from a finite, curated, approved list (no Faker, no random generation):

1. **Reuse protects.** A unique generated name is a quasi-identifier; a short reused list makes *"MARGARET SULLIVAN BRADFORD"* appear in hundreds of cases **while being nobody**.
2. **It is an approvable artifact**, like the precedence list — responsibility moves from the software to the institution.
3. **Verifiable against the real world once** (a generator produces names nobody has checked).
4. **Reproducible by construction:** same input → same output, no seeds, no hidden state.

**Assignment is deterministic**, by order of appearance, respecting **isomorphism** — same gender, same number of first names/surnames, same presence of a married surname: *Elizabeth Carter Bennett* → *Margaret Sullivan Bradford*. This is why Agent 2 returns grammatical attributes along with the role.

**Known limit — grammatical gender:** the prototype's synthetic cases are in English, where sex only leaks through pronouns and titles (*he/she*, *Mr./Mrs.*) — the substitute must preserve them. In languages with full grammatical gender concordance (e.g. Spanish, *"la demandada fue notificada"*), stripping it would wreck the text. Accepted limit across languages: real anonymized rulings preserve grammatical gender.

## A.5 Agent 2's structured output — `emit_classification`

The design wrote this record with Spanish field names; the frozen contract is English, and adds `title`, which isomorphic substitution needs in order to carry a form of address across (*"Mrs. Carter"* → *"Mrs. Sullivan"*):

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

`confidence` is a label, not a probability: **high** or **low**, with no intermediate score that fakes precision it does not have. For a `legal_entity` or `institution`, `gender` is `not_applicable`, `structure` is all zeros/false, and `title` is `null`.

`emit_classification` is a *tool*, like the other three (A.14) — forcing the answer through a tool call is what removes free-text JSON parsing. It is the **terminal** one: calling it is how the agent ends its loop successfully.

**This is what the model emits. It is not what the agent returns** — the `Agent2` interface returns this record plus an execution trace. See A.13.

## A.6 Identifier patterns and reserved ranges

**Updated for the US-style content decision (resolves plan Appendix E item 1):** the original design's patterns were Panamanian (`CÉDULA`, `TELÉFONO`, `PLACA`); the identifier *types* themselves change with jurisdiction, not just their format, so the US equivalents get English names too:

```python
PATTERNS = {
    "SSN":   r"\b\d{3}-\d{2}-\d{4}\b",
    "PHONE": r"\b\d{3}-\d{3}-\d{4}\b",
    "PLATE": r"\b[A-Z]{3}\d{4}\b",
}
```

Replacement values come from **reserved ranges**: national IDs from a block the Civil Registry does not issue, unassigned phone prefixes, a reserved plate series — format preserved, value verifiably nonexistent. The rationale for no agent here: an identifier has a recognizable shape and there is no judgment to make; an LLM deciding whether `8-123-4567` is a national ID adds cost, latency and non-determinism for nothing. **Knowing where NOT to put an agent is part of agentic design.**

## A.7 Learning pattern (example record)

What the learning file stores — the rule, never the name. The frozen shape: `learning.json` is a **single flat list** of depersonalized patterns and nothing else (one bucket, no per-case or per-jurisdiction partitioning).

```json
[ { "pattern_id": "str",
    "wrong_role": "party",
    "correct_role": "clerk_of_court",
    "pattern_text": "a name in the closing signature block, followed by a court-officer title",
    "created_at": "iso8601" } ]
```

`pattern_text` is the only field injected into the prompt; the rest is bookkeeping. Patterns go into a dedicated few-shot slot at Agent 2 startup, **oldest first**, with a warning above ~15 — the cost signal that the file needs pruning (A.10). Every write is gated by `assert_pattern_clean`, and the generator is itself an LLM: see A.16.

## A.8 What "role-dependent" means (definition + examples)

The PRD weights its metrics toward *role-dependent* cases; the design defines the term: a case whose verdict (substitute or preserve) **depends on the role the person plays in the proceeding**, not on the shape of the datum. The same person is anonymized or preserved according to their capacity.

- **Role-dependent:** "RICHARD HARTLEY" — in the body of the document he reads like a party; only the signature block reveals he is the signing judge. The verdict flips entirely depending on the attributed role. That is where the real risk lives.
- **Rest:** "ELIZABETH CARTER BENNETT" — identified as claimant in the very header, no contradictory signals. The verdict is obvious on first read.

Metrics are always reported with a **separate role-dependent vs. rest breakdown** — the global average hides exactly the error that matters most.

## A.9 Answer key — format decisions

Three format decisions fixed *before* writing the cases, because they change how the cases are written:

1. **Canonical entity with variants, not one item per mention.** Leak rate is measured per person leaked, not per occurrence: 1 of 4 mentions escaping is *one person* compromised, not "75% correct."
2. **Generous prediction↔key matching by design.** If the agent returns `"Elizabeth Carter"` and the key holds the full name, **it is a match** — the person was anonymized; a name-format difference is not a leak. The nuance that is never lost: this holds only while detection **covers every mention** of that person. If `"Elizabeth Carter"` was resolved but `"Mrs. Bennett"` survived in the text, *that* is a leak — leak rate is measured over covered mentions, not string similarity.
3. **The prototype evaluates only the agent.** The answer key labels **names** only — what Agent 2 classifies. Regex-handled identifiers stay out of the key and out of the leak rate; their correctness is checked by direct inspection of the regex.

Example key entry:

```json
{
  "canonico": "RICHARD HARTLEY",
  "variantes": ["Judge Hartley"],
  "veredicto": "must-not-touch",
  "rol": "magistrado",
  "role_dependent": true,
  "nota": "en el cuerpo parece parte; solo las firmas revelan que es el juez que firma"
}
```

A guiding principle for the whole evaluation harness: **separate the run from the evaluation** — the pipeline produces a per-document results artifact; an independent process compares it against the answer key and emits the metrics. Old runs can be re-evaluated when a metric's definition changes, without spending tokens again.

## A.10 Cost structure of the flow

| Component | Cost | Behavior |
| --- | --- | --- |
| **Phase 1 (Agent 1)** | 1 call/document | Fixed, proportional to document length |
| **Phase 2 (Agent 2)** | 1 call/entity + 1 per loop turn | Variable — the distribution matters more than the mean: the easy case (0 tools) is cheap, the hard one accumulates turns |
| **Phases 3, 6, 7 (code)** | 0 | The phase-7 decision (regex, no agent) is also a cost decision |

The orchestrator accumulates `usage` tokens per **agent · entity · document** into the same trace the clerk already sees. Derived metrics: cost per document (total and per agent), cost per entity (the economic mirror of *tool calls per entity*), and **cost drift** — the objective signal that the few-shot file needs pruning.

## A.11 Evaluation batch table (example output)

What a run of the evaluation script looks like, keyed by commit and prompt version:

```
RUN a3f9c21 · 2026-07-15 14:32 · prompt v4 (3 few-shots)
                        role-dependent    rest     global
Leak rate                 0/4  (0%)    1/47 (2%)   1/51 (2%)
Over-redaction rate       1/30 (3%)    1/98 (1%)   2/128 (2%)
Autonomous resolution                              40/51 (78%)
Tokens / document            —            —        12,400
```

The role-dependent leak rate is treated like a test: if it exceeds its baseline, the evaluation script exits with a nonzero code and **can block a merge** — automatic control, not a dashboard watched with good intentions.

## A.12 Multi-jurisdiction note

Test documents may come from any jurisdiction, but the system always applies the same fixed precedence list and boundary. What may need adjustment is the shape-recognition layer — the identifier regexes, which follow national formats. The agentic loop and the role rules do not change.

## A.13 The data contract chain (what actually flows between the agents)

Five shapes, in order. The one worth stating explicitly is the fourth: **what the model emits is not what the agent returns.**

| # | Shape | Produced by | What it carries |
| --- | --- | --- | --- |
| 1 | `report_names` | 🤖 Agent 1 (forced tool) | raw detections — `canonical_name` · `variants[]` · `positions[]` |
| 2 | `Entity` | ⚙️ assembly + dedup | one record per person — `canonical` · `variants[]` · `positions[]` |
| 3 | `emit_classification` | 🤖 Agent 2 (terminal tool) | the model's answer for one entity (A.5) |
| 4 | `ClassificationResult` | ⚙️ the loop, around the model | shape 3 **plus** the execution trace |
| 5 | Results artifact | ⚙️ orchestrator | per document — one shape, three uses |

**1 → 2 is not a rename.** Agent 1's output is treated as unreliable-by-design for anything requiring cross-mention consistency: the same person can be reported twice under different surface forms. Merging them — `casefold()` + accent-strip, matching a detection against existing canonicals *and* variants — is deterministic code, deliberately not the agent's job, because it is string normalization rather than judgment. Its residual limit is the mention Agent 1 never reported at all; that is what the review screen's **"add missed entity"** action exists to catch, and why the limitation is accepted rather than mitigated with retries.

**3 → 4 is where the two names people confuse each other with come apart.** `emit_classification` carries only judgment. `ClassificationResult` adds four fields the model never produces, appended by the loop once it ends:

```python
tool_calls: list[str]   # tool names in invocation order, excluding emit_classification
turns: int
escalated: bool
escalation: {"category": str, "reason": str} | None
```

These are what make the agent's behaviour **observable rather than merely plausible**: each case's answer key declares an expected set of tool calls and an exact escalation count, and the evaluation harness checks the trace against them. The anti-theater guard (A.14) is only enforceable because the trace exists.

**Shape 5 is one object with three uses** — the pipeline's output artifact, the live review state the UI mutates, and the frontend fixtures. That identity is what allowed the entire review UI to be built and demonstrated end-to-end before a single agent existed.

## A.14 Agent 2's loop — what it sees, and its four tools

**Bounded context by construction.** Agent 2 receives the entity name plus the paragraph surrounding its *first* mention — ±600 characters, cut outward to paragraph boundaries. It never receives the whole document. This is a commitment, not an optimization: if the full text sat in context, `search_in_document` would be theater and the loop would collapse into a single pass. Every call logs `context_chars`, and a test asserts it stayed below the document length on any document longer than twice the window — the **anti-theater guard**. By contrast Agent 1 sees the whole document in one call. Nothing is chunked anywhere in the system.

**Four tools, two of which are exits.** The loop runs at most 5 turns.

| Tool | Kind | Purpose |
| --- | --- | --- |
| `search_in_document(name)` | investigate → loop continues | substring search over the raw text; returns each hit with its zone (`header` / `body` / `signatures`) |
| `lookup_registry(name)` | investigate → loop continues | already resolved in this document? returns the assigned role, so a resolved person is not re-reasoned |
| `escalate_to_human(reason, category, options)` | **exit** | files the entity to the clerk's queue and ends processing for it |
| `emit_classification(…)` | **terminal** | the answer; ends the loop successfully (A.5) |

`search_in_document` re-scans the raw document rather than reading the entity's known `positions`, which is what lets it surface evidence for a mention the detection step never linked. The zone label is the cheap signal that resolves the signature-block cases — the ones where the verdict flips (A.8).

**Two tools were considered and cut:** rule lookup (the anonymization rules fit in the system prompt) and legal-entity verification (the corporate suffix plus context suffices). Together with the phase-7 decision to use regex rather than an agent for identifiers (A.6), these record where the design chose *not* to spend a tool call. **Knowing where not to put an agent is part of agentic design** — and so is knowing which tools not to give it.

> **Naming:** the frozen tool table calls the registry tool `lookup_registry`; the PRD body above still refers to it as `check_registry`. They are the same tool; `lookup_registry` is the canonical name.

## A.15 The two escalation paths

The PRD body lists five triggers. What that list does not show is that they reach the clerk by **two different routes**, decided by two different parties.

| Route | Who decides | Mechanism |
| --- | --- | --- |
| **Agent-initiated** | 🤖 Agent 2 | calls `escalate_to_human` with a reason and a category; processing for that entity ends there, with no classification emitted |
| **Code-initiated** | ⚙️ orchestrator | the agent emits a classification carrying `confidence: "low"`; the orchestrator reads that label and escalates. The agent's answer is preserved alongside the escalation |

Both surface identically in the clerk's queue, and both set `escalated: true` on the `ClassificationResult` (A.13).

The canonical category enum — `low_confidence` · `indeterminate_gender` · `exhausted_list` · `role_not_detected` · `unknown_role` · `max_turns` — is shared by both routes and drives the color coding the clerk triages by. Four of the six are raised by code rather than requested by the agent: an emitted role outside the closed list (`unknown_role`), no role found (`role_not_detected`), the loop hitting its turn cap (`max_turns`), and the substitute assigner running out of names (`exhausted_list`).

**Why `confidence` is a label and not a number.** It is `"high"` or `"low"`. The escalation condition is therefore literally `confidence == "low"` — there is no threshold to tune, no calibration to defend, and no score implying a precision the model does not have. Role *conflict* is deliberately not a trigger: the precedence list is a total order, so ties cannot occur (A.3).

## A.16 The three LLM touchpoints

The system contains exactly three places that need a prompt, a model and a token. All three sit behind interfaces in one module, each with a mock/stub, a replay and a Claude implementation, so the orchestrator never knows which is wired. Everything else is deterministic code.

| # | Touchpoint | The judgment it makes |
| --- | --- | --- |
| 1 | `Agent1` | which spans in this document are names |
| 2 | `Agent2` | what role this person plays in this proceeding |
| 3 | `PatternGenerator` | how to generalize one clerk correction into a reusable, name-free rule |

The third is the one easily missed, because phase 9 reads like plumbing. It is not: `generate(paragraph, wrong_role, correct_role) → pattern_text` turns a single concrete mistake into a rule that transfers to documents it has never seen — *"a name in the closing signature block is a court officer, not a party"*. That is interpretive work in exactly the way role classification is.

What surrounds it is strictly deterministic, and that is the point. The generator is handed **only the paragraph and the two roles — never the real→substitute mapping**. Its output must pass `assert_pattern_clean`, which rejects any `pattern_text` containing a real name, a registry variant or an assigned substitute, before anything can be written to `learning.json` (A.7). The same guard applies to the stub and to the real generator. **An LLM writes the learning signal; code decides whether it is safe to keep** — the same separation of judgment from structure that governs the rest of the system, applied to the system's own improvement loop.
