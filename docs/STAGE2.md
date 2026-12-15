# Stage 2.1 — optional Java Bio-Formats backend

Status: prototype implementation; tests pending. No VSI/XLEF real sample verified.
Requires a separately obtained Bio-Formats 8.x package JAR and Java; JPype optional.
CI attempts version 8.3.0 with Java 17, synthetic OME-TIFF and RGB TIFF.
The JAR is not committed or distributed. Download integrity pinning and final
project license review are pending. JVM heap defaults to 512 MiB if started here;
not a guarantee of total process RSS. A pre-existing JVM may use a different version.
Source paths returned by getUsedFiles are local metadata; avoid public sharing.

    python -m pip install -e ".[bioformats,test]"
    python -m bioslide example.vsi --backend bioformats --jar /path/to/bioformats_package.jar --series 0 --z 0 --t 0 --roi 0 0 0 128 128

Choose series/Z/T explicitly. Preserve native dtype, named channels, physical X/Y
pixel size where provided, and per-level geometry. Indexed and complex packed
layouts rejected. No RGB display transform, no projection. ROI output guard does
not guarantee that upstream decoding will be memory bounded for every file.
Keep original vendor companion files and relative paths intact. No automatic
repair or stitching. Next: real VSI/XLEF fixtures, missing-file diagnostics,
per-series listing, OpenSlide and tiled TIFF adapters.

## License review (initial, not legal advice)
NumPy BSD-3-Clause; tifffile BSD-3-Clause; pytest MIT; JPype Apache-2.0.
Bio-Formats combines BSD and GPL components, including GPL vendor readers.
Separately obtained JAR does not by itself resolve combined-distribution obligations.
OpenSlide LGPL-2.1, Qt bindings and other dependencies to be assessed individually.
No binaries redistributed; choose project license and audit actual versions,
notices, JVM, dependencies and sample permissions before public package release.
Upstream references:
- https://bio-formats.readthedocs.io/en/v8.3.0/supported-formats.html
- https://downloads.openmicroscopy.org/bio-formats/8.3.0/api/loci/formats/ImageReader.html
- https://github.com/ome/bioformats
- https://github.com/jpype-project/jpype
