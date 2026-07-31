"""The per-document orchestrator and the results-artifact writer (plan P3).

`process()` is the design's 9-phase sequence, in one place: names -> assembly ->
classification -> `dominant_role` -> escalation triggers -> `should_substitute` ->
assigner -> registry -> replacement -> the B.7 artifact. The two agents are
**injected**, so this module never imports `ai/` and runs end to end with stubs.

Three things worth knowing before changing anything here:

* **`rebuild_state` moved here from review.py in P3.** It is the substitution rule —
  an entity is substituted iff it has a known dominant role above the BOUNDARY *and*
  is not escalated — and both the pipeline (initial state) and `RealReviewService`
  (every clerk mutation) have to apply exactly the same one. Two copies would drift,
  and the drift would show up as a document that changes when the clerk touches an
  unrelated card. `review.rebuild_state` is a re-export, asserted by a test.
* **Entity assembly lives here, not in `ai/agent.py`.** §T.3 lists it under the agent
  block, but deduplicating names needs no prompt, no model and no token, which is the
  seam CLAUDE.md draws — so it sits on the deterministic side and is testable without
  an agent at all.
* **Escalation is the pipeline's decision, not the agent's.** Agent 2 reports low
  confidence; *this* module decides that low confidence means a human looks at it.
  An agent that returns its own escalation (P4.2's `escalate_to_human`) is carried
  through untouched.
"""

from __future__ import annotations

import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from core.registry import DocumentRegistry, Trace, normalize
from core.replace import (
    apply_replacements,
    build_mapping,
    entity_forms,
    find_entity_positions,
    fullest_name,
    restore_original,
)
from core.rules import dominant_role, should_substitute
from core.schemas import Entity
from core.substitutes import IndeterminateGender, ListExhausted, SubstituteAssigner, load_names

# The B.7 fields that describe *this run* rather than the document. Two runs of the
# same input differ in exactly these; everything else is the reproducibility claim of
# case 2 and the pixel-equivalence claim of the P3 exit criterion.
RUN_METADATA_FIELDS = ("run_id", "mode", "model", "prompt_version", "commit", "timestamp")


def comparable(artifact: dict) -> dict:
    """The artifact minus its per-run metadata — what two runs must agree on exactly."""

    return {key: value for key, value in artifact.items() if key not in RUN_METADATA_FIELDS}


_COMMIT: str | None = None


def current_commit() -> str:
    """The short commit the run was produced at, for B.7/B.12. `unknown` outside a
    checkout — a missing commit is worth recording, not worth crashing a run over."""

    global _COMMIT
    if _COMMIT is None:
        try:
            _COMMIT = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=Path(__file__).resolve().parent.parent,
                capture_output=True, text=True, timeout=10, check=True,
            ).stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            _COMMIT = "unknown"
    return _COMMIT


def new_run_id(mode: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"{mode}-{stamp}-{uuid.uuid4().hex[:6]}"


# --- Entity assembly (B.1) ----------------------------------------------------------


def assemble_entities(payload: dict, document: str | None = None) -> list[Entity]:
    """B.2 `report_names` payload -> deduplicated, ordered `Entity` list (B.1).

    Dedup rule (B.1): a detected name equal — after §T.6 normalization — to an
    existing canonical **or** variant folds into that entity instead of opening a new
    one. **On a fold** the fullest surface form becomes the canonical and the rest
    become variants, because B.1 defines canonical as the fullest form and because
    `core/replace.py` needs the long key present to order it ahead of the short one.

    Only on a fold. Agent 1 is told in as many words that a canonical carries no
    honorific or job title, and on the first full corpus run it obeyed for every
    entity of every document — then this function overrode four of those choices with
    a longer variant, because it re-picked the canonical on every entity rather than
    on merged ones. "Officer MARCUS KOWALSKI" is the longest form Agent 1 reported
    and the wrong name to search a document for. Where there is a reported canonical
    and nothing to reconcile it against, it stands.

    Entities come back in order of first appearance. That ordering is not cosmetic:
    it is the order substitutes are handed out, so leaving it to whatever order an
    agent happened to emit would make the assigned names depend on the model's mood.
    """

    entities: list[Entity] = []
    index: dict[str, int] = {}

    for item in payload.get("entities") or []:
        canonical = str(item.get("canonical_name") or "").strip()
        if not canonical:
            continue
        forms = [canonical, *(str(v).strip() for v in item.get("variants") or [])]
        forms = [form for form in forms if form]
        positions = [int(p) for p in item.get("positions") or []]

        target = next((index[normalize(f)] for f in forms if normalize(f) in index), None)
        folded = target is not None
        if not folded:
            entities.append(Entity(canonical=canonical, variants=[], positions=[]))
            target = len(entities) - 1

        entity = entities[target]
        merged: dict[str, str] = {}
        for form in [entity.canonical, *entity.variants, *forms]:
            merged.setdefault(normalize(form), form)
        surface_forms = list(merged.values())

        if folded:
            entity.canonical = fullest_name(surface_forms)
        entity.variants = [form for form in surface_forms if form != entity.canonical]
        entity.positions = sorted(set(entity.positions) | set(positions))
        for form in surface_forms:
            index[normalize(form)] = target

    if document is not None:
        for entity in entities:
            if not entity.positions:
                entity.positions = find_entity_positions(
                    document, [entity.canonical, *entity.variants]
                )

    # Stable, so entities Agent 1 could not locate keep their reported order at the end.
    entities.sort(key=lambda e: e.positions[0] if e.positions else float("inf"))
    return entities


# --- The substitution rule (moved here from review.py in P3) ------------------------


def _escalate(entity: dict, category: str, reason: str) -> None:
    entity["escalated"] = True
    entity["escalation"] = {"category": category, "reason": reason}
    entity["substituted"] = False


def sync_root_escalations(state: dict) -> None:
    """Rebuilds B.7's root `escalations[]` from the entities that are still escalated.

    B.7 records each escalation twice — on the entity and in the root list that
    `dev/evaluate.py` and `dev/runs.csv`'s `autonomous_resolution` read. A clerk
    resolution used to clear only the entity's copy, so the artifact went on reporting
    a resolved escalation as open (2026-07-27 code review). The entities are the single
    source of truth; the root list is derived from them after every mutation, and
    `validate_results_artifact` rejects any artifact where the two disagree.
    """

    state["escalations"] = [
        {
            "entity": entity.get("entity"),
            "category": (entity.get("escalation") or {}).get("category"),
            "reason": (entity.get("escalation") or {}).get("reason"),
        }
        for entity in state.get("entities", [])
        if entity.get("escalated")
    ]


def rebuild_state(
    state: dict,
    original_document: str | None = None,
    assigner: SubstituteAssigner | None = None,
) -> dict:
    """Re-derives the whole document from the entity list. Mutates `state` in place.

    Policy -> assignment -> replacement, over every entity at once rather than the one
    the caller touched. Doing the whole document is not overkill — it is the only way
    "correct one role, all five mentions flip" can hold without the caller tracking
    which spans belong to whom.

    `original_document` is the pre-substitution text. Callers that have already
    mutated the entity list **must** pass it, computed with `restore_original`
    *before* the mutation: releasing a substitution clears the entity's mapping, so a
    restore attempted afterwards would find nothing to undo and leave the substitute
    standing in the text. It is derived here only when the state is still
    self-consistent (the pipeline's and the fixture generators' case).

    `assigner` lets a caller share one across several documents (`process_corpus`).
    Left out, each document gets its own, seeded with the substitutes already standing
    in it so a newly-classified entity cannot be handed a name another entity in the
    *same* document is wearing — that is the arithmetic keeping the map injective, not
    the semantic collision-avoidance the design removed in v2.8.

    Substitution rule, in one place so the pipeline and the review service agree: an
    entity is substituted iff it has a known dominant role, that role sits above the
    BOUNDARY, **and** it is not escalated. The escalation clause is what keeps case 5
    honest — an entity waiting on a human is not quietly anonymized on a provisional
    role — and it is also why applying this to an untouched artifact is a no-op.
    """

    entities = state.get("entities") or []
    document = state.get("final_document") or ""
    if original_document is None:
        original_document = restore_original(document, entities)

    if assigner is None:
        assigner = SubstituteAssigner(
            load_names(), used=[e.get("substitute") for e in entities if e.get("substitute")]
        )

    for entity in entities:
        role = dominant_role(entity.get("detected_roles") or [])
        wants = role is not None and should_substitute(role) and not entity.get("escalated")
        if wants and not entity.get("substitute"):
            try:
                entity["substitute"] = assigner.assign(
                    gender=entity.get("gender") or "", structure=entity.get("structure") or {}
                )
            except ListExhausted:
                _escalate(entity, "exhausted_list", "names.json substitute list exhausted for this document")
                wants = False
            except IndeterminateGender:
                _escalate(entity, "indeterminate_gender", f"gender {entity.get('gender')!r} gives no first-name pool to draw from")
                wants = False
            except ValueError:
                # A natural person the classifier gave no name components at all
                # ({0 first names, 0 surnames}). B.5's enum is closed and has no
                # "unsubstitutable shape" category; `low_confidence` is the honest
                # nearest — the structured output is not trustworthy enough to act on.
                _escalate(entity, "low_confidence", "reported name structure has no first names and no surnames to mirror")
                wants = False
        # A released substitute is not returned to the pool: the name stays reserved
        # to this entity, so re-tagging it back restores the same substitute instead
        # of burning a second one.
        entity["substituted"] = bool(wants and entity.get("substitute"))

    state["final_document"] = apply_replacements(original_document, build_mapping(entities))
    for entity in entities:
        entity["positions"] = find_entity_positions(state["final_document"], entity_forms(entity))
    sync_root_escalations(state)
    return state


# --- The orchestrator ---------------------------------------------------------------


def results_entity(entity: Entity, result) -> dict:
    """One B.7 `entities[]` item, pre-substitution: B.4's fields plus B.7's four."""

    return {
        "entity": result.entity or entity.canonical,
        "detected_roles": list(result.detected_roles),
        "gender": result.gender,
        "structure": dict(result.structure or {}),
        "title": result.title,
        "variants": list(result.variants or entity.variants),
        "justification": result.justification,
        "confidence": result.confidence,
        "tool_calls": list(result.tool_calls),
        "turns": int(result.turns),
        "escalated": bool(result.escalated),
        "escalation": dict(result.escalation) if result.escalation else None,
        "positions": list(entity.positions),
        "substitute": None,
        "substituted": False,
        "clerk_action": None,
    }


def apply_escalation_triggers(entity: dict) -> None:
    """The three escalations the orchestrator itself raises (B.5).

    An agent that already escalated is left alone — it made the call, and re-deriving
    a category over it would overwrite what it decided. The assigner's two categories
    (`exhausted_list`, `indeterminate_gender`) are raised later, inside `rebuild_state`,
    because they are only knowable once a name is actually being handed out.
    """

    if entity.get("escalated"):
        return

    roles = entity.get("detected_roles") or []
    if not roles:
        _escalate(entity, "role_not_detected", "no role could be resolved for this entity")
        return
    if dominant_role(roles) is None:
        # B.7 admits only PRECEDENCE roles, so the invented label cannot be persisted:
        # it is reported in the reason and dropped, rather than written into a contract
        # that forbids it (and later read back as if it meant something).
        _escalate(
            entity,
            "unknown_role",
            f"classifier emitted {roles!r}, no member of PRECEDENCE among them",
        )
        entity["detected_roles"] = []
        return
    if entity.get("confidence") == "low":
        # Reason strings land on the clerk's escalation card, so they are written for
        # a reader deciding what to do, not for a log.
        _escalate(
            entity,
            "low_confidence",
            f"Agent 2 reported low confidence classifying {entity.get('entity')!r}. "
            f"Escalated for human review rather than anonymizing on an uncertain role.",
        )


def process(
    document: str,
    *,
    case_id: str,
    agent1,
    agent2,
    mode: str = "mock",
    run_id: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    commit: str | None = None,
    timestamp: str | None = None,
    status: str = "in_review",
    registry: DocumentRegistry | None = None,
    trace: Trace | None = None,
    assigner: SubstituteAssigner | None = None,
    cost_trace=None,
) -> dict:
    """One document, end to end, into a B.7 results artifact.

    `agent1`/`agent2` are duck-typed on purpose (`ai.agent.Agent1`/`Agent2` is what
    they will be in practice): `core/` never imports `ai/`, so the deterministic core
    stays runnable with stubs and with no agent package installed at all.

    `cost_trace` (P8) is the same `CostTrace` instance the caller handed to
    `agent1`/`agent2` when it built them — `call_with_cost` (B.11) appends to it as
    they run, and a before/after snapshot here is what turns "the whole run's running
    total" into "this document's own tokens" for the `tokens` field below. Left `None`
    by default rather than falling back to `core.registry.COST_TRACE` on purpose: this
    repo has hit the test-pollution class of bug five times already (PROGRESS.md) from
    exactly this shape of shared module-level global, so a caller that wants real
    numbers has to say so.
    """

    registry = registry if registry is not None else DocumentRegistry()
    trace = trace if trace is not None else Trace()
    cost_start = len(cost_trace.as_list()) if cost_trace is not None else 0

    payload = agent1.report_names(document)
    entities = assemble_entities(payload, document)
    trace.append("report_names", entities=[e.canonical for e in entities])

    results: list[dict] = []
    for entity in entities:
        result = agent2.classify(entity, document, registry)
        record = results_entity(entity, result)
        apply_escalation_triggers(record)
        results.append(record)
        # Registered as we go, so an entity classified later can find an earlier
        # decision through `lookup_registry` (P4.2) instead of re-reasoning it. The
        # substitute is not known yet; the record is refreshed with it after the
        # rebuild below.
        registry.register(
            record["entity"],
            substitute=None,
            role=dominant_role(record["detected_roles"]),
            justification=record["justification"],
            confidence=record["confidence"],
            variants=record["variants"],
        )
        trace.append(
            "classify",
            entity=record["entity"],
            roles=record["detected_roles"],
            confidence=record["confidence"],
            turns=record["turns"],
            tool_calls=record["tool_calls"],
            escalated=record["escalated"],
        )

    tokens = {"agent1": 0, "agent2_by_entity": {}, "total": 0}
    if cost_trace is not None:
        # Only the events *this* call added — a corpus run shares one CostTrace across
        # every document, so the trace's running total is not this document's own.
        for event in cost_trace.as_list()[cost_start:]:
            amount = event["input_tokens"] + event["output_tokens"]
            if event["agent"] == "agent1":
                tokens["agent1"] += amount
            elif event["entity"]:
                tokens["agent2_by_entity"][event["entity"]] = (
                    tokens["agent2_by_entity"].get(event["entity"], 0) + amount
                )
        tokens["total"] = tokens["agent1"] + sum(tokens["agent2_by_entity"].values())

    artifact = {
        "run_id": run_id or new_run_id(mode),
        "case_id": case_id,
        "mode": mode,
        "model": model,
        "prompt_version": prompt_version,
        "commit": commit if commit is not None else current_commit(),
        "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
        "status": status,
        "final_document": document,
        "entities": results,
        "escalations": [],
        # A mock run (no cost_trace) makes no real calls, and zeros with an empty
        # per-entity map say that more honestly than fabricated per-entity rows would.
        "tokens": tokens,
        "context_chars_per_call": [],
        "approved_by": None,
        "approved_at": None,
    }

    rebuild_state(artifact, document, assigner)

    for record in results:
        registry.register(
            record["entity"],
            substitute=record["substitute"],
            role=dominant_role(record["detected_roles"]),
            justification=record["justification"],
            confidence=record["confidence"],
            variants=record["variants"],
        )
    trace.append(
        "document_rebuilt",
        substituted=[r["entity"] for r in results if r["substituted"]],
        escalated=[r["entity"] for r in results if r["escalated"]],
    )
    return artifact


def process_corpus(items, *, assigner: SubstituteAssigner | None = None, **meta) -> dict[str, dict]:
    """Several documents through one shared `SubstituteAssigner`.

    `items` is an iterable of `(case_id, document, agent1, agent2)`.

    Sharing the assigner is a property of *a corpus*, not of the pipeline: within one
    document injectivity is what makes a substitution reversible, and that is enforced
    per document regardless. Across documents nothing breaks if two cases draw the same
    fictitious name — but a reader comparing them side by side reads it as a bug, so a
    known, fixed corpus (the 7 evaluation cases; the demo queue) draws from one
    assigner. A single uploaded document has no corpus and gets its own.
    """

    if assigner is None:
        assigner = SubstituteAssigner(load_names())
    run_id = meta.pop("run_id", None) or new_run_id(meta.get("mode", "mock"))
    return {
        case_id: process(
            document, case_id=case_id, agent1=agent1, agent2=agent2,
            run_id=run_id, assigner=assigner, **meta,
        )
        for case_id, document, agent1, agent2 in items
    }


def write_artifact(artifact: dict, base_dir: Path) -> Path:
    """B.7: `runs_raw/<run_id>/<case_id>.json`, with the repo's stable-diff dump."""

    directory = Path(base_dir) / artifact["run_id"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{artifact['case_id']}.json"
    path.write_text(
        json.dumps(artifact, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path
