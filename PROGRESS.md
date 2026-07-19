# Progress

## Status: pre-Phase-0 — documentation and planning stage, no code yet

## Done

- PRD and implementation plan answered/drafted by Gabriel (see `docs/`).
- Jurisdiction-neutral framing + US-style synthetic content decision resolved (2026-07-19) — see CLAUDE.md.
- Repo reorganized (2026-07-19): `docs/PRD - Anonymizer - Product Faculty.md` and `docs/anonymizer-implementation-plan-v1.6.md` (bumped from v1.5, layout-only change). Plan's pinned repo layout (§1) now groups future code into `core/` (deterministic document core), `ai/` (the only module that needs a prompt/model/token — `agent.py`), and `dev/` (evals, synthetic cases, fixtures, tests). `app.py`, `review.py`, `templates/`, `static/`, `names.json`, `learning.json` stay at the repo root. Nothing under `core/`, `ai/`, `dev/` exists yet — no empty placeholders per CLAUDE.md.
- Pushed to `origin/main` (commit `d83610e`).

## Pending / open decisions

- **Not yet located in this repo:** the AnonJudicial HTML mockups (`Anonymization Queue.dc.html`, `Anonymization Review.dc.html`) that Phase 1 must reconcile against, and the 11 synthetic case files (`dev/cases/case_01…case_11/`) — neither exists yet.
- **`[CONFIRM]` items in the plan's Appendix E** (never resolved by default — ask Gabriel): `names.json` contents, `dev/baseline.json` semantics, case 5 numbering, `dev/prices.json` prices, `[DEFAULT]` constants, dropping the mockup's "Detected metadata" card.
- The PRD's Annex and some corners of the plan still carry old Panama-specific framing language not yet reconciled with the jurisdiction-neutral decision (see CLAUDE.md "Not yet reconciled").

## Next step

Start **Phase 0** of `docs/anonymizer-implementation-plan-v1.6.md`: create the repo with the pinned layout (§1) — `core/`, `ai/`, `dev/` as real packages/directories populated with their first real module, not scaffolding — freeze the Appendix B contracts in `core/schemas.py`, author the 11 cases (needs the mockups and case data first, or draft cases while mockups are located), and build the UI state catalog + fixtures.
