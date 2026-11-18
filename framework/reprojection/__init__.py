"""Fixed-frame mesh projection and independently annotated 2D line evaluation."""

from .geometry import project_scene
from .metrics import eval_view, validate_view

__all__ = ["project_scene", "eval_view", "validate_view"]
