"""호환 경로. 실제 구현은 core.engine.judge 아래에 있다."""
import sys as _sys
from core.engine.judge.definitions import *  # noqa: F401,F403
import core.engine.judge.definitions as _module
_sys.modules[__name__] = _module
