# Minimal stub for the parts of python-soundfile that MCP_Server/audio/loading.py
# uses. soundfile ships no type information; without this every value read
# from a file is Unknown. Extend it when a new function is called.
from os import PathLike
from typing import Literal, TypeAlias

import numpy as np
import numpy.typing as npt

_File: TypeAlias = str | PathLike[str]

class _Info:
    samplerate: int
    frames: int
    channels: int
    subtype: str
    format: str
    duration: float

def info(file: _File, verbose: bool = ...) -> _Info: ...
def read(
    file: _File,
    frames: int = ...,
    start: int = ...,
    stop: int | None = ...,
    dtype: Literal["float64", "float32", "int32", "int16"] = ...,
    always_2d: bool = ...,
) -> tuple[npt.NDArray[np.float64], int]: ...
