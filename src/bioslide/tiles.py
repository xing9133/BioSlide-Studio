"""Pure geometry for a future viewport; no full-slide reads."""
import math
from .reader import Region


def visible_tiles(info,level,bounds,tile_size=256,max_tiles=4096):
    """Bounds are level-zero pixel-edge coordinates (x0,y0,x1,y1).
    Return clipped level-space tiles intersecting the viewport.
    """
    if not 0<=level<len(info.levels) or tile_size<=0 or max_tiles<=0:
        raise ValueError("invalid level or tile budget")
    x0,y0,x1,y1=bounds
    if not all(math.isfinite(v) for v in bounds) or x1<=x0 or y1<=y0:
        raise ValueError("invalid bounds")
    lv=info.levels[level]
    left=max(0,min(lv.width,math.floor(x0/lv.downsample_x)))
    top=max(0,min(lv.height,math.floor(y0/lv.downsample_y)))
    right=max(0,min(lv.width,math.ceil(x1/lv.downsample_x)))
    bottom=max(0,min(lv.height,math.ceil(y1/lv.downsample_y)))
    if right<=left or bottom<=top:
        return ()
    xs=range(left//tile_size,(right-1)//tile_size+1)
    ys=range(top//tile_size,(bottom-1)//tile_size+1)
    if len(xs)*len(ys)>max_tiles:
        raise ValueError("viewport tile budget exceeded")
    return tuple(Region(level,x*tile_size,y*tile_size,
                        min(tile_size,lv.width-x*tile_size),
                        min(tile_size,lv.height-y*tile_size)) for y in ys for x in xs)


def choose_level(info,level0_pixels_per_screen_pixel):
    """Use coarsest resolution no coarser than requested display scale."""
    target=level0_pixels_per_screen_pixel
    if not math.isfinite(target) or target<=0:
        raise ValueError("invalid zoom")
    candidates=[(max(l.downsample_x,l.downsample_y),i) for i,l in enumerate(info.levels)
                if max(l.downsample_x,l.downsample_y)<=target]
    return max(candidates)[1] if candidates else 0
