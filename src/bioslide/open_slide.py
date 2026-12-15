"""Conservative suffix routing, explicit overrides; no silent fallback."""
from pathlib import Path
from .reader import ReaderError

BIOFORMATS={".vsi",".xlef",".xlif",".lof",".lif",".czi",".nd2",".oib",".oif",".aqproj",".tfcyto"}
OPENSLIDE={".svs",".ndpi",".mrxs",".scn",".vms",".vmu",".bif",".svslide"}
TIFF={".tif",".tiff",".btf",".bigtiff",".qptiff"}


def select_backend(path):
    suffix=Path(path).suffix.lower()
    if suffix in BIOFORMATS:
        return "bioformats"
    if suffix in OPENSLIDE:
        return "openslide"
    if suffix in TIFF:
        return "tiled-tiff"
    if suffix==".ets":
        raise ReaderError("Open the parent VSI, not its companion ETS file.")
    raise ReaderError(f"No automatic backend for {suffix!r}; choose explicitly")


def open_slide(path,*,backend="auto",jar=None,series=None,z=None,t=None,**kwargs):
    backend=select_backend(path) if backend=="auto" else backend
    if backend=="bioformats":
        if any(v is None for v in (jar,series,z,t)):
            raise ReaderError("Bio-Formats requires jar, series, z and t")
        from .bioformats_reader import BioFormatsReader
        return BioFormatsReader(path,jar=jar,series=series,z=z,t=t,**kwargs)
    if z is not None or t is not None or jar is not None:
        raise ReaderError("Z/T and JAR options belong to Bio-Formats")
    if backend=="openslide":
        if series is not None:
            raise ReaderError("OpenSlide does not support series selection")
        from .openslide_reader import OpenSlideReader
        return OpenSlideReader(path,**kwargs)
    if backend=="tiff":
        if series not in (None,0):
            raise ReaderError("Mapped TIFF supports one series only")
        from .tiff_reader import MappedTiffReader
        return MappedTiffReader(path,**kwargs)
    if backend=="tiled-tiff":
        from .tiled_tiff_reader import TiledTiffReader
        # Do not silently choose one scene in a multi-series file.
        if series is None:
            import tifffile
            with tifffile.TiffFile(path) as tif:
                if len(tif.series)!=1:
                    raise ReaderError("Multiple TIFF series: select series explicitly")
            series=0
        return TiledTiffReader(path,series=series,**kwargs)
    raise ReaderError(f"Unknown backend: {backend}")
