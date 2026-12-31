"""호환 경로. 실제 구현은 core.engine.judge 아래에 있다.

패키지 자체를 alias 하지 않는다. alias 하면 core.judge.engine 같은
submodule import 가 engine 쪽 파일을 새 모듈로 다시 읽어 patch 지점과
계산 모듈이 갈라진다. submodule shim(core/judge/*.py)이 각자
core.engine.judge.* 모듈로 alias 한다.
"""
from core.engine.judge import *  # noqa: F401,F403
from core.engine.judge import __all__  # noqa: F401
