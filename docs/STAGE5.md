# Stage 5.1–5.5 ROI geometry and selection
Stage 4.2 base, TIFF and real vendor tests passed; GUI and Java were running at initial inspection.
New source-coordinate ROI panel: pan/free drag/fixed pixels/fixed micrometres.
Fixed size is rounded to integer source-pixel counts (actual dimensions shown).
Free screen-aligned rectangle maps to source coordinates through inverse
rotation and flip; fixed angle explicitly references original image axes.
Angles modulo 180 describe geometry, not output orientation. Axis-aligned
rectangles snap to integer pixel edges; rotated shapes preserve center.
All four corners must lie inside original bounds; no silent clipping.
Physical lengths computed from X/Y calibration separately; missing calibration
rejects micrometre mode. For anisotropic pixels a rotated rectangle's axes
need not be physically orthogonal. Multiple ROIs (max 500 per slide), list,
locate, delete, session-only per-file state with main-file metadata signature.
Source changes can invalidate saved ROIs; sidecar changes are not fully detected.
Native level-zero region extraction helper preserves dtype and exact pixels
for unrotated rectangles only, subject to existing read budget. No GUI file
export, resampling, measurement, or BigTIFF streaming yet. No EXE.
New tests geometry, exact crop, and GUI mouse selection/rotation/state; pending.
Real XLEF, multichannel tissue accuracy, and physical desktop acceptance remain open.
