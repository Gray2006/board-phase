"""Optional latest-generation visual feedback gate and bounded local receipts.

No CAD/electrical judgement, no persistent user content. Rendering produces
a proposed visual frame; the host independently accepts only the current,
well-formed frame. The generation is not a model judgement.
"""
from collections import deque
from dataclasses import dataclass
from enum import Enum
import numpy as np
import os

class Disposition(str, Enum):
    ACCEPTED="accepted"
    CLOSED="closed"
    OBSOLETE_SCENE="obsolete_scene"
    SUPERSEDED="superseded"
    FAILED="failed"
    INVALID="invalid_frame"

@dataclass(frozen=True)
class FrameReceipt:
    scene: int
    generation: int
    desired_generation: int
    disposition: Disposition
    backend: str

def opted_into_feedback():
    return os.environ.get("BOARDPHASE_EXPERIMENTAL_RENDER_FEEDBACK")=="1"

def classify_frame(*,scene,generation,current_scene,current_generation,closing,has_faces,frame,width,height):
    if closing:
        return Disposition.CLOSED
    if scene!=current_scene or not has_faces:
        return Disposition.OBSOLETE_SCENE
    if generation<current_generation:
        return Disposition.SUPERSEDED
    if generation>current_generation:
        return Disposition.INVALID
    if frame is None:
        return Disposition.FAILED
    # Frame is a host-owned RGBA array; no semantic or electrical judgement.
    if (type(width) is not int or type(height) is not int or not (1<=width<=896 and 1<=height<=896)
        or not isinstance(frame,np.ndarray) or frame.dtype!=np.uint8 or frame.shape!=(height,width,4)
        or not frame.flags.c_contiguous or not np.all(frame[:,:,3]==255)):
        return Disposition.INVALID
    return Disposition.ACCEPTED

_STATUS={
    "python:default","python:small","python:auto:small","python:auto:small-viewport",
    "python:auto:low-work","python:auto:work-limit","python:auto:unsupported","python:auto:sparse-scene",
    "python:auto:latched","python:fallback:missing","python:fallback:incomplete","python:fallback:process",
    "python:fallback:timeout","python:fallback:integrity","python:fallback:unsupported",
    "rust:BPR1","rust:BPR1:auto",
}

def backend_label(status):
    return status if isinstance(status,str) and status in _STATUS else "unknown"

class Feedback:
    """Bounded instance-local receipts. No frame bytes, notes or user IDs."""
    def __init__(self):
        self._receipts=deque(maxlen=64)
    def record(self,scene,generation,desired,disposition,status):
        self._receipts.append(FrameReceipt(scene,generation,desired,disposition,backend_label(status)))
    def snapshot(self):
        return tuple(self._receipts)
    def clear(self):
        self._receipts.clear()


class PreviewState(str, Enum):
    CLOSED = "closed"
    EMPTY = "empty"
    CURRENT = "current"
    PENDING = "pending"
    PENDING_PREVIOUS = "pending_previous"
    FAILED = "failed"
    FAILED_PREVIOUS = "failed_previous"

@dataclass(frozen=True)
class PreviewStatus:
    state: PreviewState
    desired_generation: int
    displayed_generation: int | None
    message_zh: str

def preview_status(*, closing, has_faces, generation, displayed_generation, has_frame, error):
    """Deterministic viewport status; never uses a model or judges scene contents."""
    previous = displayed_generation if has_frame and 0 <= displayed_generation <= generation else None
    if closing:
        state, message, previous = PreviewState.CLOSED, "预览已关闭", None
    elif not has_faces:
        state, message, previous = PreviewState.EMPTY, "尚未载入预览", None
    elif error:
        if previous is not None and previous < generation:
            state, message = PreviewState.FAILED_PREVIOUS, "本次更新失败，当前显示的是上一帧。"
        else:
            state, message, previous = PreviewState.FAILED, "本次预览更新失败，画面状态未确认。", None
    elif previous == generation:
        state, message = PreviewState.CURRENT, "当前预览已更新"
    elif previous is not None:
        state, message = PreviewState.PENDING_PREVIOUS, "正在更新视角，暂时显示上一帧。"
    else:
        state, message = PreviewState.PENDING, "正在更新视角…"
    return PreviewStatus(state, generation, previous, message)
