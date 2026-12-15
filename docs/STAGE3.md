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


## 0.3.1 update
Windows GUI smoke succeeded; Linux failed at import with missing libEGL.so.1
(run 49465258044). Add Linux runtime packages and switch to PySide6 Essentials
(no WebEngine/PDF/addons required). New CI pending.
Multiple files and immediate folder children can be added to the list; double
click to switch. One open reader at a time. In-memory per-file center, zoom,
rotation, channel selection and selected series/Z/T retained; no persistence
across restart and no alternative scene selection for previously opened path yet.
Arbitrary angle rotation via numeric control, inverse coordinate transform for
pan/zoom and visible tile bounds. View rotation only; original pixels unchanged.
Navigator thumbnail, flipping, native export, asynchronous decoding and scale
bar still pending. No physical desktop acceptance or EXE build.

## 0.3.2 update
0.3.1 all CI passed (49465684829 and related runs). New flips, orientation reset, physical scale bar with anisotropic X/Y and rotation, percent zoom input, source-coordinate navigator and click-to-center. Overview is read only if last pyramid level is <=1024 in each axis and <=8 MiB selected native output; otherwise geometry-only navigation, explicitly labeled. This is not yet a general large-image thumbnail solution. Native zoom accounts for device DPI; optical objective magnification input still pending. No cross-restart state, background workers or XLEF validation. New CI pending. No EXE.

## 0.3.3 update
V0.3.2 CI all passed (49466169453 and related runs). Free numeric equivalent magnification, including fractional 63.25x; presets 2.5–80x are optional shortcuts. OpenSlide objective metadata, explicitly linked Bio-Formats/OME objective metadata only; no inference from MPP. Convention: original objective × physical-device-pixel zoom. This is a viewing convention, not calibrated optical magnification of the monitor; above original objective is digital enlargement. Missing objective disables optical entry and preserves percent zoom. Invalid/out-of-range entries rejected; physical zoom guard 1e-9–32 (not a fixed set of magnifications). Wheel anchor and Ctrl fine zoom (1.05 vs 1.25 per notch), double click zoom. New GUI and numeric tests submitted, results pending. Real XLEF, async decoding, persistent state and custom shortcuts still pending; no EXE.

## 0.3.4 update
V0.3.3 GUI, base and TIFF CI passed; Java rerun was still in progress when checked. Settings menu adds editable shortcuts with duplicate rejection, default reset, left/middle drag and reverse wheel. Optional cross-restart view memory (off by default) uses local QSettings; stores path, source size/mtime, scene/shape/channel signature and viewing transform, not pixels. Reopen file manually and select its scene; no automatic file list or scene restoration across restart. Main-file signature is not a cryptographic dataset fingerprint; sidecar changes may go undetected. Turning the option off removes stored view records. Background decoding, real XLEF GUI validation and large slide performance still pending. New CI pending. No EXE.

## 0.3.5 update
V0.3.4 all CI passed (49468044926 and related runs). One background decoder per canvas; only one submitted operation at a time. Current viewport tiles prioritized by distance to center; pending viewport list replaced on refresh, stale scene/channel results discarded. Overview read shares the same serial worker. Coarser existing pyramid levels tried if tile budget exceeded. Reader creation/metadata and safe switch/close still synchronous; one active native call may delay switching or closing, and cannot be forcibly interrupted. No concurrent access to a reader, no claim of full process memory cap. Added controlled slow-reader responsiveness/stale-channel regression and real VSI background GUI test on Windows/Linux. Tests pending. Very large images without sufficiently small pyramid remain limited; actual performance measurement and XLEF validation pending. No EXE.
