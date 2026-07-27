"""Derives dev/fixtures/*.json B.7 instances from dev/cases/*/answer_key.json.

Plan P0: "one per case derived mechanically from its answer key ... the fixture
*is* the artifact the pipeline will later produce for that case."

**Rewritten in Phase 3 (2026-07-27) to be exactly that, and nothing more.** This
module used to assemble the artifact itself — first from its own substitute
heuristic (P0), then from `core/` after Phase 2. Both were re-implementations of
what `core/pipeline.py` now does, and P3's exit criterion asks for a live mock run
that is *pixel-equivalent to the derived fixture*, which no amount of care keeps true
across two separate implementations. So the fixture is now the pipeline's own output,
stamped with fixed run metadata: `run_id`, `mode` and `commit`/`timestamp` are the
only fields that may differ between a fixture and a live run of the same case, and a
test pins that list.

The one thing that stays a *fixture* property is the shared assigner across the pass
(`review.run_mock_corpus` -> `core.pipeline.process_corpus`): one `SubstituteAssigner`
serves all 8 documents so no two cases draw the same fictitious name (Appendix G.3).
The mock-mode review service runs the same corpus for the same reason.

Run: python dev/generate_fixtures.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from core.schemas import validate_results_artifact  # noqa: E402
from review import run_mock_corpus  # noqa: E402

FIXTURES_DIR = REPO_ROOT / "dev" / "fixtures"

FIXED_TIMESTAMP = "2026-07-19T00:00:00Z"
FIXED_COMMIT = "fixture-seed"


def as_fixture(artifact: dict, fixture_id: str) -> dict:
    """The pipeline artifact with per-run metadata replaced by fixed values.

    `mode: "fixture"` is B.7's marker for a checked-in state rather than a run
    (§B.7's v1.5 UI fields); the fixed commit and timestamp keep the artifacts
    diffable, which is the whole point of committing them.
    """

    return {
        **artifact,
        "run_id": f"fixture-{fixture_id}",
        "case_id": fixture_id,
        "mode": "fixture",
        "commit": FIXED_COMMIT,
        "timestamp": FIXED_TIMESTAMP,
    }


def _write(path: Path, fixture: dict) -> None:
    path.write_text(
        json.dumps(fixture, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def generate_all() -> list[Path]:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for case_id, artifact in run_mock_corpus().items():
        path = FIXTURES_DIR / f"{case_id}.json"
        _write(path, as_fixture(artifact, case_id))
        written.append(path)
    return written


if __name__ == "__main__":
    paths = generate_all()
    errors_found = False
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        errors = validate_results_artifact(data)
        if errors:
            errors_found = True
            print(f"INVALID {path.name}:")
            for e in errors:
                print(f"  - {e}")
        else:
            print(f"OK {path.name}")
    sys.exit(1 if errors_found else 0)
