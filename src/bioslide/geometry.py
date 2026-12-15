"""Display calibration; no assumption of square pixels."""
import math

def scale_bar(px,py,zoom,angle,max_pixels=140):
    if any(v is None or not math.isfinite(v) or v<=0 for v in (px,py,zoom,max_pixels)):
        return None
    if not math.isfinite(angle):
        return None
    theta=math.radians(angle)
    um_per_screen=math.hypot(px*math.cos(theta),py*math.sin(theta))/zoom
    max_um=max_pixels*um_per_screen
    power=10**math.floor(math.log10(max_um))
    length=max(k*power for k in (1,2,5) if k*power<=max_um)
    return length,length/um_per_screen
