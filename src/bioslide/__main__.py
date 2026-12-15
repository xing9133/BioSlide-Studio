"""Inspect a slide and optionally read a native ROI."""
import argparse
import json
from dataclasses import asdict
from .reader import Region
from .tiff_reader import MappedTiffReader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--backend", choices=["tiff", "bioformats"], default="tiff")
    parser.add_argument("--jar")
    parser.add_argument("--series", type=int)
    parser.add_argument("--z", type=int)
    parser.add_argument("--t", type=int)
    parser.add_argument("--roi", type=int, nargs=5, metavar=("LEVEL","X","Y","W","H"))
    args = parser.parse_args()
    if args.backend == "bioformats":
        if any(v is None for v in (args.jar,args.series,args.z,args.t)):
            parser.error("Bio-Formats requires --jar --series --z --t")
        from .bioformats_reader import BioFormatsReader
        reader = BioFormatsReader(args.path, jar=args.jar, series=args.series, z=args.z, t=args.t)
    else:
        reader = MappedTiffReader(args.path)
    with reader:
        data = asdict(reader.info)
        if args.backend == "bioformats":
            data.update(backend_version=reader.backend_version, series_count=reader.series_count,
                        size_z=reader.size_z, size_t=reader.size_t, used_files=reader.used_files)
        if args.roi:
            pixels = reader.read_region(Region(*args.roi))
            data["roi"] = {"shape": list(pixels.shape), "dtype": str(pixels.dtype)}
        print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
