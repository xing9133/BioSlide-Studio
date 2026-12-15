# Stage 1 / 0.1.0-dev0

Initial independent reader foundation. No GUI, no VSI or XLEF support yet.
Synthetic tests use procedural pixels and small generated TIFFs; no patient data.
The TIFF adapter supports only directly memory-mappable, single-series YX/CYX/YXS
layouts. Compressed/tiled layouts are explicitly rejected rather than fully decoded.
No physical calibration yet, so no scale-bar claim. The 64 MiB region guard bounds
native output, not total process RSS; the cache has a separate byte and item cap.
Reader instances and their cache must not be shared concurrently.
Future backends need explicit scene/Z/T and channel metadata selection.

Local: python -m pip install -e ".[test]" then python -m pytest -q.
CLI: python -m bioslide path/to/uncompressed.tif

Dependency review pending: NumPy, tifffile, pytest; optional future OpenSlide,
Bio-Formats, Qt. Before distribution verify actual versions, transitive notices,
model/sample permissions and choose project license. No SliceViewer code used.
No package or EXE release at this stage.
