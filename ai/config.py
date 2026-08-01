"""Paths and the constants §2 of the plan pins. No behavior, no imports from `ai/`.

Every other module in this package reads its numbers from here rather than restating
them, for the reason `core/rules.py` owns `PRECEDENCE`: a second copy of a value that
*is* policy is the thing that drifts.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PRICES_PATH = REPO_ROOT / "dev" / "prices.json"
RECORDINGS_DIR = REPO_ROOT / "dev" / "recordings"

# --- Pinned constants (plan §2) ------------------------------------------------------
# Provider: OpenRouter's Anthropic-compatible endpoint (its "Anthropic Skin"), chosen
# 2026-07-29. It speaks the Messages API wire format, so everything Phase 4 built —
# the loop, the tools, the recorder, replay — is unchanged; only the base URL, the
# auth header and the model IDs differ from calling Anthropic directly.
OPENROUTER_BASE_URL = "https://openrouter.ai/api"
# OpenRouter namespaces model IDs and spells the version with a dot: a first-party
# `claude-haiku-4-5` does not resolve there. Verified against its public catalogue.
MODEL_ITERATE = "anthropic/claude-haiku-4.5"
MODEL_EVAL = "anthropic/claude-sonnet-4.6"
# §2 pins temperature 0 on every agent call, for case 2's reproducibility. Both pinned
# models accept it — and that is now the *reason* they are pinned: `temperature` was
# removed from Opus 4.7/4.8/5 and Fable 5 (they answer 400), and Sonnet 5 rejects a
# non-default value. "Upgrading" either pin would break case 2 by construction.
TEMPERATURE = 0
MAX_TURNS = 5
MAX_TOKENS = 2048
CONTEXT_CHARS = 600
# Zone thresholds: first mention below 10% of the document is a header, above 85% is a
# signature block. [DEFAULT] per §2 — the signal case 4 needs, and nothing more.
HEADER_THRESHOLD = 0.10
SIGNATURES_THRESHOLD = 0.85
# `FEW_SHOT_SOFT_CAP` is *not* restated here: `core/learning.py` owns the cap because it
# owns the block that gets trimmed, and `ai/agent2.py` imports it from there.
