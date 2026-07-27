"""The only package that needs a prompt, a model, or a token (plan §1).

`core/` never imports from here: the agents are injected into `core/pipeline.process`
as plain objects, so the deterministic document core stays runnable — and testable —
with no agent at all.
"""
