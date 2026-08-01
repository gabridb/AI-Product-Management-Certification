"""app.py — Flask app: full-page routes + htmx partial endpoints.

Routes are thin: parse request -> call ReviewService -> render a partial. No domain
logic lives here (plan v1.7, §1/P1.1); `review.py` holds the service and the
deterministic presentation helpers this module calls.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

from flask import Flask, abort, render_template, request

import review
from core.schemas import PRECEDENCE

REPO_ROOT = Path(__file__).resolve().parent
RUNS_CSV = REPO_ROOT / "dev" / "runs.csv"

STATUS_GROUPS = {"processing": "In progress", "in_review": "To do", "approved": "Done"}

# The startup mode switch (plan P3), the UI half of `ai.agent.agents_for_mode`.
# `mock` since Phase 3: opening a case runs the real pipeline instead of loading a
# fixture. `ANONYMIZER_MODE=fixture` puts Part I's behavior back.
DEFAULT_MODE = os.environ.get("ANONYMIZER_MODE", "mock")


def create_app(service: review.ReviewService | None = None, mode: str | None = None) -> Flask:
    flask_app = Flask(__name__)
    # Mutations have run the deterministic document core since P2.5; from P3 the
    # initial state does too (MockPipelineReviewService).
    flask_app.config["REVIEW_SERVICE"] = service or review.service_for_mode(mode or DEFAULT_MODE)

    def get_service() -> review.ReviewService:
        return flask_app.config["REVIEW_SERVICE"]

    def render_main(case_id: str, state: dict):
        # `undoable` is read after the mutation, so the card that just gained history
        # gets its Undo button in the same swap, and the one whose history was just
        # popped loses it.
        return render_template(
            "partials/review_main.html",
            view=review.present(state, undoable=get_service().undoable(case_id)),
            roles=PRECEDENCE,
        )

    @flask_app.route("/")
    def queue():
        svc = get_service()
        rows = [review.present(svc.load(case_id)) for case_id in review.list_case_ids()]

        counts = {"All": len(rows)}
        for label in ("To do", "In progress", "Done"):
            counts[label] = sum(1 for row in rows if STATUS_GROUPS[row["status"]] == label)

        q = request.args.get("q", "").strip().lower()
        type_filter = request.args.get("type", "All")
        status_filter = request.args.get("status", "All")

        filtered = []
        for row in rows:
            if type_filter != "All" and row["type_label"] != type_filter:
                continue
            if status_filter != "All" and STATUS_GROUPS[row["status"]] != status_filter:
                continue
            haystack = f"{row['title']} {row['case_number']} {row['court']}".lower()
            if q and q not in haystack:
                continue
            filtered.append(row)

        types = ["All"] + sorted({row["type_label"] for row in rows})
        return render_template(
            "queue.html",
            cases=filtered,
            counts=counts,
            types=types,
            type_filter=type_filter,
            status_filter=status_filter,
            q=request.args.get("q", ""),
            no_results=len(filtered) == 0,
        )

    @flask_app.route("/review/<case_id>")
    def review_page(case_id):
        svc = get_service()
        try:
            state = svc.load(case_id)
        except FileNotFoundError:
            return render_template("error.html", case_id=case_id), 404
        return render_template(
            "review.html",
            view=review.present(state, undoable=svc.undoable(case_id)),
            roles=PRECEDENCE,
        )

    @flask_app.route("/review/<case_id>/correct_role", methods=["POST"])
    def correct_role(case_id):
        svc = get_service()
        try:
            state = svc.correct_role(case_id, request.form["canonical"], request.form["role"])
        except FileNotFoundError:
            abort(404)
        except review.EntityNotFound:
            abort(404)
        except ValueError:
            abort(400)
        return render_main(case_id, state)

    @flask_app.route("/review/<case_id>/undo", methods=["POST"])
    def undo(case_id):
        svc = get_service()
        try:
            state = svc.undo(case_id, request.form["canonical"])
        except FileNotFoundError:
            abort(404)
        except review.EntityNotFound:
            abort(404)
        return render_main(case_id, state)

    @flask_app.route("/review/<case_id>/add_entity", methods=["POST"])
    def add_entity(case_id):
        svc = get_service()
        text = request.form["text"]
        try:
            start = int(request.form["start"])
        except ValueError:
            abort(400)
        try:
            document = svc.load(case_id)["final_document"]
        except FileNotFoundError:
            abort(404)
        # The offset is computed in the browser from window.getSelection() over the
        # rendered pane (base.html). If that math ever drifts, refuse the entity
        # rather than pin a chip over unrelated words at the wrong span.
        if start < 0 or document[start : start + len(text)] != text:
            abort(400)
        state = svc.add_entity(case_id, text, [start])
        return render_main(case_id, state)

    @flask_app.route("/review/<case_id>/approve", methods=["POST"])
    def approve(case_id):
        svc = get_service()
        clerk = request.form.get("clerk", "clerk.demo")
        try:
            state = svc.approve(case_id, clerk)
        except FileNotFoundError:
            abort(404)
        except review.UnresolvedEscalations:
            # 409: the request is well-formed but the state it targets conflicts
            # with it — a clerk cannot publish over an escalation still pending.
            # publish.html already hides the live Approve button in this state
            # (belt-and-suspenders, per CLAUDE.md's no-domain-logic-in-app.py rule
            # the real gate has to live in the service either way).
            abort(409)
        return render_main(case_id, state)

    @flask_app.route("/review/<case_id>/audit")
    def audit(case_id):
        """The 'audit-log download' the plan's publish.html calls for (§1, P1.2).

        The B.7 artifact *is* the audit record — it carries the sign-off
        (approved_by/approved_at), every entity's substitute, and each
        clerk_action taken during review. Served as a JSON attachment.
        publish.html linked this to the POST-only approve route until
        2026-07-27, which answered 405.
        """

        svc = get_service()
        try:
            state = svc.load(case_id)
        except FileNotFoundError:
            abort(404)
        response = flask_app.response_class(
            json.dumps(state, indent=2, ensure_ascii=False, sort_keys=True),
            mimetype="application/json",
        )
        response.headers["Content-Disposition"] = f'attachment; filename="{case_id}-audit.json"'
        return response

    @flask_app.route("/dev/states")
    def dev_states():
        return render_template("dev_states.html", fixture_ids=review.list_all_fixture_ids())

    @flask_app.route("/metrics")
    def metrics():
        rows = []
        if RUNS_CSV.exists():
            with RUNS_CSV.open(newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        return render_template("metrics.html", rows=rows, chart=review.metrics_series(rows))

    return flask_app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
