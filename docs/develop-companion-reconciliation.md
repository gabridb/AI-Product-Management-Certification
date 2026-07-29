# Develop Companion — reconciliation with this build

**Decision (Gabriel, 2026-07-29):** the course's *Agentic AI Capstone Develop Companion v0.3* is used here as a **grading rubric, not a build script**. The Flask/ports application continues per `docs/anonymizer-implementation-plan-v1.7.md`. The kit's prompts 01–22 are not executed; its completion target and its 8 PRD rows are.

The kit itself is not copied into this repo — it ships its own `CLAUDE.md` and `design/TOKENS.css`, both of which would shadow ours. This file is the only trace it leaves.

---

## 1. What the kit actually grades

Strip the build instructions and the kit asks for six things:

1. One complete loop visible on screen: **input → context → decision + why → labeled output → approve / edit / escalate**.
2. **The refusal**: the boundary case refusing and escalating, on screen, with the reason stated.
3. **Five eval cases** with recorded expected-vs-actual results and honest verdicts.
4. **One improvement**, documented as before → change → after, driven by a failed test.
5. **The 8 Develop PRD rows**, self-contained, no links.
6. Three screenshots: the console with a decided case, the refusal, the eval scoreboard.

Everything else in the kit is scaffolding for a student who has not built anything.

## 2. Kit rules that do not apply here — and why that is safe

| Kit rule | Our position | Risk |
|---|---|---|
| Prototype is one `index.html`, vanilla JS, no build step | Flask + htmx, `core`/`ai`/`dev` ports | None. No PRD row asks how the prototype is packaged; row 2 asks what the user *does*. Ours is already answered in those terms. |
| API key in a settings panel + `localStorage` | `ANTHROPIC_API_KEY` env var, never committed | None — strictly stronger. The kit's rule exists to keep keys out of the file; ours keeps them out of the browser too. |
| Style with the kit's locked `design/TOKENS.css`, pick one of three skins | `design/DESIGN.md` (Wise-inspired kit), resolved 2026-07-21 | None. The kit locks design so PMs do not burn time choosing fonts. That problem is already solved here. |
| Replace the Northstar CSVs / policies with your own | Never used them; `dev/cases/` + `names.json` are the world | None. |
| Exactly five eval cases | Seven (plan v1.7, Appendix C) | None — exceeds. The rubric says "at least five." |
| Stop at the end of Develop, do not deploy | Already the plan's shape | None. |

**One nuance worth keeping.** The kit insists the console show *labeled stages* rather than a chat wall, and that a stranger be able to follow a case through all five without narration. Our review screen is organized by entity bucket, not by loop stage. That is a better clerk tool and a worse demo diagram. Before the video, check the two-minute test on the review screen cold: can a viewer name the input, the decision, and where the human is in control?

## 3. Kit rules that *do* bite

### 3.1 There is no live agent yet — this is the whole gap

The kit's completion criterion #1 is a real `messages.create` producing a decision on screen. Phase 4 closed with **zero API calls anywhere, by design**. Part II (P5 `ClaudeAgent1`, P6 `ClaudeAgent2`) is what closes it, and `PROGRESS.md` already names the two sign-offs that gate it.

### 3.2 The current 7/7 is not evidence, and the rubric knows it

`dev/evaluate.py --cases all --mode mock` → 7/7 PASS. But `MockAgent1`/`MockAgent2` are **derived from the answer keys they are then graded against**. That is a self-consistency check of the pipeline — exactly what P3 needed it to be — and it is worth nothing as an eval result.

The kit is unusually pointed here: *"After section C, if all five evals passed on the first run, say so: untested-looking tables read as untested."* A 7/7 from mocks would read worse than suspicious to a grader who understands what a mock is. **PRD row 5 cannot be written from mock-mode numbers.** It needs P5/P6 output against the signed keys.

### 3.3 The approve gate has no teeth

`approve()` will publish a case with unresolved escalations and pending-classification entities still open — on case 5 that means signing off a document with a minor's real name in it. `PROGRESS.md` records this as deliberate (not in P3's task list, and gating publish changes the demo flow) and calls it "the strongest candidate for the next small change."

Against this rubric it is more than that. The kit's non-negotiable is *"the human gate is real"* and *"nothing is marked complete without one of these clicks."* A demo where the clerk can publish past an unresolved escalation undercuts the exact claim the product is making. It is also, conveniently, a strong candidate for **row 6's documented improvement** if an eval case surfaces it.

### 3.4 Undo is missing from three of four card types

Recorded in `PROGRESS.md` as a known template gap. The kit's human-control criterion is Approve / **Edit** / Escalate, all working. A clerk who corrects an entity out of the Anonymized bucket and then cannot revert is a visible hole in the "human control working" must-show. Purely a template fix; the service, route and history all work and are tested.

### 3.5 PRD row 7 is stale

The *Known limitations* answer still reads: *"Identifier coverage is 3 of ~20 legally relevant types (national ID, phone, plate)"* and *"porting to a different country means new identifier regexes, not a new loop."* Identifier anonymization was **cut from scope entirely on 2026-07-26** — the prototype anonymizes names only. The paragraph also still carries jurisdiction-specific framing ("in a small country").

This is your graded coursework text, so it is flagged, not rewritten. But a limitations row describing a subsystem that does not exist is the kind of thing a reviewer catches.

## 4. The 8 rows, mapped

| # | Kit row | PRD field | Status |
|---|---|---|---|
| 1 | Prototype scope — the one loop | Prototype / Prototype scope | **Answered.** The wrong → corrected → learned → right arc reads exactly as the kit's five stations. |
| 2 | User interaction | Prototype / User interaction | **Answered**, and richer than the kit's three buttons. Name the three actions explicitly (approve / correct / decide escalation) so the rubric's shape is visible. |
| 3 | Synthetic data used | Data / Synthetic data used | **Answered.** Says "Fifteen UI fixtures" — confirm against `dev/fixtures/` after the v1.7 case-set reduction. |
| 4 | Eval cases | Evaluation / Eval cases | **Answered.** Seven cases, happy/edge/boundary all present. |
| 5 | Eval results | Evaluation / Eval results | **Blank — blocked on P5/P6.** See §3.2. Mock numbers cannot fill this. |
| 6 | Improvement made | Iteration / Improvement made | **Blank — blocked on a real failure.** §3.3 is the standing candidate if evals surface it. |
| 7 | Known limitations | Constraints / Known limitations | **Answered but stale.** See §3.5. |
| 8 | Prototype evidence | Demo / Prototype evidence | **Blank, but writable now.** The loop runs end to end on mocks; row 8 describes what a viewer sees, not what model produced it. Only the refusal beat needs checking on screen first. |

Four of eight are done, one is stale, one is writable today, two are genuinely gated on Part II.

## 5. Decisions that are yours

Unchanged from `PROGRESS.md`, restated because they now gate a graded row rather than just a phase:

1. **Sign off the 7 `answer_key.json` files** (`_draft: true` on all). Row 5 is scored against them. Per the authorship-split rule the corrections were proposed by the same model lineage that will be evaluated — this is the last comfortable moment.
2. **Sign off `dev/prices.json`** — the numbers *and* the model pins. The pins are a generation behind, and several current models reject the `temperature: 0` the loop sends on every call. If the pins move, that line moves with them. A wrong pin fails P5 on its first call.
3. **Whether to gate `approve()`** (§3.3) — it changes the demo flow, so it is a product call, not a side effect of a phase.
4. **Whether to update PRD row 7** (§3.5) — your text, your call.

## 6. Route to done

1. Sign off the answer keys and `dev/prices.json`.
2. **P5 — `ClaudeAgent1`.** First real `messages.create`, recorded from its first call.
3. **P6 — `ClaudeAgent2`.** The system prompt. This is what makes rows 5 and 6 answerable.
4. Run the 7 cases live. Record expected / actual / verdict **by hand** — the agent does not grade itself, and neither does its lineage.
5. Take the worst failure, make the smallest fix that addresses the cause, re-run **all seven** (the fix must not break the others). That is row 6.
6. Fix §3.4, decide §3.3, refresh §3.5.
7. Write rows 5, 6, 8. Screenshots: console with a decided case, the refusal, the metrics tab.

Nothing in steps 2–5 departs from plan v1.7. The kit adds no work to Part II; it adds a reason to be honest about what the mock-mode 7/7 does and does not prove.
