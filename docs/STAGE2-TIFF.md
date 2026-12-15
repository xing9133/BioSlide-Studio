# Stage 2.5: chunked TIFF and unified reader dispatch

V0.2.1 real VSI (one sample, Linux) and SVS (one sample, Windows/Linux) jobs
passed in run 49463127664. This is limited fixture validation, not universal
compatibility. XLEF sample verification remains outstanding. The official
Leica-XLEF directory could not be retrieved during this update; no download
or redistribution rights are assumed.

V0.2.2 adds tifffile/Zarr 3 read-only chunk access, restricted YX/CYX/YXS series,
explicit series selection, pyramid levels, per-region and per-chunk limits.
The limits are not whole-process RSS guarantees; parallelism inside Zarr and
codecs may allocate extra memory. No physical calibration or OME channel names
for tiled TIFF yet; use Bio-Formats for explicit Z/T and metadata. Unsupported
layouts fail rather than silently load full frames. JPEG may already be lossy
in source TIFF; decoded pixels are not necessarily original acquisition pixels.

Routing is by suffix, not magic byte identification. Override explicitly when
necessary; there is no silent fallback. ETS companion files are not standalone.
Optional tiled dependencies need further license and distribution review.
No GUI, package or EXE.

    python -m pip install -e ".[test,tiled]"
    python -m bioslide example.tif --roi 0 0 0 128 128
    python -m pip install -e ".[openslide]"
    python -m bioslide example.svs --roi 0 0 0 128 128
    python -m bioslide example.vsi --jar /path/to/bioformats_package.jar --series 0 --z 0 --t 0

Tests generated compressed TIFF/BigTIFF with pyramid and RGB, cross-tile ROI,
chunk cap, dispatch. New results pending. Next: physical calibration, series
enumeration, real pyramidal TIFF and XLEF, large-slide benchmarking.
