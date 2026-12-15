# Stage 3.1–3.2 / desktop viewer prototype

PySide6 optional desktop viewer; CPU rendering, source read-only.
Stage 2.6 metadata/geometry CI succeeded (49463821578, 49463821527, 49463821505).
Real XLEF still not verified; parallel validation remains on roadmap.

Install from repository:
    python -m pip install -e ".[gui,tiled,openslide]"
    python -m bioslide.viewer

Optional vendor formats:
    python -m pip install -e ".[bioformats]"
Obtain Java and Bio-Formats JAR separately; select it on first vendor file open
or set BIOSLIDE_BF_JAR. Choose scene/Z/T explicitly. No bundled Java.

Current: resizable desktop, single-file dialog/drop, scene selection, pan,
cursor-anchored wheel zoom, fit, DPI-aware native pixel zoom, grayscale channel
selection or explicitly chosen first-three RGB preview, metadata panel.
Tile rendering uses bounded visible regions, 64 MiB display LRU, no per-tile
auto-contrast. Native arrays remain unchanged. Float display assumes 0–1;
other windows/fluorescence LUT and global exposure are later stages.
One tile per Qt event-loop turn, not a background decoder; slow vendor calls
and file opening may still block. Full views with >192 tiles and no suitable
pyramid level require zooming in; no synthesized overview yet. No rotation,
navigation thumbnail, scale-bar drawing, multi-file memory, ROI or export yet.
No physical desktop or low-memory performance certification.
CI exercises offscreen Qt, synthetic and generated TIFF plus real SVS fixture.
New results pending. PySide6 LGPL/GPL/commercial terms and dependencies require
final distribution audit. No EXE.
