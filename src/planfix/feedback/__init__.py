"""Feedback conditions for the repair loop, keyed by the names in configs/experiment.yaml."""

from planfix.feedback import binary, full_trace, minimal

RENDERERS = {
    "binary": binary.render,
    "full_trace": full_trace.render,
    "minimal_history": minimal.render,
}
