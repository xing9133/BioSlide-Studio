"""Physical sizes are expressed in micrometres; unknown values stay unknown."""
import math
import xml.etree.ElementTree as ET

_UNITS={"µm":1.0,"μm":1.0,"um":1.0,"nm":.001,"mm":1000.0,"cm":10000.0,"m":1e6,"pm":1e-6}


def positive(value):
    try:
        v=float(value)
        return v if math.isfinite(v) and v>0 else None
    except (ValueError,TypeError,OverflowError):
        return None


def ome_metadata(xml,series,count):
    if not xml:
        return None,None,None
    try:
        root=ET.fromstring(xml)
        images=root.findall("{*}Image")
        pixels=images[series].find("{*}Pixels")
        if pixels is None:
            return None,None,None
        def size(axis):
            v=positive(pixels.get("PhysicalSize"+axis))
            factor=_UNITS.get(pixels.get("PhysicalSize"+axis+"Unit","µm"))
            return positive(v*factor) if v is not None and factor is not None else None
        channels=pixels.findall("{*}Channel")
        names=None
        if len(channels)==count and all(c.get("SamplesPerPixel","1")=="1" for c in channels):
            names=tuple(c.get("Name") or f"channel-{i+1}" for i,c in enumerate(channels))
        return size("X"),size("Y"),names
    except (ET.ParseError,IndexError,AttributeError):
        return None,None,None


def tiff_resolution(page):
    tags=page.tags
    unit=tags.get("ResolutionUnit")
    if unit is None:
        return None,None
    factor={2:25400.0,3:10000.0}.get(int(unit.value))
    if factor is None:
        return None,None
    def axis(name):
        tag=tags.get(name+"Resolution")
        if tag is None:
            return None
        value=tag.value
        if isinstance(value,tuple):
            value=value[0]/value[1] if value[1] else None
        v=positive(value)
        return positive(factor/v) if v is not None else None
    return axis("X"),axis("Y")


def ome_objective(xml,series):
    if not xml:
        return None
    try:
        root=ET.fromstring(xml)
        image=root.findall("{*}Image")[series]
        instrument=image.find("{*}InstrumentRef")
        objective=image.find("{*}ObjectiveSettings")
        if instrument is None or objective is None:
            return None
        iid,oid=instrument.get("ID"),objective.get("ID")
        if not iid or not oid:
            return None
        for inst in root.findall("{*}Instrument"):
            if inst.get("ID")==iid:
                for obj in inst.findall("{*}Objective"):
                    if obj.get("ID")==oid:
                        return positive(obj.get("NominalMagnification"))
    except (ET.ParseError,IndexError,AttributeError):
        pass
    return None
