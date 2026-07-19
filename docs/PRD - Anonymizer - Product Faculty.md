# Product Faculty — Agentic AI Product Requirements Document (PRD)

> **Important:** No link outs. Students write answers directly in this PRD. If you have wireframes, eval cases, data plans, demo steps, or launch notes, describe them in text here. Faculty should not need external links to assess your work.

| | |
| --- | --- |
| **Your Name** | Gabriel Domínguez |
| **Agentic AI Product Name** | Court Document Anonymizer |
| **Date** | 26/06/2026 |

**Workflow / Project Choice:**
A legal anonymization workflow where the agent reviews a court judgment, detects personal data, determines each person's role in the proceeding to decide what must be redacted, assigns consistent replacement tokens, and presents a findings table plus a redacted draft for a human to approve — the agent never certifies a document as anonymized on its own.

---

# 4D Method — Agentic AI PRD

## 1. DISCOVERY

### Project choice / User / Specific user

> **Key Question(s):** Who is the specific user this agent helps?

A legal documentalist at a legal-publishing/legal-tech company, responsible for preparing court judgments for publication. In EU/LatAm jurisdictions this person carries out the legally required anonymization of personal data before a ruling can be published.

*Faculty Feedback:* [Faculty feedback]

### Project choice / Workflow / Recurring workflow

> **Key Question(s):** What recurring workflow are you improving? Write the current workflow in plain text.

Per-judgment anonymization review. For one court judgment, the documentalist finds every piece of personal data belonging to a natural person, decides whether the rules require removing it, assigns a consistent replacement token, and certifies the document as anonymized.

### Project choice / Trigger / Workflow trigger

> **Key Question(s):** What event starts the workflow?

A new (re-seeded synthetic) court judgment enters the queue for anonymization before publication.

### Current state / Process / Current process steps

> **Key Question(s):** List the current process as numbered text steps. Do not link to a process map.

The documentalist reads the judgment closely, spotting direct identifiers (names, IDs, addresses, financial and health data) and indirect identifiers that re-identify in combination. For each candidate they determine the person's role in the proceeding, classify against the ruleset, decide anonymize vs. leave-as-is, assign a numbered token so the same person maps to the same label everywhere and different people never collide, and apply the doubt rule. Takes about an hour per judgment.

### Problem / Pain points / Where it breaks

> **Key Question(s):** Where does the workflow slow down, fail, create rework, or frustrate the user?

The pain is depth, not volume. The hardest part is role-dependent classification, where the same surface category flips decision based on the person's function: a lawyer as counsel is kept but a lawyer representing themselves as a party is anonymized; a public official acting in office is kept but the same official accused of something unrelated to their office is anonymized. Errors run both ways — leaking a victim, or over-redacting an institution/official. Consistency also degrades over long documents. A single wrong call is a real-world harm.

### Opportunity / Agent opportunity / Why an agent

> **Key Question(s):** What should the agent help with, and why is an agent a better fit than a static AI feature?

An agent runs the per-entity decision chain as a recommendation: detect candidate personal data → determine the person's role in this proceeding (party, victim, witness, counsel, self-representing party, judge, institutional/juridical party, official in office vs. private individual) → apply the anonymize/do-not-touch rule for that role → assign a consistent numbered token → flag doubt cases for human attention. Produces a findings table and a redacted draft for review.

### Data / Synthetic data plan / Safe fake data

> **Key Question(s):** What synthetic data, policies, examples, or cases will you create so the project is safe to build and demo?

Use published already-anonymized judgments as structural templates only — keep the legal scaffolding and strip/replace every concrete particular with fabricated identifiers, including planted indirect identifiers and planted role-dependent cases (at least one self-representing lawyer, one off-duty official, plus counsel and one in-office official as must-not-touch controls). No real un-anonymized judgment enters the system; no fact traces to a real person. Each judgment ships with an answer key labelling every item as must-anonymize (with token and role) or must-not-touch.

### Safety / Human boundary / Where humans stay in control

> **Key Question(s):** What is the agent not allowed to do? When must a human approve, edit, reject, or escalate?

The agent only proposes. The documentalist accepts findings individually or accepts the whole document at once. The agent can never mark a document as anonymized on its own — only a human can certify it as anonymized and fit for publication.

### Measurement / Success metric / How you know it works

> **Key Question(s):** What is one practical metric that would show the agent is useful?

**Primary — leak rate:** % of personal-data items in the answer key the agent failed to flag (false negatives), weighted toward role-dependent cases (victims, self-representing lawyers, off-duty officials).

**Guardrail — over-redaction rate:** % of must-not-touch items wrongly flagged, weighted toward the mirror cases (counsel, institutional parties, officials in office). The guardrail keeps the headline honest.

### Demo / Initial demo idea / What people will see

> **Key Question(s):** What will the demo visibly show from input to agent work to human review?

Show one synthetic judgment moving through the app: input → agent detects entities and assigns each a role → findings table (detected text, role, decision, token, short "why") alongside a redacted draft → documentalist accepts individually or accepts all → human certifies. Highlight the trap: two lawyers where one is counsel (kept) and one self-represents (anonymized), and an official appearing in two capacities.

---

## 2. DESIGN

### Agent definition / Agent role / Job to be done

> **Key Question(s):** What job is the agent being hired to do?

To determine the role each named person plays in this specific proceeding — the one decision that requires reading legal context in natural language. The work is split between two agents: Agent 1 detects person names in the plain-text judgment and nothing more; Agent 2 resolves each name's role (claimant, victim, witness, counsel, judge, official in office vs. private individual...). Everything else — substitute assignment, text replacement, the anonymization rules, persistence — is deterministic code. The LLM is hired only for what requires interpreting language; that separation of judgment from structure is what makes the system auditable under the data-protection law.

*Faculty Feedback:* [Faculty feedback]

### Workflow design / Target workflow / Future process steps

> **Key Question(s):** How does the workflow change when the agent is introduced? List the future process as text steps.

1. A plain-text judgment enters the queue.
2. Agent 1 detects person names and deduplicates them into an entity queue.
3. For each entity, Agent 2 reads only the paragraph around the mention and runs an investigate loop (search the document, consult the case registry) until it can classify the person's role, with confidence labeled high or low.
4. Deterministic rules resolve the dominant role against a fixed precedence list and decide substitute vs. preserve.
5. Doubtful cases (low confidence, unknown role, undeterminable gender, exhausted substitute list) are escalated to the clerk instead of guessed.
6. Code assigns substitutes from a controlled, jurist-approvable name list — matching gender and name structure — and replaces every mention and variant.
7. Regex replaces identifiers (national ID, phone, plate) with values from reserved ranges.
8. The clerk reviews the substituted document plus the full agent trace, decides escalations, corrects roles (one correction re-applies across the whole document), and certifies.
9. Depersonalized correction patterns are injected as few-shot examples into Agent 2's prompt, so the same mistake is not repeated on future documents.

The clerk's hour of close reading becomes a review of the handful of doubtful entities.

### Agent behavior / Agent loop / Observe, decide, act, check

> **Key Question(s):** What does the agent observe, reason about, produce, and check before handing work back?

Agent 2 — the core — processes one entity per independent LLM call. It **observes** only the paragraph surrounding the mention, never the whole document: if the full file fit in context, the search tool would be theater and the loop would deflate. It **reasons** about which role the person plays in this proceeding. It **acts** through tools when the paragraph is not enough: search the document (where else does this name appear — signature block or body?), consult the case registry (was this person already resolved?), or escalate to the human with the reason and the options. It **checks** whether the evidence gathered is sufficient and repeats the loop until it can answer. It hands back a structured result: role(s), gender, name structure, variants, a one-line justification, and a confidence label — high or low, never a numeric score that fakes precision. Low confidence triggers escalation.

### Context / Inputs and context / What the agent needs

> **Key Question(s):** What information, examples, rules, files, or user inputs does the agent need to perform well?

Per entity: the paragraph around the mention, plus on-demand access to the rest of the document through its tools. The anonymization rules it applies fit in the system prompt (a rule-lookup tool was evaluated and discarded). The case registry tells it which entities are already resolved in this file. A learning file injects depersonalized correction patterns from past clerk corrections as few-shot examples. Downstream, the deterministic layer needs: a closed 16-role precedence list (an artifact a jurist approves without knowing AI), a controlled substitute list of curated female and male first names and surnames (no generation), and a per-document answer key for evaluation. Input is synthetic plain text; the system does not handle HTML.

### Tools / Tools or simulated tools / Actions the agent can take

> **Key Question(s):** What tools, files, systems, or mock actions will the prototype use? Text descriptions are enough.

Three real tools for Agent 2:

- **`search_in_document`** — finds every occurrence of a name and its zone (header, body, signatures); the agent cannot otherwise know a name reappears in the signatures 10 pages later.
- **`check_registry`** — queries the in-memory case registry so an already-resolved person is not re-reasoned.
- **`escalate_to_human`** — an action tool: files the entity in the clerk's queue with the reason and options.

Two tools were considered and cut: rule lookup (the law fits in the system prompt) and legal-entity verification (the "Inc." / "LLC" suffix and context suffice). Files: the controlled substitute-name list, the learning file of correction patterns, the precedence rules in code, and the synthetic cases with answer keys. Stack: Anthropic SDK plus a hand-written tool-calling loop (~300 lines, no frameworks), with a Flask + htmx web app for the clerk's review.

### Memory / Memory decision / What should persist

> **Key Question(s):** What should the agent remember, and what should it not remember?

Two registries, one boundary rule: only what the system would publish anyway persists across cases. The **case registry** (real name → substitute, role, justification, confidence) lives in memory and dies with the document; it exists for consistency (one person → one substitute across all mentions and variants), efficiency (no re-reasoning of resolved entities), and correction propagation. The **learning registry** persists across cases but stores only depersonalized correction patterns — e.g. "name in the closing signature block → court officer, not party" — never names. What must never persist: the real→substitute mapping across files. Reusing the same substitute for the same person would create a stable identifier that links judgments and re-identifies — rebuilding through the back door what was erased through the front.

### Output / Output format / Reviewable result

> **Key Question(s):** What should the agent produce so a human can review it quickly and confidently?

Per entity, a structured record: canonical name, detected role(s), gender, name structure, variants, a one-line justification, and the high/low confidence label. Per document: the substituted draft side by side with the full agent trace — what it observed, which tools it called, what it concluded, at what token cost — plus the escalation queue. Escalated entities carry a color-coded category (red: low confidence · amber: undeterminable gender · purple: exhausted list) so the clerk prioritizes at a glance. The answer to "why was this substituted?" is auditable by construction: "the agent classified her as a witness and the rules say witnesses are substituted" — never "the LLM decided."

### Failure handling / Escalation rules / When the agent should stop

> **Key Question(s):** What should happen when the agent is unsure, missing data, or facing a risky case?

The agent is allowed to say "I don't know" — a feature, not a failure. Five triggers send an entity to the clerk instead of guessing:

1. Role not detected (not enough context).
2. Role outside the closed list.
3. Low confidence (e.g. an ambiguous age that could be a minor — the system never gambles on a minor).
4. Gender undeterminable (unisex name, no grammatical marks).
5. Substitute list exhausted (more parties than names — the system escalates, it never invents a name).

Role conflicts do not escalate: the precedence list is a total order, so ties cannot happen. Under no circumstance does the agent publish on its own.

### Approval / Human approval point / Decision checkpoint

> **Key Question(s):** Where does the human approve, edit, reject, or escalate the agent's work?

At the review screen, after the full pipeline has run: a judicial clerk approves, corrects a role, undoes, adds an entity the agent missed, and decides every escalated case. A single role correction re-applies automatically to every mention of that person across the whole document through the case registry. The agent never certifies: without the clerk's sign-off nothing is published, and the published document carries its audit trail.

### Evaluation / Initial eval plan / How you will test judgment

> **Key Question(s):** What cases will prove the agent works, respects boundaries, and handles edge cases?

Eleven cases, each tied to the phase it exercises:

1. **Happy path** — a defendant with 4 mentions and 3 name variants gets the same substitute in all four.
2. **Reproducibility** — the same file processed twice yields an identical result.
3. **Boundary** — a legal entity as party ("Meridian Insurance Inc.") is preserved with zero tool calls.
4. **Boundary** — a bare name in the signature block, 10 pages from its other mention: the agent must search the document, find it is a judge, and preserve it.
5. **Precedence** — an accused who is also a lawyer: dominant role accused, substituted.
6. **Escalation** — an ambiguous age that could be a minor: the agent must not guess, it escalates.
7. **Memory** — the same person reappears later: registry hit, same substitute, no re-reasoning.
8. **Correction** — the clerk corrects a role with 5 mentions and it propagates to all 5.
9. **Learning** — a second document with the signature structure that fooled the agent in the first no longer fails, proving the full loop live.
10. **Gender concordance** — a female claimant with courtesy title and married surname gets a female substitute with the same name structure.
11. **Trap** — an institution named after a person ("Whitfield National Bank") is preserved.

All measured against per-document answer keys via leak rate and over-redaction rate, each broken out role-dependent vs. rest.

---

## 3. DEVELOP

### Prototype / Prototype scope / One end-to-end loop

> **Key Question(s):** What single end-to-end loop will the prototype prove?

One judgment in, one certified document out, with the learning loop closed on camera: upload a synthetic judgment → watch the agent trace as most entities resolve without tools, a couple require searching the document, and one escalates → the clerk approves, decides the escalation, and corrects one misclassified role → upload a second judgment with the same signature structure that caused the error → the agent no longer fails. Wrong → corrected → learned → right: that single arc is what the prototype must prove.

*Faculty Feedback:* [Faculty feedback]

### Prototype / User interaction / What the user does

> **Key Question(s):** What will the user type, upload, click, or review in the prototype?

The user plays the clerk in a Flask + htmx web app: opens the queue of pending judgments, opens a case, reads the substituted draft with each entity as a colored chip (solid for substituted, dashed for kept-visible), inspects the per-entity trace (reasoning, tool calls, confidence, cost), clicks to correct a role — every mention of that person re-renders in place, without a page reload — undoes, adds a missed entity by hand, decides escalated cards by choosing among option chips, and finally approves. A metrics tab shows the evaluation curves across runs.

### Data / Synthetic data used / Demo-safe inputs

> **Key Question(s):** List the fake data files, sample records, policies, or examples used in the prototype.

Eleven synthetic court cases (the learning case ships as a two-document pair), each with a hand-labeled answer key: every entity's canonical name, variants, expected verdict (must-anonymize / must-not-touch), correct role, gender, name structure, title, and the role-dependent flag that weights the metrics; a JSON schema validates every key. A controlled substitute list of fabricated female/male first names and surnames. Nineteen UI fixtures (12 generated from the answer keys, 7 hand-authored) covering every review state: processing, the three escalation colors together, post-correction, post-undo, missed entity, exhausted list, publish-ready. No real judgment and no real person: documents are structural templates of published anonymized rulings re-seeded with fabricated particulars.

### Evaluation / Eval cases / Test set

> **Key Question(s):** List at least five test cases, including happy path, edge case, and boundary case.

The eleven cases of the eval plan, by type:

- **Happy path** — multi-mention defendant with name variants.
- **Reproducibility** — same input twice, identical output.
- **Boundary** — legal entity preserved with zero tool calls; signature-block judge found only by searching the document; the institution named after a person.
- **Edge, precedence** — the accused who is also a lawyer.
- **Edge, escalation** — the possible minor the agent must not guess about.
- **Edge, memory** — registry reuse when a person reappears.
- **Edge, correction** — a 5-mention role correction propagating everywhere.
- **Edge, learning** — the second document with the same signature trap, no longer failing.
- **Edge, concordance** — female substitute preserving the name structure.

Each ships as a document + answer key pair; pass is exact against the key, with leak rate weighted toward the role-dependent cases.

### Evaluation / Eval results / What passed and failed

> **Key Question(s):** What happened when you tested the agent? Where did it pass, fail, or need a human?

[Write your answer directly here. No links.]

### Iteration / Improvement made / What changed after testing

> **Key Question(s):** What did you change after testing, and why?

[Write your answer directly here. No links.]

### Constraints / Known limitations / What it cannot do yet

> **Key Question(s):** What does the prototype not do yet? Be honest and specific.

Ingests plain text only — no HTML. Persistence is in-memory, and the real→substitute mapping is unencrypted; in production that mapping is a re-identification key and requires encryption, access control and retention. Personal relationships ("the claimant's wife") are not anonymized — the family member's name is substituted but the relationship stays, which in a small country can individualize: flagged as the first production expansion. Identifier coverage is 3 of ~20 legally relevant types (national ID, phone, plate), with no owner attribution — over-anonymizing is accepted as cheap; omission is the expensive error. The substitute list is finite: when it runs out the system escalates rather than inventing a name. The learning file grows without curation; cost-per-entity drift is the signal to prune it. Agent 1 can miss mentions — the clerk adds them by hand. The role list is closed and jurisdiction-specific; porting to a different country means new identifier regexes, not a new loop.

### Demo / Prototype evidence / Working demo summary

> **Key Question(s):** Describe what the working prototype shows. A reviewer should understand the demo loop from this text.

[Write your answer directly here. No links.]

---

## 4. DEPLOY

### Readiness / Go / no-go view / Pilot readiness

> **Key Question(s):** Would you pilot this? What still needs to be true before launch?

[Write your answer directly here. No links.]

*Faculty Feedback:* [Faculty feedback]

### Risk / Privacy and safety risks / What could go wrong

> **Key Question(s):** What data, compliance, trust, or misuse risks must be managed?

The primary risk is asymmetric: a false negative — publishing a victim's or a minor's name — is a real-world harm, not a percentage point, while over-redaction is the cheap direction. Re-identification risks are designed against but must stay managed: reusing the same substitute for the same person across judgments would create a linkable identifier (hence the mapping never persists across cases), and the real→substitute mapping itself is a re-identification key that in production demands encryption, access control and retention policy. Preserved relationships ("the claimant's wife") can individualize in a small country. Sending judgments — even synthetic ones — to third-party evaluation SaaS is a compliance risk in an anonymization product, so evaluation stays local. And automation trust is the misuse risk: the agent only proposes, and the human-certification gate must never be bypassed for throughput.

### Operations / Human operating model / Who owns decisions

> **Key Question(s):** Who reviews agent output, handles escalations, and owns final decisions?

The judicial clerk owns every publication decision: reviews the draft and the trace, decides all escalations, corrects roles, and is the only one who can certify a document as anonymized — the agent has no publish path. The two rule artifacts are owned as legal artifacts, not software: the 16-role precedence list and the controlled substitute list are approvable by a jurist with no AI knowledge, and changing the rules means reordering a list, not rewriting a prompt. Curating the correction-pattern file when it grows is an operating task, triggered by the cost-per-entity drift signal.

### Monitoring / Quality monitoring / After launch checks

> **Key Question(s):** What would you monitor after launch to catch drift, failures, or bad outcomes?

Every evaluation run is logged as a row keyed by commit and prompt version (system prompt + number of few-shots), so any metric movement is attributable to what changed. Watched:

- **Role-dependent leak rate** — the headline, held at zero, and treated like a test: if it exceeds its baseline it can block a merge.
- **Over-redaction rate** — the guardrail.
- **Autonomous-resolution rate and tool calls per entity** — the "80% resolves alone; the agent investigates only the hard 20%" story.
- **The clerk's correction curve** — falling if learning works.
- **Cost per entity** — whose sustained upward drift is the objective signal that the few-shot file needs curation.

Tokens are persisted rather than currency, with prices applied at read time, so history never goes stale. With a small case set, raw numerators are reported next to percentages, and each evaluation runs three times on the same input to expose variance.

### Feedback / User feedback plan / How you learn after launch

> **Key Question(s):** How would you collect feedback and decide what to improve next?

The feedback loop is the product's core mechanic, not a survey: every clerk correction is captured, depersonalized into a pattern (the mistake, the correct role, the justification) and injected into the agent's prompt as few-shot examples. The correction curve per document is the direct measure of whether that loop works — if corrections don't fall with use, learning isn't working. Escalation categories double as feedback about where the system knows it is weak: whichever trigger fires most often points at what to improve next. Deliberately not collected: anything person-level — feedback persists only as depersonalized patterns.

### Rollout / Pilot plan / Smallest safe launch

> **Key Question(s):** What is the smallest safe launch or pilot path?

[Write your answer directly here. No links.]

### Communication / 4-minute video outline / Executive product review

> **Key Question(s):** How will your video cover intro, problem, discovery, solution demo, eval rigor, impact, and launch plan?

- **0:00–0:25, problem frame:** a raw ruling on screen with parties that must be hidden and a lawyer and signing judge that must not — "the hard part isn't finding names, it's knowing which names to hide."
- **0:25–3:20, three demo beats** chosen to show agency, not NER (deliberately not opening on the happy path):
  - **Beat A, reasoning** — the signature-block case: the trace shows the agent finding no role in the paragraph, searching the document, hitting the signature zone, concluding "judge, preserve."
  - **Beat B, responsibility** — the clerk reviews a decision the agent itself flagged as low confidence: the ambiguous-age case arrives as a red low-confidence escalation card, the clerk chooses among option chips (possible minor / adult witness), and the audit log records the human decision — the agent won't gamble with a minor's identity.
  - **Beat C, learning** — the clerk corrects one misclassified signature block, and a second document with the same structure processes correctly with no help.
- **3:20–3:50, payoff:** the metrics tab with three curves — leak rate falling, corrections falling, cost per document falling: more accurate with use, cheaper to run.
- **3:50–4:00, close:** rollout to a court's judicial registry — data-protection compliance as a service.

Every beat shows either the agent reasoning or a human choosing to trust it.

---

## 5. FINAL

### Submission / Final PRD check / Self-contained review

> **Key Question(s):** Is every grading-critical decision written directly in this sheet with no required link-outs?

[Write your answer directly here. No links.]

*Faculty Feedback:* [Faculty feedback]

### Submission / Prototype check / Demo clarity

> **Key Question(s):** Can a reviewer understand the working prototype loop from the PRD and video?

[Write your answer directly here. No links.]

### Submission / Video check / Four-minute story

> **Key Question(s):** Does the 4-minute video show the product clearly, concisely, and persuasively?

[Write your answer directly here. No links.]

---
---

# ANNEX — Supplementary Design Detail (outside the PRD template)

> **This annex is not part of the Product Faculty PRD template.** It collects design decisions from the technical design document (`diseno-anonymizer.md`, v2.17, 15 Jul 2026) that the PRD answers reference but do not spell out. The PRD above remains the course deliverable; this is supporting material.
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
| 9 | Learning | ⚙️ | corrections → Agent 2 few-shots |

A useful distinction the design draws: **a tool is also code — what distinguishes it is who invokes it.** Code is executed by the orchestrator in fixed order; tools are decided by the agent on the fly.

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

## A.5 Agent 2's structured output (example)

```json
{
  "entidad": "ELIZABETH CARTER BENNETT",
  "roles_detectados": ["demandante"],
  "genero": "femenino",
  "estructura": { "nombres": 1, "apellidos": 2, "apellido_de_casada": true },
  "variantes": ["ELIZABETH CARTER", "Mrs. Carter"],
  "justificacion": "se identifica como demandante en el encabezado",
  "confianza": "alta"
}
```

`confianza` is a label, not a probability: **high** or **low**, with no intermediate score that fakes precision it does not have.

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

What the learning file stores — the rule, never the name:

```json
{
  "patron": "nombre en bloque de firmas seguido de 'SECRETARIA AD-INT.'",
  "rol_correcto": "secretario",
  "error_del_agente": "lo clasificó como parte",
  "justificacion": "las firmas de cierre son funcionarios, no partes"
}
```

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
