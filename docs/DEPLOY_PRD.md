# Deploy PRD — 7 rows + 3 FINAL checks

Written for the Deploy Companion's `DEPLOY_PRD_TEMPLATE.md` shape. Every row below is a
condensed, reformatted version of Gabriel's own answers already on record in
[`docs/PRD - Anonymizer - Product Faculty.md`](PRD%20-%20Anonymizer%20-%20Product%20Faculty.md)'s
DEPLOY section — nothing here changes his substance or invents a new position; this file
exists so the 7 rows a grader expects are in one place, self-contained, without a required
link-out. Numbers cited (leak rates, costs, corpus size) are the ones already recorded in
[`PROGRESS.md`](../PROGRESS.md) and `dev/runs.csv`.

---

## 1 · Go / no-go view

**Yes, in stages — and no stage starts with a documentalist.** Against a registry's
already-published judgments: immediately. Against un-anonymized originals: only under a
data agreement. In front of real documentalists: not until four things are true.

The evidence is good and narrow. Six of seven cases pass, zero role-dependent leaks,
reproducible offline against recorded calls, and two rejected model candidates for
leaking real names — not on impressions. But those are Gabriel's own documents and
answer keys. Passing them proves the mechanics; it cannot prove the system holds on a
judgment drafted by someone else, in a house style not anticipated.

Four gates, only one about the agent itself:
1. **Identity** — there is no authentication; the clerk sign-off field defaults to a demo
   name, so the audit record's whole point (accountability) is currently unauthenticated.
2. **The mapping** — the real-name-to-substitute map persists as plain JSON; it is a
   re-identification key and needs encryption, an access rule, and a retention limit.
3. **The role list** — sixteen roles, closed by design, with one known gap (a public
   official acting in official duty who isn't judge/prosecutor/clerk/lawyer); a jurist of
   the receiving jurisdiction has to approve it before a pilot.
4. **The certification gate** — approve already refuses to certify with an open
   escalation, but not yet an entity the clerk flagged as missed and left unclassified.

What would **not** block a pilot: names-only coverage, and the over-redaction rate the
learning loop exists to reduce — both real, both documented, neither worth delaying
evidence over. The one non-negotiable since the first architecture decision: the human
signature. The agent proposes; nothing reaches a registry without a clerk's click.

## 2 · Privacy & safety risks

The primary risk is asymmetric: a false negative — publishing a victim's or a minor's
name — is real-world harm, not a percentage point; over-redaction is the cheap direction
and the one this system is tuned to prefer. Re-identification is designed against but
stays a managed risk: the same substitute is never reused for the same person across
judgments (the mapping never persists across cases), and the mapping itself is a
re-identification key that in production needs encryption, access control, and a
retention policy. Preserved relationship descriptions ("the claimant's wife") can
re-individualize a substituted person when the pool of possible people is small — the
residual risk of anonymizing names rather than the facts around them. Evaluation stays
local rather than routed through third-party SaaS, since sending judgments — even
synthetic ones — off-premises is itself a compliance risk for an anonymization product.
Automation trust is the misuse risk: the agent only proposes, and the human-certification
gate must never be bypassed for throughput.

**This capstone is synthetic end to end** — every document, name, and case number is
fabricated. A real pilot would require a formal privacy review first, on top of the four
go/no-go gates in row 1.

## 3 · Human operating model

Deliberately **one role, not three**: operator, escalation owner, and decision owner are
the same person — the judicial clerk working a case. There's no separate escalation desk
or sign-off tier by design, because splitting the decision from the person who reads the
document is exactly the diffusion of accountability the human-in-the-loop gate exists to
prevent. In the pilot (row 6), that role is staffed by three to five documentalists in one
tribunal, each working their own queue.

The two rule artifacts are owned as legal artifacts, not software: the 16-role precedence
list and the controlled substitute list are approvable by a jurist with no AI knowledge —
changing the rules means reordering a list, not rewriting a prompt. Curating the
correction-pattern file as it grows is an operating task, triggered by the cost-per-entity
drift signal in row 4, not a fixed weekly ritual — there is no meaningful weekly cadence
at 200-document pilot volume.

## 4 · Quality monitoring

Every evaluation run is logged as a row keyed by commit and prompt version, so any metric
movement is attributable to what changed. Watched, with thresholds:

- **Role-dependent leak rate** — the headline, held at **0%** (current: 0/9 across the
  accepted N=3 Sonnet run). Treated like a test: exceeding baseline blocks a merge.
- **Over-redaction rate** — the guardrail, tracked and tolerated (currently 67% on the
  one case that hasn't seen its correction — see `PROGRESS.md`'s Phase 8 entry).
- **Autonomous-resolution rate + tool calls per entity** — currently 91% (20/22): the
  "agent investigates only the hard 20%" story, with a floor before it's investigated.
- **The clerk's correction curve** — should fall if learning is working; flat or rising
  is a stop-and-look signal, not an automatic halt.
- **Cost per entity** — sustained upward drift is the trigger for curating the few-shot
  learning file (currently $1.79 for the full 7-case corpus, 136 calls).

Tokens are persisted rather than currency, with prices applied at read time, so history
never goes stale. With a small case set, raw numerators are reported next to percentages,
and each evaluation run repeats three times on the same input to expose variance.

## 5 · User feedback plan

The feedback loop is the product's core mechanic, not a survey layered on top: every
clerk correction is captured, depersonalized into a pattern (the mistake, the correct
role, the justification — never a name, enforced by code before it can be stored) and
injected into the agent's next prompt as a few-shot example. The correction curve per
document (row 4) is the direct measure of whether the loop works. Escalation categories
double as feedback about where the system knows it is weak — whichever trigger fires most
often points at what to improve next. Deliberately **not** collected: anything
person-level. Feedback persists only as depersonalized patterns, ever.

Who acts on it: the same clerk role from row 3, on the cost-per-entity drift signal from
row 4, when curating the learning file — there's no separate feedback-review committee at
this scale.

## 6 · Pilot plan

**One team of documentalists, one tribunal, one document type — expanding on evidence,
not on a calendar.** Four stages:

1. **Before a single real judgment**: the three go/no-go gates that aren't about the
   model (encrypted mapping, jurist-reapproved role list, approve refuses on any open
   escalation — see row 1).
2. **Shadow run** — no clerk time, no exposure. Run against judgments that tribunal has
   already anonymized and published; their published version is a free answer key.
   **Fifty documents**, a few euros of tokens, nothing else.
3. **The pilot proper** — **three to five documentalists**, one tribunal, the most
   standardized judgment type they publish, for **two hundred documents** (a fixed
   volume, not a fixed number of weeks, so the metrics have a real denominator). Nothing
   about accountability moves: the clerk reads, resolves, corrects, and signs.
4. **What stops it**: the role-dependent leak rate is a stop condition, not a metric —
   one real name surviving into a published judgment halts the pilot and reverts that
   team the same day. Over-redaction is tracked and tolerated. Correction rate not
   falling by document 100 answers the pilot's question early (the learned rules aren't
   generalizing). Plus one check no metric provides: ask the documentalists in week two
   whether they're reading the draft or trusting it.

**Explicitly out of scope for this pilot**: every identifier except names (still the
documentalist's own work) and any document that isn't plain text. Expansion — a second
team, a second tribunal, a second document type — is earned only after the prior stage
clears with zero role-dependent leaks and (for a new tribunal) its own jurist
re-approving the role list.

## 7 · Video outline (4:00, hard cut)

The video is a screen recording of the real, running app (`ANONYMIZER_MODE=live`) — not
this static demo link, which exists for the live-URL requirement (row-1-adjacent: see
`index.html`). The full rehearsed script, with real recorded UI states verified against
the running app, lives in
[`Presentation/demo-script-v2.md`](../Presentation/demo-script-v2.md); the shape:

| Time | Beat | What's shown |
|---|---|---|
| 0:00–0:35 | Problem frame + system bridge | Raw ruling, two kinds of name, why two agents |
| 0:35–1:25 | **Beat A — reasoning** | A bare name with no role in the body; the agent searches the document and finds it in the signature block |
| 1:25–2:25 | **Beat B — responsibility** | A role that genuinely can't be resolved from the text; the agent escalates instead of guessing; the clerk decides |
| 2:25–3:10 | **Beat C — learning** | Wrong on document A, corrected, learned; right on document B with no help |
| 3:10–3:40 | Payoff | The real scoreboard: 6/7 PASS, 0 leaks, 91% autonomous, under $2 |
| 3:40–4:00 | Close | Rollout framing — data-protection compliance as a service, machine proposes / person signs |

Every beat shows either the agent reasoning or a human choosing whether to trust it —
deliberately not opening on the happy path. Rehearsal checklist (state reset, live-mode
confirmation, three dry runs of Beat C, four backup screenshots) is in
`Presentation/demo-script-v2.md` §6 and `Presentation/verificacion-demo.md`.

---

## The Three FINAL Checks

**FINAL 1 — PRD self-contained, zero required link-outs:** Pass. Rows 1–6 above restate
their substance in full rather than pointing back to the source PRD; row 7's table is
itself the outline, with the full script linked only for rehearsal detail, not for a
grading-critical fact.

**FINAL 2 — A reviewer can understand the working demo loop from the PRD and video
alone:** Pass, once the video is recorded per row 7's script — the beats are chosen
specifically so agency (not NER) is visible without narration explaining internals.

**FINAL 3 — Video ≤ 4 minutes, problem → demo → evidence → launch:** Pending — script is
written and timed to a 580-word, 145-wpm budget (`demo-script-v2.md` §1); the actual
recording and stopwatch check are still Gabriel's own rehearsal task.

**Submission:** PRD sheet shared with faculty as Editor · video uploaded per course page ·
Masterfile row carries both the PRD link and the live product URL.
