"""호환 경로. 실제 구현은 core.engine.llm_judgment."""
import sys as _sys
from core.engine.llm_judgment import *  # noqa: F401,F403
import core.engine.llm_judgment as _module
_sys.modules[__name__] = _module
