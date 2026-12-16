"""Optional Bio-Formats 8.x adapter, with user-provided JAR and Java.

Reads explicit series/Z/T and resolution rectangles. No implicit projection.
The JVM is process-wide and is not shut down by closing a slide.
"""
from pathlib import Path
from math import isfinite
from operator import index
import os
import re
import sys
import numpy as np
from .magnification import objective_value
from .vendor_bundle import MULTIFILE,require_version,fingerprint
from .reader import SlideReader, SlideInfo, Level, ReaderError, UnsupportedLayout, RegionTooLarge

_TYPES = {0: "i1", 1: "u1", 2: "i2", 3: "u2", 4: "i4", 5: "u4",
          6: "f4", 7: "f8"}


def default_jar():
    """Find the bundled reader without asking the user for an implementation file."""
    configured=os.environ.get('BIOSLIDE_BF_JAR')
    if configured and Path(configured).is_file():return str(Path(configured).resolve())
    roots=[Path(getattr(sys,'_MEIPASS',Path(sys.executable).parent)),
           Path(sys.executable).parent,Path(__file__).resolve().parents[2]]
    for root in roots:
        for relative in ('vendor/bioformats_package-8.5.0.jar','build/vendor/bioformats_package-8.5.0.jar'):
            candidate=root/relative
            if candidate.is_file():return str(candidate)
    return None


def _decode(raw, width, height, samples, dtype, little, interleaved):
    wire = np.dtype(dtype).newbyteorder("<" if little else ">")
    # Java byte[] is signed; the buffer preserves the bit pattern.
    flat = np.frombuffer(raw, dtype=wire)
    if flat.size != width * height * samples:
        raise ReaderError("unexpected Bio-Formats ROI byte count")
    if interleaved:
        return flat.reshape(height, width, samples).transpose(2, 0, 1)
    return flat.reshape(samples, height, width)


def _jvm_path(jpype):
    """Avoid a fatal JPype startup against a stale Windows Java 8 registry entry."""
    if os.name != 'nt':
        return jpype.getDefaultJVMPath()
    roots=[]
    if os.environ.get('JAVA_HOME'):
        roots.append(Path(os.environ['JAVA_HOME']))
    program_files=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))
    for folder in ('Eclipse Adoptium','Java','Microsoft'):
        base=program_files/folder
        if base.is_dir():roots.extend(sorted(base.iterdir(),reverse=True))
    try:
        default=Path(jpype.getDefaultJVMPath())
        roots.extend(default.parents[:4])
    except Exception:
        pass
    for root in roots:
        release=root/'release'
        dll=root/'bin'/'server'/'jvm.dll'
        if not release.is_file() or not dll.is_file():continue
        version=re.search(r'JAVA_VERSION="(\d+)(?:\.(\d+))?',release.read_text(encoding='utf-8',errors='replace'))
        if version:
            major=int(version[2]) if version[1]=='1' else int(version[1])
            if major>=17:return str(dll)
    raise ReaderError('未找到 Java 17+；请安装 64 位 Java 17/21，或设置 JAVA_HOME 后重启软件。')


def _open_java(jar, heap_mib):
    try:
        import jpype
    except ImportError as exc:
        raise ReaderError("Install optional dependency: pip install -e '.[bioformats]'") from exc
    jar = Path(jar).expanduser().resolve()
    if not jar.is_file():
        raise ReaderError("Bio-Formats JAR not found")
    heap_mib = index(heap_mib)
    if not 128 <= heap_mib <= 4096:
        raise ValueError("heap_mib must be between 128 and 4096")
    if not jpype.isJVMStarted():
        jpype.startJVM(_jvm_path(jpype),f"-Xmx{heap_mib}m", classpath=[str(jar)])
    try:
        return (jpype.JClass("loci.formats.ImageReader")(),
                jpype.JClass("loci.formats.MetadataTools").createOMEXMLMetadata(),
                jpype.JClass("ome.units.UNITS").MICROMETER,
                str(jpype.JClass("loci.formats.FormatTools").VERSION))
    except Exception as exc:
        raise ReaderError("Bio-Formats classes unavailable in active JVM; restart with the intended JAR") from exc


def _physical(metadata, series, axis, unit):
    quantity = getattr(metadata, "getPixelsPhysicalSize" + axis)(series)
    if quantity is None:
        return None
    value = float(quantity.value(unit).doubleValue())
    return value if isfinite(value) and value > 0 else None


def _objective(meta,series):
    # Resolve explicit objective/instrument references; never guess by MPP.
    try:
        target=meta.getObjectiveSettingsID(series)
        instrument=meta.getImageInstrumentRef(series)
        if target is None or instrument is None:
            return None
        for i in range(int(meta.getInstrumentCount())):
            if str(meta.getInstrumentID(i))!=str(instrument):
                continue
            for j in range(int(meta.getObjectiveCount(i))):
                if str(meta.getObjectiveID(i,j))==str(target):
                    return objective_value(meta.getObjectiveNominalMagnification(i,j))
    except Exception:
        # Optional metadata can be absent or unsupported by a vendor reader.
        return None
    return None


def _xlef_scalar_channels(path, scene_name, used_files, channels, dtype, width, height, samples):
    """Recognize Leica XLEF's wrapper flag when sources are plain scalar TIFFs.

    Some XLEF bundles report indexed color at the container level even though
    each channel is a separate MINISBLACK TIFF and openBytes returns its exact
    scalar samples. Require a matching source TIFF for every channel and reject
    palettes, RGB pixels, shape mismatches and unsupported sample types.
    """
    if Path(path).suffix.lower() != '.xlef' or samples != 1 or dtype.kind != 'u':
        return False
    try:
        import tifffile
        files={}
        for raw in used_files:
            p=Path(raw)
            files.setdefault(p.name.casefold(),[]).append(p)
        for c in range(channels):
            stem=(f'{scene_name}--C{c:02d}' if channels>1 else scene_name).casefold()
            matches=[p for name,rows in files.items() if name in (stem+'.tif',stem+'.tiff') for p in rows]
            if len(matches)!=1:return False
            with tifffile.TiffFile(matches[0]) as tif:
                page=tif.pages[0]
                if (page.photometric.name not in ('MINISBLACK','MINISWHITE') or page.colormap is not None
                        or int(page.samplesperpixel or 1)!=1 or page.dtype!=dtype
                        or tuple(page.shape)!=(height,width)):
                    return False
        return True
    except (ImportError,OSError,ValueError,IndexError,TypeError):
        return False


class BioFormatsReader(SlideReader):
    def __init__(self, path, *, jar, series, z, t, heap_mib=512, **kwargs):
        path = Path(path).resolve()
        if not path.is_file():
            raise ReaderError(f"Input file not found: {path}")
        series, z, t = (index(v) for v in (series, z, t))
        self._reader, meta, unit, self.backend_version = _open_java(jar, heap_mib)
        r = self._reader
        try:
            require_version(path,self.backend_version)
            r.setFlattenedResolutions(False)
            r.setMetadataStore(meta)
            r.setId(str(path))
            self.series_count = int(r.getSeriesCount())
            if not 0 <= series < self.series_count:
                raise ValueError(f"series out of range (count={self.series_count})")
            r.setSeries(series)
            r.setResolution(0)
            self.series, self.z, self.t = series, z, t
            self.jar = str(Path(jar).resolve())
            self.scene_name = str(meta.getImageName(series) or f"Series {series+1}")
            self.size_z, self.size_t = int(r.getSizeZ()), int(r.getSizeT())
            if not 0 <= z < self.size_z or not 0 <= t < self.size_t:
                raise ValueError("Z/T index out of range")
            self.used_files = tuple(str(f) for f in r.getUsedFiles())
            if path.suffix.lower() in MULTIFILE:
                self.opening_bundle=fingerprint(path,self.used_files)
            self._samples = int(r.getRGBChannelCount())
            self._effective = int(r.getEffectiveSizeC())
            code = int(r.getPixelType())
            if code not in _TYPES:
                raise UnsupportedLayout(f"unsupported Bio-Formats pixel type {code}")
            dtype = np.dtype(_TYPES[code])
            base_w, base_h = int(r.getSizeX()), int(r.getSizeY())
            indexed=bool(r.isIndexed())
            self._allow_indexed_scalar=indexed and _xlef_scalar_channels(
                path,self.scene_name,self.used_files,self._effective,dtype,base_w,base_h,self._samples)
            if indexed and not self._allow_indexed_scalar:
                raise UnsupportedLayout("indexed-color image requires explicit LUT handling")
            if self._samples not in (1, 3) or (self._samples == 3 and self._effective != 1):
                raise UnsupportedLayout("unsupported packed channel layout")
            levels = []
            for i in range(int(r.getResolutionCount())):
                r.setResolution(i)
                if (int(r.getPixelType()) != code or int(r.getRGBChannelCount()) != self._samples
                        or int(r.getEffectiveSizeC()) != self._effective or (r.isIndexed() and not self._allow_indexed_scalar)
                        or int(r.getSizeZ()) != self.size_z or int(r.getSizeT()) != self.size_t):
                    raise UnsupportedLayout("resolution layout differs from level zero")
                w, h = int(r.getSizeX()), int(r.getSizeY())
                levels.append(Level(w, h, base_w/w, base_h/h))
            r.setResolution(0)
            self.objective_power=_objective(meta,series)
            if self._samples == 3:
                names = ("Red", "Green", "Blue")
            else:
                names = tuple(str(meta.getChannelName(series,c) or f"channel-{c+1}")
                              for c in range(self._effective))
            super().__init__(SlideInfo(tuple(levels), names, dtype.str,
                                      _physical(meta, series, "X", unit),
                                      _physical(meta, series, "Y", unit),
                                      str(r.getFormat())), **kwargs)
        except BaseException:
            r.close()
            raise

    def _read_region(self, region, channels):
        r = self._reader
        r.setResolution(region.level)
        dtype = np.dtype(self.info.dtype)
        plane_bytes = region.width * region.height * self._samples * dtype.itemsize
        if plane_bytes > self.max_region_bytes:
            raise RegionTooLarge("packed source plane exceeds native region budget")
        out = np.empty((len(channels), region.height, region.width), dtype=dtype)
        def read_plane(c):
            p = r.getIndex(self.z, c, self.t)
            raw = r.openBytes(p, region.x, region.y, region.width, region.height)
            return _decode(memoryview(raw), region.width, region.height, self._samples,
                           dtype, bool(r.isLittleEndian()), bool(r.isInterleaved()))
        if self._samples == 3:
            plane = read_plane(0)
            for i, c in enumerate(channels):
                out[i] = plane[c]
        else:
            for i, c in enumerate(channels):
                out[i] = read_plane(c)[0]
        return out

    def _close(self):
        self._reader.close()


def list_series(path,*,jar,heap_mib=512):
    """Enumerate all scenes without reading pixel arrays."""
    path=Path(path).resolve()
    if not path.is_file():
        raise ReaderError(f"Input file not found: {path}")
    r,meta,unit,version=_open_java(jar,heap_mib)
    try:
        require_version(path,version)
        r.setFlattenedResolutions(False)
        r.setMetadataStore(meta)
        r.setId(str(path))
        if path.suffix.lower() in MULTIFILE:
            fingerprint(path,tuple(str(f) for f in r.getUsedFiles()))
        result=[]
        for i in range(int(r.getSeriesCount())):
            r.setSeries(i)
            r.setResolution(0)
            result.append({"series":i,"name":str(meta.getImageName(i) or f"Series {i+1}"),
                "width":int(r.getSizeX()),"height":int(r.getSizeY()),
                "size_c":int(r.getSizeC()),"size_z":int(r.getSizeZ()),"size_t":int(r.getSizeT()),
                "levels":int(r.getResolutionCount()),"pixel_size_x_um":_physical(meta,i,"X",unit),
                "pixel_size_y_um":_physical(meta,i,"Y",unit),"indexed":bool(r.isIndexed())})
        return result
    finally:
        r.close()
