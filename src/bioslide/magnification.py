"""Equivalent viewing magnification, not new optical resolution."""
import math

ZOOM_MIN=1e-9
ZOOM_MAX=32.0

def objective_value(value):
    try:
        n=float(value)
    except (TypeError,ValueError,OverflowError):
        return None
    return n if math.isfinite(n) and n>0 else None

def optical_to_zoom(value,objective):
    n,obj=objective_value(value),objective_value(objective)
    if n is None or obj is None:
        raise ValueError("请输入有效正数倍率；必须具备原始物镜信息。")
    ratio=n/obj
    if not ZOOM_MIN<=ratio<=ZOOM_MAX:
        raise ValueError(f"倍率超出数字缩放范围（{obj*ZOOM_MIN:g}–{obj*ZOOM_MAX:g}×）。")
    return ratio

def zoom_to_optical(physical_zoom,objective):
    obj=objective_value(objective)
    z=objective_value(physical_zoom)
    if obj is None or z is None:
        return None
    return z*obj
