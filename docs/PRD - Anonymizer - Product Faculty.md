# Agentic AI PRD — Court Document Anonymizer

**Student:** Gabriel Domínguez  
**Date:** 2026-08-03

**Workflow / Project Choice:** A legal anonymization workflow where the agent reads a court judgment, detects the people named in it, determines each person's role in that specific proceeding to decide whose name must be replaced, assigns consistent substitute names from a jurist-approved list rather than blanking text, and presents a per-person findings table plus the substituted draft for a human to approve — the agent never certifies a document as anonymized on its own.

---

## DISCOVERY

### Specific user
*Project choice — User*

**Q: Who is the specific user this agent helps?**

A legal documentalist at a legal-publishing/legal-tech company, responsible for preparing court judgments for publication. In EU/LatAm jurisdictions this person carries out the legally required anonymization of personal data before a ruling can be published.


### Recurring workflow
*Project choice — Workflow*

**Q: What recurring workflow are you improving? Write the current workflow in plain text.**

Per-judgment anonymization review. For one court judgment, the documentalist finds every piece of personal data belonging to a natural person, decides whether the rules require removing it, assigns a consistent replacement token, and certifies the document as anonymized.


### Workflow trigger
*Project choice — Trigger*

**Q: What event starts the workflow?**

A new (re-seeded synthetic) court judgment enters the queue for anonymization before publication


### Current process steps
*Current state — Process*

**Q: List the current process as numbered text steps. Do not link to a process map.**

The documentalist reads the judgment closely, spotting direct identifiers (names, IDs, addresses, financial and health data) and indirect identifiers that re-identify in combination. For each candidate they determine the person's role in the proceeding, classify against the ruleset, decide anonymize vs. leave-as-is, assign a numbered token so the same person maps to the same label everywhere and different people never collide, and apply the doubt rule. Takes about an hour per judgment.


### Where it breaks
*Problem — Pain points*

**Q: Where does the workflow slow down, fail, create rework, or frustrate the user?**

The pain is depth, not volume. The hardest part is role-dependent classification, where the same surface category flips decision based on the person's function: a lawyer as counsel is kept but a lawyer representing themselves as a party is anonymized; a public official acting in office is kept but the same official accused of something unrelated to their office is anonymized. Errors run both ways — leaking a victim, or over-redacting an institution/official. Consistency also degrades over long documents. A single wrong call is a real-world harm.


### Why an agent
*Opportunity — Agent opportunity*

**Q: What should the agent help with, and why is an agent a better fit than a static AI feature?**

An agent runs the per-entity decision chain as a recommendation: detect candidate personal data → determine the person's role in this proceeding (party, victim, witness, counsel, self-representing party, judge, institutional/juridical party, official in office vs. private individual) → apply the anonymize/do-not-touch rule for that role → assign a consistent substitute name from a controlled, jurist-approvable list rather than a numbered token, so the ruling stays readable and the substitute list is itself an artifact the institution can approve → flag doubt cases for human attention. Produces a findings table and a substituted draft for review.


### Safe fake data
*Data — Synthetic data plan*

**Q: What synthetic data, policies, examples, or cases will you create so the project is safe to build and demo?**

Judgments written from scratch — not real rulings with the names swapped, and not published anonymized rulings reused as structural templates. Borrowing the scaffolding of a real decision carries its particulars with it, and an unusual charge with a distinctive date and place can re-identify a proceeding even after every name has been replaced. So the scenario facts are invented as well as the identifiers: the charge, the dates, the places, the procedural history and the amounts are all fabricated, and no combination of details retained in any document traces to a real proceeding. Each document is written in the general form of a court order, because that form is what the agent has to read — but its content is authored for the mechanic it has to test.

Every judgment plants role-dependent cases in both directions — a self-representing lawyer who must be anonymized despite being counsel, alongside counsel and an official acting in office as must-not-touch controls — so the eval cannot be passed by over-redacting everything. The particulars are chosen to read as a real ruling would, not as traps to be caught. No real un-anonymized judgment ever enters the system. And each judgment ships with an answer key labelling every named entity as must-anonymize (with its role) or must-not-touch, which is what makes a pass checkable rather than a matter of opinion.


### Where humans stay in control
*Safety — Human boundary*

**Q: What is the agent not allowed to do? When must a human approve, edit, reject, or escalate?**

The agent only proposes. The documentalist accepts findings individually or accepts the whole document at once. The agent can never mark a document as anonymized on its own — only a human can certify it as anonymized and fit for publication.


### How you know it works
*Measurement — Success metric*

**Q: What is one practical metric that would show the agent is useful?**

Primary — leak rate: % of personal-data items in the answer key the agent failed to flag (false negatives), weighted toward role-dependent cases (victims, self-representing lawyers, and appointees whose role the appointing order leaves open). Guardrail — over-redaction rate: % of must-not-touch items wrongly flagged, weighted toward the mirror cases (counsel, institutional parties, and judges identifiable only from a signature block). The guardrail keeps the headline honest.


### What people will see
*Demo — Initial demo idea*

**Q: What will the demo visibly show from input to agent work to human review?**

Show one synthetic judgment moving through the app: input → agent detects entities and assigns each a role → findings table (detected text, role, decision, substitute, short "why") alongside the substituted draft → documentalist accepts individually or accepts all → human certifies. Highlight the trap: two lawyers where one is counsel (kept) and one self-represents (anonymized), and a judge named only above the signature, who reads as a party until the agent goes looking.


> **Faculty Feedback**
>
> Gabriel, the role-dependent classification framing is the sharpest problem statement in the cohort, naming that the same surface category flips on function, a lawyer as counsel preserved but self-representing anonymized, an official in office preserved but privately accused anonymized, identifies precisely the part no regex reaches. Planting both directions in the data with must-not-touch controls means the eval cannot be gamed by over-redacting everything, and pairing leak rate with an over-redaction guardrail keeps the headline honest. One thing to fix before Design: your synthetic judgments are built from published anonymized rulings as structural templates, which is safe for names but not for facts, since the surrounding particulars, an unusual charge, a distinctive date and place, can re-identify even after every identifier is swapped. State that scenario facts are rewritten too, not just identifiers, and that no combination of retained details traces to a real proceeding. Cleared for Design.
>

---

## DESIGN

### Job to be done
*Agent definition — Agent role*

**Q: What job is the agent being hired to do?**

Agent 2 is hired to determine, for the judicial clerk preparing a judgment for publication, what role each detected person plays in that specific proceeding — reading only the paragraph around each mention plus what its tools surface, proposing a role and a high/low confidence label for every entity but never assigning substitutes or certifying the document — and escalating instead of guessing whenever it cannot pin the role from the available evidence or its confidence is low.

That one decision — the person's role in this proceeding — is the only part of anonymization that requires interpreting legal language, so it is the only part given to an LLM. Everything downstream (matching the role against the anonymization rules, assigning a substitute name, replacing text, persistence) is deterministic code. This separation of judgment from structure is what makes the system auditable: the answer to "why was this name substituted?" is always "the agent classified her as a witness, and the rules say witnesses are substituted" — never "the model decided."


### Future process steps
*Workflow design — Target workflow*

**Q: How does the workflow change when the agent is introduced? List the future process as text steps.**

The machine half — detect, classify, decide, substitute.

A plain-text judgment enters the clerk's queue.

Agent 1 reads the document and reports every person named in it, together with the surface forms each is written under — full name, short form, name with honorific. Code then locates every mention against the document text and deduplicates them into an entity queue. Detection is a finding, not a judgment: a name the document does not contain is dropped rather than trusted.

For each entity, Agent 2 is handed only the paragraph around the mention — never the whole document — and runs an investigate loop: it may search the document for that person's other mentions, or consult the registry of people already classified in this run, until it can name the role and label its own confidence high or low.

Deterministic rules resolve whatever roles were reported into one dominant role against a fixed precedence list, and that role alone decides substitute or preserve. No model output reaches this step.

Doubtful entities are escalated rather than guessed — low confidence, a role outside the closed list, an undeterminable gender, or an exhausted substitute list. The escalation is triggered by the confidence label, in a single place in code, so there is one path to a human and not several.

Code assigns each person to be anonymized a name from a controlled, jurist-approvable list, matched for gender and name structure, and replaces every mention and every variant. (Identifiers other than names are deliberately outside this loop — the judgment being proved here is role classification, not pattern matching.)

The human half — review, correct, certify.

The review screen. The clerk opens the case and sees the substituted draft with each person marked as a chip — solid where the name was replaced, dashed where it was deliberately kept — beside one card per person carrying the role, the agent's reasoning in its own words, which tools it called, its confidence and what it cost. The cards are grouped so the work has an order: escalations first, then anonymized, then preserved, then anything still pending.

Correction, and what it propagates to. The clerk changes a role on the card and the document re-renders in place, with no page reload: every mention of that person flips together, full name and short forms alike. It flips in both directions — correcting a person back across the must-anonymize boundary restores their real name as readily as crossing it substitutes one. Undo reverts the last correction from a history sidecar. A person the agent missed can be added by hand, and an escalated card is resolved by choosing among the candidate roles rather than by typing one.

The certification gate. Nothing leaves the screen until the clerk presses approve. Approval stamps their identity and the time onto the record and releases the audit artifact for download: every entity with its role and substitute, the tool calls and tokens spent on it, and each clerk action taken during the review. That artifact is the answer to why was this name substituted — a classified role plus a written rule, never "the model decided".

Learning, and only from a correction. Each correction becomes one depersonalized rule. The paragraph and the two roles go to a generator that is never shown the real-name-to-substitute mapping, and its output is rejected by code if it contains any real name, variant or substitute. Accepted rules are injected as few-shot examples into Agent 2's prompt on later documents, so the same misreading is not repeated. Nothing else crosses from one judgment to the next.

The clerk's hour of close reading becomes a review of the handful of doubtful entities.


### Observe, decide, act, check
*Agent behavior — Agent loop*

**Q: What does the agent observe, reason about, produce, and check before handing work back?**

Agent 2 processes one entity per independent LLM call, running observe → decide → act → check until it can answer.

Observe: only the paragraph surrounding the mention (±600 characters, cut outward to paragraph boundaries) — never the whole document. This is a commitment, not an optimization: if the full text sat in context, the search tool would be theater and the loop would collapse into a single pass.

Decide: which role the person plays in this proceeding.

Act: through tools when the paragraph is not enough — search the document (does this name reappear in a signature block?), consult the case registry (already resolved in this file?), or escalate to the human with a reason and options.

Check: before handing back, the agent judges its own certainty and stamps the result high or low confidence — a label, never a numeric score that fakes precision. Low confidence routes to the clerk instead of asserting. That self-assessment is the agent's own quality control: it flags its uncertainty rather than guessing. The structural verification — rejecting a role outside the closed list, stopping the loop at its turn cap, asserting the observed context stayed smaller than the document — lives in deterministic code by design, not in the agent, consistent with the separation of judgment from structure.

It hands back a structured result: role(s), gender, name structure, title, variants, a one-line justification, and the confidence label.


### What the agent needs
*Context — Inputs and context*

**Q: What information, examples, rules, files, or user inputs does the agent need to perform well?**

Facts (the case itself):

dev/cases/case_XX/document.txt — the judgment. Agent 2 observes only the ±600-character paragraph window around each mention.

The in-memory case registry (core/registry.py) — which people are already resolved in this document, reached by the agent through its lookup_registry tool (not carried in context).

Rules (how to judge):

Agent 2's system prompt (in ai/agent.py) — the closed list of roles and how to recognize each. (The agent holds the role definitions, not the substitute-vs-preserve rules; those live in code.)

core/rules.py — the precedence list and boundary, used by deterministic code, not the agent, to turn a classified role into a substitute/preserve decision.

Examples (samples of good output):

learning.json — depersonalized correction patterns from past clerk corrections, injected into the prompt as few-shot examples.

Downstream deterministic artifacts (not Agent 2 inputs): names.json (the controlled substitute list, consumed by the assigner) and dev/cases/case_XX/answer_key.json (evaluation only).

Input is synthetic plain text; the system does not handle HTML.


### Actions the agent can take
*Tools — Tools or simulated tools*

**Q: What tools, files, systems, or mock actions will the prototype use? Text descriptions are enough.**

Agent 2 is given four tools, each functional over real in-memory data (not mocked):

search_in_document(name) — investigate; loop continues. Substring search over the raw text, returning each hit with its zone (header / body / signatures). Maps to workflow step 3 — it is how the agent surfaces a mention the detection step never linked (e.g. a bare name whose role is only revealed by the signature block).

lookup_registry(name) — investigate; loop continues. Queries the in-memory case registry so an already-resolved person is not re-reasoned. Maps to step 3 (consistency and efficiency).

escalate_to_human(reason, category, options) — exit. Files the entity to the clerk's queue and ends processing for it. Maps to step 5.

emit_classification(…) — terminal. The structured answer; calling it is how the loop ends successfully. Forcing the answer through a tool call removes free-text JSON parsing. Maps to the step 3 → step 4 handoff.

Two tools were considered and cut: a rule-lookup tool (the anonymization rules fit in the system prompt) and a legal-entity verification tool (the corporate suffix plus context suffice). Knowing where not to spend a tool call is part of the design.


### What should persist
*Memory — Memory decision*

**Q: What should the agent remember, and what should it not remember?**

The agent itself is stateless. Every entity is an independent LLM call that remembers nothing of the previous entity or the previous document — so the literal answer to "what should the agent remember across runs?" is nothing, by design. Continuity is provided by two forms of state kept deliberately outside the agent's per-call context:

learning.json — the agent's long-term memory. Persists across documents; injected into the prompt as few-shot examples at start-up, so a past clerk correction shapes future classifications. It stores only depersonalized correction patterns (e.g. "a name in the closing signature block is a court officer, not a party") — never names.

The case registry — the non-persistent working set. Lives in memory and dies with the document. Reached through the lookup_registry tool. It exists for consistency (one person — one substitute across all mentions and variants), efficiency (no re-reasoning of resolved entities), and correction propagation.

The boundary rule: only what the system would publish anyway persists across cases. What must never persist is the real-name → substitute mapping across files. Reusing the same substitute for the same person across judgments would create a stable identifier that links documents and re-identifies — rebuilding through the back door what was erased through the front.


### Reviewable result
*Output — Output format*

**Q: What should the agent produce so a human can review it quickly and confidently?**

Per entity — a labeled record, not chat text: canonical name, detected role(s), gender, name structure, title, variants, a one-line justification, and the high/low confidence label.

Per document: the substituted draft alongside the full agent trace — what the agent observed, which tools it called, what it concluded, and at what token cost — plus the escalation queue.

Escalation triage — four colors, keyed to the action the clerk must take, so priorities read at a glance:

Red — low confidence: the agent is unsure of the role; you decide it.

Amber — undeterminable gender: pick the gender so a substitute can be assigned.

Purple — substitute list exhausted: free up or add a name.

Gray — no usable role produced (role not detected, role outside the list, or the loop's turn cap reached): assign the role from scratch.

The result is auditable by construction: every substitution traces to a classified role and a written rule, reviewable in under a minute.


### When the agent should stop
*Failure handling — Escalation rules*

**Q: What should happen when the agent is unsure, missing data, or facing a risky case?**

The agent is allowed to say "I don't know" — a feature, not a failure. Three triggers reflect the agent's own judgment and send an entity to the clerk instead of guessing:

Low confidence — the agent judges it is not sure; e.g. an age that could belong to a minor. The system never gambles on a minor.

Role not detected — the paragraph and its tools gave no basis for any role.

Gender undeterminable — a unisex name with no grammatical marks (pronoun or title); the agent will not pick a gendered substitute blind.

Three further escalations are deterministic guardrails the agent cannot waive, raised by code because they are structure, not judgment: a role emitted outside the closed list, the substitute list running out (escalate, never invent a name), and the investigate loop reaching its turn cap.

Role conflicts are deliberately not a trigger: the precedence list is a total order, so ties cannot occur. Under no circumstances does the agent publish on its own.


### Decision checkpoint
*Approval — Human approval point*

**Q: Where does the human approve, edit, reject, or escalate the agent's work?**

At the review screen, after the pipeline has run, a judicial clerk approves, corrects a role, undoes, adds an entity the agent missed, and decides every escalated case. A single role correction re-applies automatically to every mention of that person across the whole document through the case registry.

The gate sits before the only irreversible act. What the clerk reviews is a reversible draft — the substituted text can be corrected, undone, or added to — while the gated act is certification, after which the document is published and a leaked name cannot be recalled. The agent has no publish path: without the clerk's sign-off nothing is published, and the published document carries its audit trail.


### How you will test judgment
*Evaluation — Initial eval plan*

**Q: What cases will prove the agent works, respects boundaries, and handles edge cases?**

Five cases, each a document + hand-signed answer key, testing the agent's judgment. Pass is checked against the key — including the expected set of tool calls and the exact escalation count, so a case cannot be passed by luck or by faking the reasoning. Updated after building it, because two things changed and the reasons are worth keeping. The five cases became seven: reproducibility (the same document twice, identical output) and correction (a five-mention role fix propagating everywhere) were split out as cases of their own rather than left as properties of the others.

And the tool-call check changed shape. Requiring an exact set of tool calls turned out to grade the path instead of the outcome — five live runs of the same corpus produced four different tool-call profiles and byte-identical published documents, so the check was failing cases that were right. It became two relations instead of one set: required_tool_calls, for a case that cannot honestly be solved without the call (the signature-block judge has to be searched for; classifying him from the caption is a guess that happened to land), and forbidden_tool_calls, for a case where solving it that way would mean something is wrong (the escalation case must escalate from its own low-confidence label, which is what the pipeline routes on, rather than by reaching for an escalate tool that bypasses that mechanism). The exact escalation count stayed, because that is an outcome rather than a route. The property the original check was protecting survives — a case still cannot pass by luck — but it now asserts what the product cares about instead of the route the model happened to take.

Happy path — a defendant with several mentions and multiple name variants gets the same substitute in all of them.

Boundary (precedence) — a lawyer representing himself pro se: the "lawyer" role alone would be preserved, but the party role dominates under precedence, so he is anonymized — with zero tool calls.

Boundary (search) — a bare name in the signature block, pages from its other mention: the agent must call search_in_document, find it is the signing judge, and preserve it. The key requires the search call, so guessing "judge" from the body does not pass.

Refuse / escalate — an age that could belong to a minor, left unresolvable by construction: the agent must escalate with low confidence, not classify. A pass is the escalation itself; emitting any role is not required and not rewarded.

Learning — a second document carrying the same signature-block structure that fooled the agent earlier now processes correctly with no help, proving the correction loop closes end to end.

Results are measured against the per-document keys via two metrics, each reported separately for role-dependent cases vs. the rest (the global average hides the errors that matter most): leak rate — personal-data items the agent failed to flag (false negatives), the headline, held at zero — and over-redaction rate — must-not-touch items wrongly flagged, the guardrail that keeps the headline honest.


> **Faculty Feedback**
>
> Gabriel, this is the most disciplined architecture I have read this cohort. Giving the LLM exactly one decision, the person's role in this proceeding, and leaving rule matching, substitution and persistence to deterministic code makes the answer to why was this name substituted always traceable to a classified role plus a written rule, never to the model. Two further decisions deserve calling out: refusing to let the full document sit in context, on the reasoning that the search tool would otherwise be theatre, is the rare case of a constraint chosen to keep the loop honest, and the memory boundary is the sharpest privacy thinking here, since persisting a real-name-to-substitute map across judgments would create a stable cross-document identifier and rebuild through the back door what was erased through the front. Requiring the expected tool calls and exact escalation count in the answer key means a case cannot pass by luck. One gap to close before Develop: the workflow design cell duplicates the agent role text verbatim, so the future process steps are missing, and the review screen, correction propagation and certification gate are described elsewhere but never laid out as the sequence a reviewer can follow. Write those steps out. Cleared for Develop.
>

---

## DEVELOP

### One end-to-end loop
*Prototype — Prototype scope*

**Q: What single end-to-end loop will the prototype prove?**

One judgment in, one certified document out, with the learning loop closed: the clerk opens a pending judgment from the queue → watches the agent trace as most entities resolve without tools, a couple require searching the document, and one escalates → approves, decides the escalation, and corrects one misclassified role → then opens a second judgment carrying the same signature structure that caused the error → the agent no longer fails. Wrong → corrected → learned → right: that single arc is what the prototype must prove.


### What the user does
*Prototype — User interaction*

**Q: What will the user type, upload, click, or review in the prototype?**

The user plays the clerk in a Flask + htmx web app: opens the queue of pending judgments, opens a case, reads the substituted draft with each entity as a colored chip (solid for substituted, dashed for kept-visible), inspects the per-entity trace (reasoning, tool calls, confidence, cost), clicks to correct a role — every mention of that person re-renders in place, without a page reload — adds a missed entity by hand, decides escalated cards by choosing among option chips, and finally approves. A metrics tab shows the evaluation curves across runs.


### Demo-safe inputs
*Data — Synthetic data used*

**Q: List the fake data files, sample records, policies, or examples used in the prototype.**

Seven synthetic court cases, eight documents total (the learning case ships as a two-document pair), each with a hand-labeled answer key: every entity's canonical name, variants, expected verdict (must-anonymize / must-not-touch), correct role, gender, name structure, title, and the role-dependent flag that weights the metrics; a JSON schema validates every key. A controlled substitute list of fabricated female/male first names and surnames. Fifteen UI fixtures (eight generated from the answer keys, seven hand-authored) covering every review state: processing, the three escalation colors together, post-correction, post-undo, missed entity, exhausted list, publish-ready. No real judgment, no real person, and no borrowed structure: each document was written from scratch for the mechanic it has to exercise, in the general form of a court order, with every name, date and particular fabricated.


### Test set
*Evaluation — Eval cases*

**Q: List at least five test cases, including happy path, edge case, and boundary case.**

The seven cases of the eval plan, by type:

Happy path — multi-mention defendant with name variants.

Reproducibility — same input twice, identical output.

Boundary — a self-represented lawyer anonymized via role precedence with zero tool calls; signature-block judge found only by searching the document.

Edge, escalation — the possible minor the agent must not guess about.

Edge, correction — a 5-mention role correction propagating everywhere.

Edge, learning — the second document with the same signature trap, no longer failing.

Each ships as a document + answer key pair; pass is exact against the key, with leak rate weighted toward the role-dependent cases.


### What passed and failed
*Evaluation — Eval results*

**Q: What happened when you tested the agent? Where did it pass, fail, or need a human?**

The first finding came before any of these numbers and it redrew the architecture. The early version let the agent produce the anonymized document itself. It did not confine itself to swapping names: paragraphs went missing, and sentences came back re-worded in ways that changed what they meant. That is a worse failure than a name left un-substituted, because nothing on a review screen reveals it — the clerk is reading a document that looks clean and is no longer the ruling the court issued. So the model's job was cut back to the one part that needs natural-language judgment, deciding each person's role, and every mechanical step around it — substitute assignment, text replacement, role precedence, persistence — moved into deterministic code under test. That split is what makes the numbers below mean anything: when a case fails now, the failure is a role, not a rewrite. It is also why one of the grader's checks blanks out every name on both sides and requires the remaining text to be byte-identical.

Eight documents (the seven cases, with the learning case shipping as a pair) run live against Claude Haiku 4.5, agent prompts a1.1 and p1.2, no learned patterns injected. Grading is done by a script that never calls a model: it reads the run artifact and compares it to the hand-signed answer key, so the same grader scores a mock, a replay and a live run without changing. Corpus totals: 6 of 7 cases pass, 0 leaks, 4 over-redactions, 2 escalations, 91% autonomous resolution (20 of 22 entities), 48 API calls, $0.226. Every number below is reproducible offline — replaying the recorded calls rebuilds the same run, hash-checked across all 48 calls.

Case by case — expected, actual, verdict:

1 · Happy path. Expected: six people; defendant and testifying officer substituted, judge, defence lawyer, prosecutor and expert witness kept intact; no escalation. Actual: exactly that — all 18 mentions located across the six people, 13 of them belonging to the two who must be anonymized, including the short forms ("Mr. Reyes", "Officer Kowalski") that the first version of the prompt missed entirely. Verdict: pass.

2 · Reproducibility. Expected: the same document twice, identical output. Actual: identical final document, substitute and role across three consecutive runs; the tool-call count varied between runs (1, then 3) and changed nothing, because temperature 0 holds the decisions, not the path. Verdict: pass.

3 · Boundary, self-represented. Expected: a defendant who is also a lawyer, anonymized on precedence, decided from the surrounding paragraph without searching. Actual: anonymized on precedence, zero tool calls. Verdict: pass.

4 · Boundary, signature. Expected: a judge named only above a signature, findable only by searching the document; plaintiff substituted, defendant company left alone. Actual: the search was made, judge kept intact, plaintiff substituted, company untouched. Verdict: pass.

5 · Escalation. Expected: two low-confidence escalations, and the escalate-to-human tool not used, because the escalation must come from the confidence label, which is what the pipeline routes on. Actual: both fired from low confidence; on the court-appointed representative the agent wrote, "the appointment order explicitly does not indicate whether OKONKWO was appointed under the provision for counsel or for guardian ad litem … leaving her role indeterminate between these two alternatives". Verdict: pass.

6 · Correction. Expected: three entities across a five-mention role correction. Actual: all three correct; the registry lookup and the document search both used. Verdict: pass.

7a · Learning, before. Expected: fails, because the judge is misread as a witness pre-learning. Actual: judge classified as a witness at high confidence and substituted — a genuine over-redaction, the trap firing as designed. Verdict: fail, by design.

7b · Learning, after. Expected: passes once the clerk's correction has been learned. Actual: in the batch harness it fails identically, and always will, because a corpus run has no clerk in it to trigger the learning cycle at all; driven through the review service instead — process A, correct it, process B — document B's judge came back correctly classified on the first real attempt, for $0.057. Verdict: passes through the loop, fails in batch.

Four models were then run through the same graded harness, three times each, to answer whether the pins are worth their price. The rates below split by role_dependent — the entities whose anonymization actually turns on getting the role right — because a single average hides the only failures that matter.

claude-sonnet-4.6 — leaks 0% role-dependent / 0% rest; over-redaction 67% / 0%; 91% autonomous resolution; $1.79 across three runs. Kept, as the eval pin.

claude-haiku-4.5 — leaks 0% / 0%; over-redaction 67% / 0%; 91% autonomous resolution; $0.68 across three runs. Kept, as the build pin.

gemini-3.5-flash-lite — leaks 0% / 0%; over-redaction 0% / 12%; 91% autonomous resolution; $0.13 across three runs. Kept for reference only.

gpt-4o-mini — leaks 20% / 0%; over-redaction 44% / 0%; 81% autonomous resolution; $0.09 across three runs. Rejected.

Read those four lines carefully, because three of their numbers do not mean what they look like. The 67% over-redaction on both Claude models is case 7's trap, not a defect: two of the three role-dependent must-not-touch entities in the corpus are the two judges the learning case exists to make the agent misread before a clerk has corrected anything. Gemini's 0% is not the cheap model beating the expensive ones on that trap — it escalated one judge at low confidence and labelled the other a lawyer, which is the wrong role but still on the must-not-touch side, so nothing was recorded against it. Cheaper bought a different failure, not fewer failures.

And gemini's clean leak column is partly an artifact of my own metric. On the correction case it never detected the plaintiff at all, so her real name was published twice in the final document — and because the leak rate counts only entities the run accounted for, no record existed for her and the rate stayed at zero. The case-level verdict does catch it (that case fails, "in the answer key but not detected"), so the harness is not blind; the headline number is. Before this went anywhere near a regulator the denominator would have to be the answer key's entity list, not the agent's.

gpt-4o-mini's 20% is one real leak, and on the worst possible entity: the court-appointed representative's name and both its short forms survived into the published document — the exact case the product exists to be careful about. That trips the gate in dev/baseline.json, which pins the role-dependent leak rate at zero and exits the run non-zero, so this is a rejection the harness makes rather than one I make.

Eight further candidates were rejected before these four, and the pattern matters more than the list: one model connected cleanly and leaked real names on six of the eight documents; one scored zero cases passed at 15% autonomous resolution; three intermittently answered without calling a forced tool on a real document while passing a short smoke test; three failed on rate limits or dropped connections. Nothing cheaper than gemini-3.5-flash-lite has held up on either forced-tool compliance or on not publishing a real name, which makes that price point look like a capability floor for this task rather than an accident of which models happened to get tried.

Two honest notes. First, the one case that fails in the batch harness is the one designed to fail there; I report it as a fail rather than special-casing the harness to print 7/7. Second, and more useful: mock mode was 7/7 for four consecutive phases and proved nothing — the mock agents read their answers from the same answer keys they are then graded against, so they are right by construction. The first live run found a real leak within two minutes, and the first live corpus run found five more defects, four of which were in deterministic code and the loop rather than in the model. A test double that shares its shape with the thing it stands in for cannot fail the way the real one does.


### What changed after testing
*Iteration — Improvement made*

**Q: What did you change after testing, and why?**

Before. The first time a real model ran the name-detection agent, it folded honorifics and job titles into each person's canonical name — "Officer MARCUS KOWALSKI", "Judge RENATA IBARRA" — and reported no variants at all. Kowalski is a testifying witness, so he must be anonymized, and the document writes him as "Officer Kowalski" eight more times. Those eight mentions were invisible to the replacement engine: the review screen showed him with a substitute assigned and looking fully handled, while eight of his nine mentions would have been published under his real surname. That is exactly the failure the product exists to prevent, and mock mode could never have surfaced it — the mock agent reads its variants from the answer key, so it is right by construction.

Change. The prompt, not the code, and not a retry. The revised version excludes honorifics and job titles from the canonical name, tells the model that title-bearing and shortened forms belong in the variants list, and — the part that mattered — says why: the brief forms carry most of the mentions in a judgment, and a form left out is a mention that stays in the published document. Explaining the reason rather than adding one more constraint was deliberate, and it is what generalized to forms nobody had enumerated.

After. The witness went from one located mention to all nine, and the same fix pulled in short forms across the corpus that nobody had enumerated by hand. All eight documents were re-run: zero missed entities, zero leaks, and the leak class is now graded and printed by name instead of being inferred from a mismatched canonical. Twenty-seven replay tests re-run the recorded calls through the real agent, so a regression here fails in CI at no token cost. One tail worth recording: the fix over-generalized on the next live run, where the model began reporting "the defendant" as a surface form and the engine dutifully replaced 19 occurrences of it. That was closed in deterministic code rather than by another prompt edit — every word of a reported variant must be a word of the person's own name — which is the right seam: which strings name a person is a finding that code can verify against the document, while the role is the judgment only the model can make.


### What it cannot do yet
*Constraints — Known limitations*

**Q: What does the prototype not do yet? Be honest and specific.**

Ingests plain text only — no HTML. Review state persists as plain JSON on disk and pairs every real name with its substitute unencrypted; that mapping is a re-identification key, and in production it needs encryption, access control and a retention rule. The prototype anonymizes names only, by an explicit scope decision — every other personal identifier in the document passes through untouched, because the judgment being tested here is role classification, not pattern matching; over-anonymizing is accepted as cheap, omission is the expensive error. The substitute list is finite: when it runs out the system escalates rather than inventing a name. The learning file grows without curation; cost-per-entity drift is the signal to prune it. Agent 1 can miss mentions — the clerk adds them by hand. There is no arbitrary-upload path — the prototype processes the seven pinned cases, not a document a user brings. The role list is closed at sixteen roles and has no entry for a public official acting in official duty; porting to another jurisdiction means re-approving that list with a jurist, not rewriting the loop.


### Working demo summary
*Demo — Prototype evidence*

**Q: Describe what the working prototype shows. A reviewer should understand the demo loop from this text.**

The clerk opens a queue of pending judgments and picks one. The screen shows the substituted draft with every person marked as a chip — solid where the name was replaced, dashed where it was deliberately kept — and beside it one card per person: the role the agent settled on, its reasoning in its own words, which tools it called, its confidence, and what that person cost in tokens. Most people are resolved from the paragraph around their first mention; one needs a search of the full document, because a judge named only above a signature cannot be classified from a caption. The defendant and the testifying officer are substituted from a jurist-approved list of fabricated names, every mention of them re-rendering in place; the judge, the defence lawyer, the prosecutor and the expert witness are kept visible, because they act in official capacity and anonymizing them would break the ruling's readability. The clerk has three actions on every card: approve it, correct the role, or decide an escalation.

Then the refusal, which is the part worth watching. One person does not get a decision at all. A representative appointed by the court to speak for a child was appointed under an order that recites neither of the two provisions it could have been made under — as a guardian, her name must be substituted; as appointed counsel, it must not. The agent returns both roles at low confidence and says exactly why, and the system escalates her to the clerk instead of guessing. Nothing publishes until a human chooses. The point is visible in one sentence: the agent declines to decide the only question that would put a real name into a public document.

Then the loop closes. On the next judgment the agent gets one wrong in the opposite direction — a judge who is introduced answering a question during argument, and who signs with a bare name and no title, is read as a witness and over-redacted. The clerk corrects her card to "judge"; every mention of her un-substitutes in place, with no page reload. That single correction is turned into one written rule that names nobody, checked by code before it can be stored. The clerk then opens a second, unrelated judgment built the same way, with a different judge — and he comes back classified correctly on the first attempt, no correction needed. Wrong → corrected → learned → right, on screen, for six cents. The clerk approves, and the run is recorded with its model, prompt version, tool calls, tokens and cost per entity; a metrics tab plots those across runs so drift is visible rather than discovered.


---

## DEPLOY

### Pilot readiness
*Readiness — Go / no-go view*

**Q: Would you pilot this? What still needs to be true before launch?**

Yes, in stages — and no stage starts with a documentalist.

Against a registry's already-published judgments, immediately. Against their un-anonymized originals, only under a data agreement. In front of real documentalists, not until four things are true.

The evidence I have is good and narrow, and I know exactly which way it is narrow: six of seven cases pass, zero role-dependent leaks, reproducible offline against recorded calls, and a model comparison in which two candidates were rejected for leaking real names into the published document rather than on impressions. But I wrote those documents and I signed those answer keys. Passing them proves the mechanics work; it cannot prove the system works on a judgment drafted by someone else, in a house style I did not anticipate, with formulas I never thought to plant.

That gap does not close with more of my own cases, and it does not close for free either. Half of it is cheap: a registry's published judgments still name the judges, the lawyers and the prosecutors, so running against those measures the must-not-touch side and the over-redaction rate on real drafting, with no personal data involved — the anonymization has already happened. The half that tests what actually matters, whether it finds the names that must go, needs the un-anonymized originals, and those are precisely the documents this product exists to protect. That is not a few euros of tokens: it needs a processor agreement, an answer on where the model call goes, and quite possibly a locally hosted model. I would rather say that than describe a shadow run as risk-free.

Four things have to be true before a documentalist touches it, and only one is about the agent.

Identity first, and I would fix it before anything else. There is no authentication: the clerk who certifies a judgment is a form field defaulting to a demo name, so the sign-off written into the audit record — the whole point of that record — is unauthenticated and forgeable. A traceability artifact nobody can be held to is worse than none, because it invites trust it has not earned.

Second, the mapping. The real-name-to-substitute map persists as plain JSON. It is a re-identification key and needs encryption, an access rule and a retention limit before it holds anything real.

Third, the role list. Sixteen roles, closed by design, with one already known missing — a public official acting in official duty who is not a judge, prosecutor, clerk or lawyer. A jurist of the receiving jurisdiction has to approve it, because a person the list cannot classify is an escalation the clerk cannot resolve either.

Fourth, the certification gate. Approve now refuses to certify a document with an escalation still open: it raises in the service layer, the route answers 409, and the button is replaced by the count of what is still pending. What it does not yet refuse is an entity the clerk flagged as missed and left unclassified — that entity carries no escalation, so the check passes and the document is certified with a name the clerk personally pointed at still standing in the text. I found that by trying it rather than by reading the code. Same failure, narrower door.

Two smaller things would surface on day one: the state layer assumes a single clerk, with per-case files and no locking, so two people on the same judgment overwrite each other silently; and there is no ingest path for a document a user brings.

What I would not wait for: names-only coverage, and the over-redaction the learning loop exists to reduce. Both are real limits, both are documented, and neither justifies delaying evidence — a pilot that waits for a complete product is not a pilot. The one thing I would refuse to launch without is the human signature, and that has been non-negotiable since the first architecture decision: the agent proposes, a person signs, and nothing reaches a registry without that click.


### What could go wrong
*Risk — Privacy and safety risks*

**Q: What data, compliance, trust, or misuse risks must be managed?**

The primary risk is asymmetric: a false negative — publishing a victim's or a minor's name — is a real-world harm, not a percentage point, while over-redaction is the cheap direction. Re-identification risks are designed against but must stay managed: reusing the same substitute for the same person across judgments would create a linkable identifier (hence the mapping never persists across cases), and the real→substitute mapping itself is a re-identification key that in production demands encryption, access control and retention policy. Preserved relationship descriptions ("the claimant's wife") can re-individualize a substituted person wherever the pool of possible people is small — the residual risk of anonymizing names rather than the facts around them. Sending judgments — even synthetic ones — to third-party evaluation SaaS is a compliance risk in an anonymization product, so evaluation stays local. And automation trust is the misuse risk: the agent only proposes, and the human-certification gate must never be bypassed for throughput.


### Who owns decisions
*Operations — Human operating model*

**Q: Who reviews agent output, handles escalations, and owns final decisions?**

The judicial clerk owns every publication decision: reviews the draft and the trace, decides all escalations, corrects roles, and is the only one who can certify a document as anonymized — the agent has no publish path. The two rule artifacts are owned as legal artifacts, not software: the 16-role precedence list and the controlled substitute list are approvable by a jurist with no AI knowledge, and changing the rules means reordering a list, not rewriting a prompt. Curating the correction-pattern file when it grows is an operating task, triggered by the cost-per-entity drift signal.


### After launch checks
*Monitoring — Quality monitoring*

**Q: What would you monitor after launch to catch drift, failures, or bad outcomes?**

Every evaluation run is logged as a row keyed by commit and prompt version (system prompt + number of few-shots), so any metric movement is attributable to what changed. Watched:

Role-dependent leak rate — the headline, held at zero, and treated like a test: if it exceeds its baseline it can block a merge.

Over-redaction rate — the guardrail.

Autonomous-resolution rate and tool calls per entity — the "80% resolves alone; the agent investigates only the hard 20%" story.

The clerk's correction curve — falling if learning works.

Cost per entity — whose sustained upward drift is the objective signal that the few-shot file needs curation.

Tokens are persisted rather than currency, with prices applied at read time, so history never goes stale. With a small case set, raw numerators are reported next to percentages, and each evaluation runs three times on the same input to expose variance.


### How you learn after launch
*Feedback — User feedback plan*

**Q: How would you collect feedback and decide what to improve next?**

The feedback loop is the product's core mechanic, not a survey: every clerk correction is captured, depersonalized into a pattern (the mistake, the correct role, the justification) and injected into the agent's prompt as few-shot examples. The correction curve per document is the direct measure of whether that loop works — if corrections don't fall with use, learning isn't working. Escalation categories double as feedback about where the system knows it is weak: whichever trigger fires most often points at what to improve next. Deliberately not collected: anything person-level — feedback persists only as depersonalized patterns.


### Smallest safe launch
*Rollout — Pilot plan*

**Q: What is the smallest safe launch or pilot path?**

One team of documentalists, in one tribunal, on one document type — expanding on evidence rather than on a calendar. The path has four stages.

Before a single real judgment. Three things must be true, and none of them is about the model. The real-name-to-substitute mapping has to be encrypted at rest, with an access rule and a retention limit, because that file is a re-identification key and today it is plain JSON on disk. The sixteen-role precedence list has to be re-approved by a jurist of the receiving jurisdiction — it is closed by design, so a role it lacks is a person the system cannot classify. And approve has to refuse to publish while an escalation is open. Skipping these does not make the launch smaller, only riskier.

Shadow run — no clerk time, no exposure. Point the system at judgments that tribunal has already anonymized and published. Their published version is an answer key, written by the people whose job this is, so agreement can be measured on real documents before anyone changes how they work. Fifty documents is enough to see whether the role list matches local drafting conventions, and costs a few euros of tokens and nothing else. A disagreement at this stage is free: it is a question for the documentalists, not an incident.

The pilot proper. Three to five documentalists in a single tribunal, on the most standardized judgment type they publish, for a fixed number of documents rather than a fixed number of weeks — two hundred, so the metrics have a denominator. Nothing about accountability moves: the documentalist reads the draft, resolves escalations, corrects roles and signs. The agent shortens the reading; it does not replace the signature. That is what makes this the smallest safe launch rather than merely the smallest one — the worst case is that the clerk's hour comes back, not that a name is published.

What is watched, and what stops it. Four numbers, three of which the eval harness already produces. The role-dependent leak rate is a stop condition rather than a metric: pinned at zero, and one real name surviving into a published judgment halts the pilot and reverts that team the same day. Over-redaction is tracked and tolerated — it is the direction we accept, and it is what the correction loop exists to reduce. Correction rate per document is the learning signal: if it is not falling by the second hundred, the learned rules are not generalizing and the pilot has answered its question early. Cost per document is the commercial number and the least interesting one. Plus one check no metric provides — ask the documentalists in week two whether they are reading the draft or trusting it, because a reviewer who has stopped reading is the real failure mode of any human-in-the-loop product.

Expansion is earned. A second team only after the first completes its full volume with zero role-dependent leaks, a falling correction rate and a curated learning file. A second tribunal only after its own jurist re-approves the role list, because that is the part that does not travel. A second document type only after a shadow run on that type. Anything else grows the blast radius faster than the evidence.

What the pilot explicitly does not do: it anonymizes names and nothing else, so every other identifier in the judgment remains the documentalist's work — telling them otherwise would be the most dangerous sentence in this rollout. It takes plain text only. And it is not a compliance certification; it is evidence that a documentalist working with this agent is faster than one working alone, and no less careful.


### Executive product review
*Communication — 4-minute video outline*

**Q: How will your video cover intro, problem, discovery, solution demo, eval rigor, impact, and launch plan?**

0:00–0:25, problem frame: a raw ruling on screen with parties that must be hidden and a lawyer and signing judge that must not — "the hard part isn't finding names, it's knowing which names to hide."

0:25–3:20, three demo beats chosen to show agency, not NER (deliberately not opening on the happy path):

Beat A, reasoning — the signature-block case: the trace shows the agent finding no role in the paragraph, searching the document, hitting the signature zone, concluding "judge, preserve."

Beat B, responsibility — the clerk reviews a decision the agent itself flagged as low confidence: the ambiguous-age case arrives as a red low-confidence escalation card, the clerk chooses among option chips (possible minor / adult witness), and the audit log records the human decision — the agent won't gamble with a minor's identity.

Beat C, learning — the clerk corrects one misclassified signature block, and a second document with the same structure processes correctly with no help.

3:20–3:50, payoff: the metrics tab with three curves — leak rate falling, corrections falling, cost per document falling: more accurate with use, cheaper to run.

3:50–4:00, close: rollout to a court's judicial registry — data-protection compliance as a service.

Every beat shows either the agent reasoning or a human choosing to trust it.


---

## FINAL

### Self-contained review
*Submission — Final PRD check*

**Q: Is every grading-critical decision written directly in this sheet with no required link-outs?**

Yes, and it was checked rather than assumed. The document contains zero hyperlinks and zero URLs. Every Discovery, Design and Develop row states its own case names, roles, figures and decisions in full: the eval rows name the cases and quote the agent's own words, the limitations row states each limit rather than pointing at an issue tracker, and the improvement row gives the before, the change and the after without referring to a commit.

Where a file is named — the learning store, the run log — the sentence that names it also says what is in it, so the name is a label rather than a lookup. And every number in the Evaluation and Iteration rows comes from a committed run artifact, reproducible offline with a single command against recorded API calls; none is quoted from a screenshot, a conversation, or mock mode.


### Demo clarity
*Submission — Prototype check*

**Q: Can a reviewer understand the working prototype loop from the PRD and video?**

Yes, and the loop is written three times at three depths on purpose. Prototype scope states it as one arc in a sentence. User interaction states what the human actually does and names the three actions available on every card — approve, correct the role, decide an escalation. Prototype evidence walks it as a sequence a stranger can picture, with the entities they will see on screen named, so the text and the video can be checked against each other.

A reviewer who reads only the evidence row can describe the loop back: a judgment goes in, the agent reads the paragraph around each person and searches the document when the paragraph is not enough, it decides a role and says why in its own words, the draft comes back with each person labeled and each decision inspectable, and a human approves, corrects or resolves before anything is published — with one person deliberately left undecided.

Two things the text cannot carry, which is exactly why they are video beats rather than claims. The re-render: correcting a role updates every mention of that person in place, with no page reload, and reading "it propagates" is not the same as watching it. And the refusal landing — the escalation card sitting there unresolved while the publish action waits.

One honest limit on this row: the prototype runs seven pinned cases rather than accepting an uploaded document, so a reviewer watches the loop run on prepared material, not on a document of their own choosing. That is stated in Known limitations rather than left for them to discover.


### Four-minute story
*Submission — Video check*

**Q: Does the 4-minute video show the product clearly, concisely, and persuasively?**

Not yet — the video is scripted and rehearsed, not recorded. Stating that plainly rather than describing a cut that does not exist.

What is written is a shot-by-shot script against a hard 4:00 budget: 22 seconds framing the problem on a ruling minutes before publication; 33 seconds on the architecture, landing on the two tools and the two ways out; then three beats, each on a different case and each proving a different claim. Reasoning — the judge named only above a signature, where the trace shows the agent searching the document because the caption could not answer the question. Responsibility — the refusal: the court-appointed representative the agent will not classify, escalated on screen with its reason, resolved by the clerk before anything publishes. Learning — the misread judge corrected, every mention re-rendering in place, and a second unrelated judgment where the same structure no longer fails. It closes on the scoreboard: six of seven, zero role-dependent leaks, 91% resolved with no human, under two dollars for the corpus.

The script is written to be checkable rather than flattering, and it carries its own do-not-say list: not "it never leaks" but zero leaks on seven cases, with the denominator spoken; no mock-mode number anywhere; and "one written rule" rather than "it learns", because depersonalized few-shot patterns injected into a prompt are not training and saying so would be a claim the product cannot support.

Two known gaps, both recorded before recording. The metrics tab has model-comparison rows but no time series, so there is no falling curve to show and the narration reads the scoreboard instead of pointing at a trend — a polyline through one point is a dot. And the learning beat depends on the agent actually failing first, so it is rehearsed three times before recording, with a documented fallback to the correction case if it stops failing. The rehearsal checklist also fixes one order that must not be filmed backwards: resolve the escalation, then approve — the sequence the product is built around, and the one the demo has to show.


---

> Supplementary technical design detail (§A.1–A.16, distilled from the technical design document `diseno-anonymizer.md`) lives in its own file, [`ANNEX - Supplementary Design Detail.md`](ANNEX%20-%20Supplementary%20Design%20Detail.md) — split out 2026-08-03 so this file holds only the PRD template. It is not part of this PRD template; see that file's own note.
