# Develop Companion — reconciliation with this build

**Decision (Gabriel, 2026-07-29, reaffirmed 2026-07-31 and 2026-08-01):** the course's *Agentic AI Capstone Develop Companion v0.3* is used here as a **grading rubric, not a build script**. The Flask/ports application continues per `docs/anonymizer-implementation-plan-v1.7.md`. The kit's prompts 01–22 are not executed; its completion target and its 8 PRD rows are.

The kit itself is not copied into this repo — it ships its own `CLAUDE.md` and `design/TOKENS.css`, both of which would shadow ours. This file is the only trace it leaves.

**Verified 2026-08-01** against working tree at `e4e3bc3`. Every claim below was checked against source, templates, or a run artifact — not against `PROGRESS.md` prose. The corpus figures come from `python3 dev/evaluate.py --cases all --mode replay --no-write`, re-run today: **6/7 PASS, 0 leaks, 4 over-redactions, 2 escalations, 91% autonomous resolution (20/22), 48 calls, $0.22568**, hash-checked across all 48 recorded calls. The working tree is substantively clean — `git diff` reports 135 files only because of CRLF churn (20,973 insertions against 20,973 deletions; `--ignore-all-space` leaves 2 files).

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
| Prototype is one `index.html`, vanilla JS, no build step | Flask + htmx, `core`/`ai`/`dev` ports | None. No PRD row asks how the prototype is packaged; row 2 asks what the user *does*. |
| API key in a settings panel + `localStorage` | `.env` via `load_env_file` (`ai/agent.py`), never committed, never in the browser | None — strictly stronger. |
| Style with the kit's locked `design/TOKENS.css`, pick one of three skins | `design/DESIGN.md` (Wise-inspired), tokens inlined in `templates/base.html` | None. The kit locks design so PMs do not burn time choosing fonts. Solved here already. |
| Replace the Northstar CSVs / policies with your own | Never imported them; `dev/cases/` + `names.json` are the world | None. |
| Exactly five eval cases | Seven cases / eight documents | None — exceeds. |
| Agent replies in a text format you then parse | Structured tool call (`emit_classification`) | None — stronger. There is no parse-failure path to render. |
| Stop at the end of Develop, do not deploy | Already the plan's shape | None. |

## 3. Prompt-by-prompt verification

Gate 0 is met: PRD §1 DISCOVERY and §2 DESIGN are complete, and the loop, the seven cases, the boundary case and the output fields are all named there.

### Section A — the agent (01–09)

| # | What the kit wants | State | Evidence |
|---|---|---|---|
| 01 | Synthetic world, seeded so every eval case has matching data | **Met, exceeds** | `dev/cases/` — 7 cases, 8 documents of 614–1,213 words, every one with a schema-validated `answer_key.json`; `names.json` substitute list; 15 UI fixtures in `dev/fixtures/`. (`PROGRESS.md`'s "≥920 words each" is stale: `case_02` is 614.) |
| 02 | The world visible on screen | **Met** | `/` → `templates/queue.html`: all 7 cases with title, type, court, entity count, status. |
| 03 | System prompt compiled from the PRD; cannot-do rules; escalation triggers | **Met, exceeds** | `AGENT2_SYSTEM` (`ai/agent.py:1714`) — closed 16-role list, the organization rule, the grammar fields, tool policy, confidence policy, `escalate_to_human` as last resort. `AGENT1_SYSTEM` (`:572`). Versioned `a1.1` / `p1.2`, and `agent2_prompt_version()` stamps the few-shot count (`p1.2+fs0`) into every artifact. |
| 04 | First live decision from a real API call | **Met** | `ClaudeAgent1` (`:614`), `ClaudeAgent2`, `agents_for_mode` (`:712`), `ANONYMIZER_MODE=live`. 27 live corpus runs under `dev/runs_raw/live-*`. |
| 05 | Labeled output fields **plus a WHY line** on screen | **Partial — see §4.1** | Fields are structured, not parsed. But `justification` is never rendered: `templates/partials/entity_card.html` shows name → substitute, confidence badge, mention count, roles. Nothing else. |
| 06 | The boundary refuses, visibly, with the rule stated | **Met** | Low confidence routes to the Escalations panel; `partials/escalations.html` renders category, `escalation.reason`, and a color per `ESCALATION_COLORS`. Verified in replay: 2 escalations, both from the confidence label, `escalate_to_human` not used. |
| 07 | Human gate (3 working actions) + a run log | **Met / partial** | Gate: Approve, Correct role, Undo, Add missed entity, Resolve escalation — all htmx, all persisted, `clerk_action` stamped per entity. Undo now ships on all four card types. Log: the B.7 artifact downloads at `/review/<id>/audit` and carries every action, but there is no on-screen "time · case · decision · human action" list. |
| 08 | Citations by name; never invent missing data | **Met in the model, absent from the screen** | The prompt requires `justification` to "cite the text, do not restate the role", and live justifications are literal document quotes (e.g. *"The document states 'the State was represented by Assistant District Attorney ELENA VOSS'"*). Never rendered — same gap as 05. Invention is blocked separately: `assert_pattern_clean` (`core/learning.py`) and the offset check in `app.py`'s `add_entity`. |
| 09 | Run-all sweep with a summary | **Met, as CLI** | `python3 dev/evaluate.py --cases all --mode {mock,replay,live}` → per-case PASS/FAIL + corpus summary. Re-verified today. |

### Section B — the console (10–15)

| # | What the kit wants | State | Evidence |
|---|---|---|---|
| 10 | Product chrome from locked tokens | **Met** | `templates/base.html` — own token set from `design/DESIGN.md`; nav, cards, pills, badges, chips, review grid. |
| 11 | Five labeled stages: INPUT → CONTEXT → DECISION → OUTPUT → REVIEW | **Not met, deliberate** | The review screen is a document pane plus a sidebar bucketed by *outcome* (Anonymized / Kept visible / Pending / Escalations). The five stations exist in the product; they are not labeled on screen. Better clerk tool, worse demo diagram — unchanged since the first pass. |
| 12 | Outcome states + a permanent boundary sentence | **Partial** | States are visible: status pills, chip styles, "Approved" plus sign-off line and audit download. The permanent line reads *"AI can make mistakes. Review important information."* — not *"Nothing is sent without human approval."* Since 2026-08-01 `approve()` is gated on open escalations, so that stronger sentence is now nearly true — but not exactly, because a clerk-added entity left unclassified carries no escalation and approve lets it through. Keep the current wording until that half is closed; see §4.5. |
| 13 | Pick and lock one skin | **Met** | Own design system, no switcher. |
| 14 | Five one-click eval-case chips labeled by what they test | **Partial** | Queue has search, type filter, and status pills with counts; every case is one click from the queue. There is no row of "what this tests" chips. For a 4:00 video whose beats are cases 4, 5 and 7a/b, the queue is enough. |
| 15 | Empty / thinking / error states | **Met** | `no_results` empty state on the queue, `error.html` for 404, `processing` status pill. No missing-key first-run state, because the key is not user-supplied here. |

### Section C — evals (16–20)

| # | What the kit wants | State | Evidence |
|---|---|---|---|
| 16 | Case runner: case / expected / actual / verdict | **Met, as CLI** | `dev/evaluate.py` — `grade_detailed` prints the first divergence per case. |
| 17 | Five verdicts, filled honestly by a human | **Met, verified** | 6/7 PASS re-run today. Case 7a is reported as a failure rather than special-cased, and PRD row 5 carries the full expected/actual/verdict table. |
| 18 | Scoreboard: Pass / Needs work / Fail counts, total run, last-run date | **Partial — see §4.2** | `/metrics` exists and is the "I tested my agent" screen, but it plots leak / over-redaction / tokens / cost per run. The verdicts are CLI-only. |
| 19 | One improvement, before → change → after | **Met** | a1.0 → a1.1 title-folding leak (Officer MARCUS KOWALSKI: 8 of 9 mentions would have published under his real surname). Fixed in the prompt, not the code; re-run across all 8 documents. PRD row 6. |
| 20 | Known-limitations panel | **Met in the PRD, not on screen** | PRD row 7, rewritten 2026-07-31 and trimmed 2026-08-01 when the gate landed — eight specific limits; the ungated-`approve()` entry was removed. Nothing renders them in the app. |

### Section D — evidence (21)

Rows: **met**, all 8 written. Readability: one leftover debug link — **"Dev states" sits in the global nav** (`base.html`), on every page. Screenshots: **not taken**.

## 4. The gaps that are real, ranked

### 4.1 The per-entity trace is in the data and not on the screen — the one that matters

PRD row 2 says the clerk *"inspects the per-entity trace (reasoning, tool calls, confidence, cost)."* Row 8 says *"beside it one card per person: the role the agent settled on, its reasoning in its own words, which tools it called, its confidence, and what that person cost in tokens."*

The entity card renders: name → substitute, a confidence badge, mention count, roles, and buttons.

Every field those rows promise is in the artifact and none of it is rendered. Checked directly against `dev/runs_raw/live-*/case_01_happy_path.json`:

- `entity.justification` — present, a literal document quote
- `entity.tool_calls`, `entity.turns` — present
- `tokens.agent2_by_entity` — present, per person

`grep -rn "justification\|tool_calls\|turns" templates/` returns nothing.

This is kit prompts 05 and 08 at once, and it is the only place where **a graded PRD row describes a screen a reviewer will not find**. Two fixes, and it is a product call which:

- **Render it.** Add `justification` (and optionally tool calls / turns / that entity's token count) to `entity_card.html`, `kept_card.html` and `escalations.html`. Purely a template change — the data is already in `view`. This also lands the kit's WHY line and its citation tags in one edit, and it is the strongest single upgrade available to the video.
- **Or soften rows 2 and 8** to describe what the card actually shows.

Rendering it is the better trade: it is small, it is the rubric's own "reasons + citations" requirement, and it makes the reasoning beat of the demo self-evident instead of narrated.

### 4.2 The eval scoreboard has nothing to photograph

The rubric's third screenshot is the scoreboard — pass / needs-work / fail counts, total cases, last-run date. `/metrics` is a *drift* chart, not a verdict board; the 6/7 lives only in terminal output.

Either screenshot the terminal readout (honest, and it names the cases), or add a counts strip above the `/metrics` table. The terminal shot costs nothing and is defensible.

### 4.3 The metrics chart reads as a time series and is not one

`dev/runs.csv` now holds four rows. All four are dated 2026-07-31 and all four are `p1.2+fs0` — they are four **models**, not four points in time. `metrics_series` (`review.py:922`) plots them as polylines in file order, and the last row (`openai/gpt-4o-mini`, `leak_role_dep` 0.20) makes the leak line **rise at the right edge**.

On camera that reads as "quality got worse." The table's Model column disambiguates it for a careful reader; a viewer watching a line go up will not read the table. Before recording, either reorder the rows, filter the chart to one model, or narrate the chart as a bake-off rather than a trend.

### 4.4 "Dev states" is leftover debug UI in the global nav

Kit prompt 21 asks explicitly for debug UI to be removed. `/dev/states` is linked from `base.html`, so it appears in every screenshot and every second of the video. One line to remove from the nav; keep the route.

### 4.5 Two smaller PRD/UI mismatches

- Row 2 says the clerk decides escalated cards *"by choosing among option chips."* `partials/escalations.html` renders a role `<select>` plus a **Resolve** button. Reword the row, or restyle the control.
- The permanent review-panel sentence is *"AI can make mistakes. Review important information."* The kit wants the boundary stated. `approve()` was gated on open escalations on 2026-08-01, which removes the original reason this wording had to stay soft — but one hole remains: a clerk-added entity with no role carries no escalation, so approve still publishes over it (verified by driving `RealReviewService` directly — `add_entity` then `approve` returns `status: "approved"` with the added string still in `final_document`). Close that and *"Nothing is sent without human approval"* becomes true and worth stating on screen.

### 4.6 Screenshots not taken

Console with a decided case, the refusal, the scoreboard. Still yours, still fifteen minutes.

## 5. The 8 rows, verified

| # | Kit row | Status as of 2026-08-01 |
|---|---|---|
| 1 | Prototype scope | **Written.** The wrong → corrected → learned → right arc maps onto the kit's five stations. |
| 2 | User interaction | **Written**, but promises a trace panel that does not render — §4.1, plus the option-chips wording in §4.5. |
| 3 | Synthetic data used | **Written and accurate.** "Seven synthetic court cases, eight documents… Fifteen UI fixtures" — counted and confirmed against `dev/cases/` and `dev/fixtures/`. |
| 4 | Eval cases | **Written.** Seven cases; happy / reproducibility / two boundary / escalation / correction / learning. |
| 5 | Eval results | **Written, and the numbers reproduce.** Re-verified today: 6/7, 0 leaks, 4 over-redactions, 2 escalations, 91% (20/22), 48 calls, $0.226, Claude Haiku 4.5 at a1.1/p1.2. The mock-mode caveat is stated in the row itself, which is the right place for it. |
| 6 | Improvement made | **Written.** The a1.1 title-folding fix, with the over-generalization tail recorded honestly. |
| 7 | Known limitations | **Written and current.** Eight limits. The ungated-approve entry was removed on 2026-08-01 when the gate landed; the personal-relationships entry was dropped the same day as out of scope. |
| 8 | Prototype evidence | **Written**, and strong — but the reasoning it describes is not on screen. §4.1. |

Eight of eight written. One dependency: §4.1 decides whether rows 2 and 8 are accurate or aspirational.

## 6. Path B — the claim

**B3 · Memory.** The build already satisfies it, and it is the only one of the four that fits without stretching:

One clerk correction becomes one depersonalized *pattern* — a sentence about the structural cue that was misread, generated by `ClaudePatternGenerator`, checked by `assert_pattern_clean` **before** it is written, persisted to `learning.json`, and injected into Agent 2's system prompt as a few-shot block on every later run (`core/learning.py`, `build_agent2_system`). The memory is cross-case by construction: the correction made on case 7 document A is what makes document B come back right. The prompt version stamped in every artifact carries the pattern count (`p1.2+fs0`), so a run's memory state is auditable after the fact. The guard is the interesting part — it rejects the real names, the substitutes, *and* the individual name tokens of both, over-rejecting on purpose, because a pattern that leaks a name would be copied into every subsequent prompt and outlive the document it came from.

Two honest caveats on the claim, both worth stating rather than hiding: the learned patterns are **not surfaced in the UI**, and the reset is deleting `learning.json`, not a switch. The kit's B3 wording asks for "visibly, with a reset switch." The mechanism is real and demonstrated on camera through its effect; the introspection is not built.

The other three do not fit. **B4 (second agent)** — Agent 1 and Agent 2 are a pipeline split, not a critic reviewing the first agent's output. **B2 (real tool call)** — `search_in_document` and `lookup_registry` are real tool calls in a real agentic loop, but they are internal, and the kit means a live external lookup. **B1 (queue view)** — the queue exists, but it shipped as core product, not as a stretch.

## 7. Route to done

1. **Decide §4.1** — render the trace, or reword rows 2 and 8. Everything else is smaller than this.
2. Remove the "Dev states" link from the nav (§4.4).
3. Decide what the `/metrics` chart shows before recording (§4.3).
4. Take the three screenshots; use the terminal readout for the scoreboard (§4.2, §4.6).
5. Reword row 2's "option chips" (§4.5).

Nothing here is blocked on anything else. Items 2–5 are under an hour together.
