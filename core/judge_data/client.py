"""호환 경로. 실제 구현은 core.collector.naver."""
import sys as _sys
from core.collector.naver import *  # noqa: F401,F403
import core.collector.naver as _module
_sys.modules[__name__] = _module
