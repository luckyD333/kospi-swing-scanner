"""호환 경로. 실제 구현은 core.engine.llm_delta."""
import sys as _sys
from core.engine.llm_delta import *  # noqa: F401,F403
import core.engine.llm_delta as _module
_sys.modules[__name__] = _module
