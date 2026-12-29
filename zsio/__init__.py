"""ZeroSlack I/O: golden model, assembler and simulation harness (spec v1)."""
from .model import Chip  # noqa: F401
from .sim import Sim, load_image, fire_log  # noqa: F401
from .asm import assemble  # noqa: F401
