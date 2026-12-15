"""Inspect supported TIFF metadata without reading the entire image."""
import argparse
import json
from dataclasses import asdict
from .tiff_reader import MappedTiffReader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    args = parser.parse_args()
    with MappedTiffReader(args.path) as reader:
        print(json.dumps(asdict(reader.info), indent=2))


if __name__ == "__main__":
    main()
