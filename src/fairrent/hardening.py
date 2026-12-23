"""Keep one process of the container from reading another's passwords (ADR-0025).

The API, the data tools and the web server run as one user. On Linux a process that is not
"dumpable" cannot have its memory or environment read by another process of that user. The flag is
cleared by exec, so each program that holds a password sets it for itself.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

_PR_SET_DUMPABLE = 4


def make_undumpable(platform: str = sys.platform, libc: Any = None) -> None:
    if platform != "linux":
        return
    libc = libc or ctypes.CDLL(None, use_errno=True)
    if libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError("could not make this process non-dumpable")
