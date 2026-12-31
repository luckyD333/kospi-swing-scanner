"""호환 경로. 실제 구현은 core.engine.plan_judgments."""
import sys as _sys
from core.engine.plan_judgments import *  # noqa: F401,F403
import core.engine.plan_judgments as _module
_sys.modules[__name__] = _module
