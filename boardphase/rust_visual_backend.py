"""BPR1 bridge: validates and prepares a conventional visual triangle mesh.
Experimental optional visual backend. It performs no EDA actions and changes no files.
"""
import math
import os
import struct
import subprocess
from pathlib import Path
from math import cos,sin,radians
import numpy as np
from .visual_native_package import resolve_native

RECORD = np.dtype([('points','<f8',(3,3)),('den','<f8'),('box','<u4',(4,)),('rgba','u1',(4,))], align=False)
assert RECORD.itemsize == 100


def prepare(faces,colors,width,height,yaw,pitch,zoom):
    if type(width) is not int or type(height) is not int or not 1<=width<=896 or not 1<=height<=896:
        raise ValueError('BPR1 dimensions')
    faces=np.asarray(faces);colors=np.asarray(colors)
    if faces.dtype!=np.float64 or faces.ndim!=3 or faces.shape[1:]!=(3,3) or len(faces)>40000 or not np.isfinite(faces).all() or np.max(np.abs(faces), initial=0)>1e3:
        raise ValueError('BPR1 geometry')
    if colors.dtype!=np.uint8 or colors.shape!=(len(faces),4):
        raise ValueError('BPR1 colors')
    if not all(math.isfinite(v) for v in (yaw,pitch,zoom)) or not 0<zoom<=8:
        raise ValueError('BPR1 camera')
    cy,sy=cos(radians(yaw)),sin(radians(yaw));cp,sp=cos(radians(pitch)),sin(radians(pitch))
    rotation=np.array([[cy,0,-sy],[-sy*sp,cp,-cy*sp],[sy*cp,sp,cy*cp]])
    pts=faces@rotation.T
    normals=np.cross(pts[:,1]-pts[:,0],pts[:,2]-pts[:,0]);lengths=np.linalg.norm(normals,axis=1)
    shade=.55+.45*np.abs(normals@np.array([.25,.35,.90]))/np.maximum(lengths,1e-12)
    rgb=np.clip(np.rint(colors[:,:3]*shade[:,None]),0,255).astype(np.uint8)
    scale=min(width,height)*.42*zoom;pts[:,:,:2]*=scale;pts[:,:,0]+=width/2;pts[:,:,1]=height/2-pts[:,:,1]
    alpha=colors[:,3]; opaque=np.flatnonzero(alpha==255);blended=np.flatnonzero(alpha<255)
    blended=blended[np.argsort(pts[blended,:,2].mean(axis=1))]
    minimum=pts[:,:,:2].min(axis=1);maximum=pts[:,:,:2].max(axis=1)
    margin=np.maximum(1e-8,(maximum-minimum)*2e-8)
    lo=np.maximum(np.ceil(minimum-.5-margin),[0,0]).astype(np.int64)
    hi=np.minimum(np.floor(maximum-.5+margin),[width-1,height-1]).astype(np.int64)
    a,b,c=pts[:,0],pts[:,1],pts[:,2]
    den=(b[:,1]-c[:,1])*(a[:,0]-c[:,0])+(c[:,0]-b[:,0])*(a[:,1]-c[:,1])
    valid=(lengths>=1e-12)&(np.abs(den)>=1e-9)&(lo<=hi).all(axis=1)
    order=np.concatenate((opaque,blended));order=order[valid[order]]
    records=np.empty(len(order),dtype=RECORD)
    records['points']=pts[order]; records['den']=den[order]
    records['box']=np.concatenate((lo[order],hi[order]),axis=1)
    records['rgba'][:,:3]=rgb[order];records['rgba'][:,3]=alpha[order]
    return struct.pack('<4sIII',b'BPR1',width,height,len(records))+records.tobytes()


# Explicit installed optional package, not a PATH lookup or shell command.
MIN_FACES = 1024  # Conservative pilot threshold, not a learned optimal cutoff.
TIMEOUT_SECONDS = 3


# Frozen from prior measured fixture envelope, not tuned on the new holdout.
AUTO_MIN_PIXELS = 100_000
AUTO_MIN_VISIBLE = 512
AUTO_MIN_WORK = 100_000
NATIVE_MAX_WORK = 150_000_000

def opted_in():
    return os.environ.get("BOARDPHASE_EXPERIMENTAL_RASTER") == "1"

def auto_opted_in():
    return os.environ.get("BOARDPHASE_EXPERIMENTAL_RASTER") == "auto"

def projected_work(raw):
    records=np.frombuffer(raw, dtype=RECORD, offset=16)
    boxes=records["box"].astype(np.uint64)
    work=int(np.sum((boxes[:,2]-boxes[:,0]+1)*(boxes[:,3]-boxes[:,1]+1),dtype=np.uint64))
    return len(records),work

def auto_projection_reason(raw):
    visible,work=projected_work(raw)
    if work>NATIVE_MAX_WORK:
        return "work-limit"
    if visible<AUTO_MIN_VISIBLE or work<AUTO_MIN_WORK:
        return "low-work"
    return None



def render_visual(original, args, *, experimental=False, auto_routing=False, scene_hint=None, executable=None):
    """Return full frame and explicit source status; original Python is the default.

    This adapter is only for the optional viewport, not validation or native CAD.
    An unavailable/rejected Rust frame never leaves a partial visible buffer.
    """
    if not experimental:
        return original(*args), "python:auto:latched" if auto_routing else "python:default"
    faces, colors, width, height, yaw, pitch, zoom = args
    if len(faces) < MIN_FACES:
        return original(*args), "python:auto:small" if auto_routing else "python:small"
    raw=None
    if auto_routing:
        if scene_hint is not None and scene_hint < AUTO_MIN_VISIBLE:
            return original(*args), "python:auto:sparse-scene"
        if width*height < AUTO_MIN_PIXELS:
            return original(*args), "python:auto:small-viewport"
        try:
            raw=prepare(faces,colors,width,height,yaw,pitch,zoom)
        except (ValueError,TypeError,OverflowError):
            return original(*args), "python:auto:unsupported"
        reason=auto_projection_reason(raw)
        if reason is not None:
            # No native package check, process or latch for unsupported/cheap workloads.
            return original(*args),"python:auto:"+reason
    if executable is None:
        resolved = resolve_native()
        if resolved.executable is None:
            return original(*args), "python:fallback:" + resolved.status
        binary = resolved.executable
    else:
        # Explicit path only for isolated test seam. No environment/PATH lookup.
        binary = Path(executable)
    if not binary.is_file():
        return original(*args), "python:fallback:missing"
    if raw is None:
        try:
            raw = prepare(faces, colors, width, height, yaw, pitch, zoom)
        except (ValueError, TypeError, OverflowError):
            return original(*args), "python:fallback:unsupported"
    try:
        result = subprocess.run([str(binary)], input=raw, capture_output=True,
                                timeout=TIMEOUT_SECONDS, check=True)
    except subprocess.TimeoutExpired:
        return original(*args), "python:fallback:timeout"
    except (OSError, subprocess.CalledProcessError):
        return original(*args), "python:fallback:process"
    if len(result.stdout) != width * height * 4:
        return original(*args), "python:fallback:incomplete"
    frame = np.frombuffer(result.stdout, np.uint8).reshape((height,width,4))
    if not np.all(frame[:,:,3] == 255):
        return original(*args), "python:fallback:incomplete"
    return frame.copy(), "rust:BPR1:auto" if auto_routing else "rust:BPR1"
