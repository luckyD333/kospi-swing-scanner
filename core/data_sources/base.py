"""호환 경로. 실제 계약은 core.collector.types."""
import sys as _sys
from core.collector.types import *  # noqa: F401,F403
import core.collector.types as _module
_sys.modules[__name__] = _module
