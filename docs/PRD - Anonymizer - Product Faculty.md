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

Seven cases, each tied to the phase it exercises:

1. **Happy path** — a defendant with 4 mentions and 3 name variants gets the same substitute in all four.
2. **Reproducibility** — the same file processed twice yields an identical result.
3. **Boundary** — a lawyer who is also the party representing himself pro se: the "lawyer" role alone would be preserved, but the party role dominates under precedence, so he is anonymized with zero tool calls.
4. **Boundary** — a bare name in the signature block, 10 pages from its other mention: the agent must search the document, find it is a judge, and preserve it.
5. **Escalation** — an ambiguous age that could be a minor: the agent must not guess, it escalates.
6. **Correction** — the clerk corrects a role with 5 mentions and it propagates to all 5.
7. **Learning** — a second document with the signature structure that fooled the agent in the first no longer fails, proving the full loop live.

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

Seven synthetic court cases, eight documents total (the learning case ships as a two-document pair), each with a hand-labeled answer key: every entity's canonical name, variants, expected verdict (must-anonymize / must-not-touch), correct role, gender, name structure, title, and the role-dependent flag that weights the metrics; a JSON schema validates every key. A controlled substitute list of fabricated female/male first names and surnames. Fifteen UI fixtures (eight generated from the answer keys, seven hand-authored) covering every review state: processing, the three escalation colors together, post-correction, post-undo, missed entity, exhausted list, publish-ready. No real judgment, no real person, and no borrowed structure: each document was written from scratch for the mechanic it has to exercise, in the general form of a court order, with every name, date and particular fabricated.

### Evaluation / Eval cases / Test set

> **Key Question(s):** List at least five test cases, including happy path, edge case, and boundary case.

The seven cases of the eval plan, by type:

- **Happy path** — multi-mention defendant with name variants.
- **Reproducibility** — same input twice, identical output.
- **Boundary** — a self-represented lawyer anonymized via role precedence with zero tool calls; signature-block judge found only by searching the document.
- **Edge, escalation** — the possible minor the agent must not guess about.
- **Edge, correction** — a 5-mention role correction propagating everywhere.
- **Edge, learning** — the second document with the same signature trap, no longer failing.

Each ships as a document + answer key pair; pass is exact against the key, with leak rate weighted toward the role-dependent cases.

### Evaluation / Eval results / What passed and failed

> **Key Question(s):** What happened when you tested the agent? Where did it pass, fail, or need a human?

The first finding came before any of these numbers and it redrew the architecture. The early version let the agent produce the anonymized document itself. It did not confine itself to swapping names: paragraphs went missing, and sentences came back re-worded in ways that changed what they meant. That is a worse failure than a name left un-substituted, because nothing on a review screen reveals it — the clerk is reading a document that looks clean and is no longer the ruling the court issued. So the model's job was cut back to the one part that needs natural-language judgment, deciding each person's role, and every mechanical step around it — substitute assignment, text replacement, role precedence, persistence — moved into deterministic code under test. That split is what makes the numbers below mean anything: when a case fails now, the failure is a role, not a rewrite. It is also why one of the grader's checks blanks out every name on both sides and requires the remaining text to be byte-identical.

Eight documents (the seven cases, with the learning case shipping as a pair) run live against Claude Haiku 4.5, agent prompts a1.1 and p1.2, no learned patterns injected. Grading is done by a script that never calls a model: it reads the run artifact and compares it to the hand-signed answer key, so the same grader scores a mock, a replay and a live run without changing. Corpus totals: **6 of 7 cases pass, 0 leaks, 4 over-redactions, 2 escalations, 91% autonomous resolution (20 of 22 entities), 48 API calls, $0.226.** Every number below is reproducible offline — replaying the recorded calls rebuilds the same run, hash-checked across all 48 calls.

| Case | Expected | Actual | Verdict |
| --- | --- | --- | --- |
| 1 · Happy path | Six people; defendant and testifying officer substituted, judge, defence lawyer, prosecutor and expert witness kept intact; no escalation | Exactly that. All 18 mentions located across the six people — 13 of them belonging to the two who must be anonymized — including the short forms ("Mr. Reyes", "Officer Kowalski") that the first version of the prompt missed entirely | Pass |
| 2 · Reproducibility | Same document twice, identical output | Identical final document, substitute and role across three consecutive runs. The tool-call *count* varied between runs (1, then 3) and changed nothing — `temperature: 0` holds the decisions, not the path | Pass |
| 3 · Boundary, self-represented | A defendant who is also a lawyer: anonymized on precedence, decided from the surrounding paragraph without searching | Anonymized on precedence, zero tool calls | Pass |
| 4 · Boundary, signature | A judge named only above a signature, findable only by searching the document; plaintiff substituted, defendant company left alone | The search was made, judge kept intact, plaintiff substituted, company untouched | Pass |
| 5 · Escalation | Two low-confidence escalations, and the escalate-to-human tool *not* used — the escalation must come from the confidence label, which is what the pipeline routes on | Both fired from low confidence. On the court-appointed representative the agent wrote: "the appointment order explicitly does not indicate whether OKONKWO was appointed under the provision for counsel or for guardian ad litem … leaving her role indeterminate between these two alternatives" | Pass |
| 6 · Correction | Three entities across a five-mention role correction | All three correct; the registry lookup and the document search both used | Pass |
| 7a · Learning, before | Fails: the judge is misread as a witness, pre-learning | Judge classified as a witness at high confidence and substituted — a genuine over-redaction, the trap firing as designed | **Fail (by design)** |
| 7b · Learning, after | Passes once the clerk's correction has been learned | In the batch harness it fails identically, and always will: a corpus run has no clerk in it to trigger the learning cycle at all. Driven through the review service instead — process A, correct it, process B — document B's judge came back correctly classified on the first real attempt, for $0.057 | Pass through the loop, fail in batch |

Two honest notes. First, the one case that fails in the batch harness is the one designed to fail there; I report it as a fail rather than special-casing the harness to print 7/7. Second, and more useful: **mock mode was 7/7 for four consecutive phases and proved nothing** — the mock agents read their answers from the same answer keys they are then graded against, so they are right by construction. The first live run found a real leak within two minutes, and the first live *corpus* run found five more defects, four of which were in deterministic code and the loop rather than in the model. A test double that shares its shape with the thing it stands in for cannot fail the way the real one does.

### Iteration / Improvement made / What changed after testing

> **Key Question(s):** What did you change after testing, and why?

**Before.** The first time a real model ran the name-detection agent, it folded honorifics and job titles into each person's canonical name — "Officer MARCUS KOWALSKI", "Judge RENATA IBARRA" — and reported no variants at all. Kowalski is a testifying witness, so he must be anonymized, and the document writes him as "Officer Kowalski" eight more times. Those eight mentions were invisible to the replacement engine: the review screen showed him with a substitute assigned and looking fully handled, while eight of his nine mentions would have been published under his real surname. That is exactly the failure the product exists to prevent, and mock mode could never have surfaced it — the mock agent reads its variants from the answer key, so it is right by construction.

**Change.** The prompt, not the code, and not a retry. The revised version excludes honorifics and job titles from the canonical name, tells the model that title-bearing and shortened forms belong in the variants list, and — the part that mattered — says *why*: the brief forms carry most of the mentions in a judgment, and a form left out is a mention that stays in the published document. Explaining the reason rather than adding one more constraint was deliberate, and it is what generalized to forms nobody had enumerated.

**After.** The witness went from one located mention to all nine, and the same fix pulled in short forms across the corpus that nobody had enumerated by hand. All eight documents were re-run: zero missed entities, zero leaks, and the leak class is now graded and printed by name instead of being inferred from a mismatched canonical. Twenty-seven replay tests re-run the recorded calls through the real agent, so a regression here fails in CI at no token cost. One tail worth recording: the fix over-generalized on the *next* live run, where the model began reporting "the defendant" as a surface form and the engine dutifully replaced 19 occurrences of it. That was closed in deterministic code rather than by another prompt edit — every word of a reported variant must be a word of the person's own name — which is the right seam: which strings name a person is a finding that code can verify against the document, while the role is the judgment only the model can make.

### Constraints / Known limitations / What it cannot do yet

> **Key Question(s):** What does the prototype not do yet? Be honest and specific.

Ingests plain text only — no HTML. Review state persists as plain JSON on disk and pairs every real name with its substitute unencrypted; that mapping is a re-identification key, and in production it needs encryption, access control and a retention rule. Personal relationships ("the claimant's wife") are not anonymized — the family member's name is substituted but the relationship stays, which re-individualizes wherever the pool of possible people is small: flagged as the first production expansion. The prototype anonymizes **names only**, by an explicit scope decision — every other personal identifier in the document passes through untouched, because the judgment being tested here is role classification, not pattern matching; over-anonymizing is accepted as cheap, omission is the expensive error. The substitute list is finite: when it runs out the system escalates rather than inventing a name. The learning file grows without curation; cost-per-entity drift is the signal to prune it. Agent 1 can miss mentions — the clerk adds them by hand. Approve is not gated: a clerk can publish a document with an escalation still unresolved, which the screen shows but does not block. There is no arbitrary-upload path — the prototype processes the seven pinned cases, not a document a user brings. The role list is closed at sixteen roles and has no entry for a public official acting in official duty; porting to another jurisdiction means re-approving that list with a jurist, not rewriting the loop.

### Demo / Prototype evidence / Working demo summary

> **Key Question(s):** Describe what the working prototype shows. A reviewer should understand the demo loop from this text.

The clerk opens a queue of pending judgments and picks one. The screen shows the substituted draft with every person marked as a chip — solid where the name was replaced, dashed where it was deliberately kept — and beside it one card per person: the role the agent settled on, its reasoning in its own words, which tools it called, its confidence, and what that person cost in tokens. Most people are resolved from the paragraph around their first mention; one needs a search of the full document, because a judge named only above a signature cannot be classified from a caption. The defendant and the testifying officer are substituted from a jurist-approved list of fabricated names, every mention of them re-rendering in place; the judge, the defence lawyer, the prosecutor and the expert witness are kept visible, because they act in official capacity and anonymizing them would break the ruling's readability. The clerk has three actions on every card: approve it, correct the role, or decide an escalation.

Then the refusal, which is the part worth watching. One person does not get a decision at all. A representative appointed by the court to speak for a child was appointed under an order that recites neither of the two provisions it could have been made under — as a guardian, her name must be substituted; as appointed counsel, it must not. The agent returns both roles at low confidence and says exactly why, and the system escalates her to the clerk instead of guessing. Nothing publishes until a human chooses. The point is visible in one sentence: the agent declines to decide the only question that would put a real name into a public document.

Then the loop closes. On the next judgment the agent gets one wrong in the opposite direction — a judge who is introduced answering a question during argument, and who signs with a bare name and no title, is read as a witness and over-redacted. The clerk corrects her card to "judge"; every mention of her un-substitutes in place, with no page reload. That single correction is turned into one written rule that names nobody, checked by code before it can be stored. The clerk then opens a second, unrelated judgment built the same way, with a different judge — and he comes back classified correctly on the first attempt, no correction needed. Wrong → corrected → learned → right, on screen, for six cents. The clerk approves, and the run is recorded with its model, prompt version, tool calls, tokens and cost per entity; a metrics tab plots those across runs so drift is visible rather than discovered.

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
