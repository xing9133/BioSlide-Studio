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

## 0.5.1 export prototype
Native exact axis-aligned single-channel tiled TIFF/BigTIFF (all channels, preserved dtype and pixel values, calibrated resolution tags when known), no display annotation. OpenSlide decoded RGBA rejected as native microscopy. Rotated rectangles produce display derivatives only using nearest-neighbour pixel-center sampling at level zero; angle modulo 180, not screen-flip ordering. Bounded display RGB8 PNG/TIFF/JPEG; 16 million pixel cap per output. Display single channels and current merge/RGB/gray, optional scale and ASCII channel index labels, manifest mapping indices to names and recording geometry, calibration and display recipe. JPEG lossy. No raw rotated data or quantitative use of annotated display. GUI export selected ROI in separate worker with modal cancel, waits for active native read before switching ownership; temporary bundle cleaned on cancellation/failure, existing directory rejected. Native TIFF streamed by tile, not entire ROI. Not yet batch multi-ROI export, full measurement or real large-slide performance validation. New tests pending. No EXE.

## 0.5.2 ROI annotation and duplicate prevention
0.5.1 all four CI workflows passed. Per-ROI stable ID, group, name, note and successful GUI export count; group-colored overlays in canvas and navigator. New-ROI group input and selected-ROI annotation dialog. Positive polygon intersection area (including rotated rectangles) blocks a new ROI by default, shows intersection fraction of new/old area. Touching borders allowed, explicit one-time override. Local QSettings archive automatically saved on ROI changes for opened real files and restored on restart, independently of optional view persistence. Key includes resolved path, main-file size/mtime, selected scene and metadata signature; moved/modified files or changed metadata use a different key, old record retained. Sidecar modifications, copied files and adjacent sections are not detected; not tissue-level duplicate identification. Corrupt archive is not overwritten. Successful GUI export updates count; manifest includes annotation and stable ID, destination name includes ID prefix. No source edits or network upload. Demo/fake paths not persistable. Tests overlap, rotated geometry, source changes, restart and one-time override submitted; CI pending. No EXE. Portable project archive and multi-ROI export remain pending.

## 0.5.3 historical migration
V0.5.2 all four workflows passed. See [legacy annotations](LEGACY-ANNOTATIONS.md) for reviewed XML subset, conservative historical exclusion boxes and per-open history acknowledgment. Not real vendor XML validated. CI pending.

## 0.5.9 batch export and rectangle geometry
0.5.8 final four workflows passed, including project restore and prior preview reset. New GUI batch chooser defaults to unexported native ROIs, permits explicit repeated export confirmation; historical guards rejected in core and UI. Per-slide session export-only ASCII aliases (1–40 chars, unique), manifest stores original names and aliases, filenames retain index; no change to native data, channel names or display recipes. Label may not fit very small image, manifest records requested label. Batch uses one reader and same display settings, stages all output in temp sibling directory and publishes on success; failure/cancel removes staged batch. No overwrite. Mixed rotation disables raw export for whole selection; separate unrotated batch required. Counts updated only after successful publication, local autosave, no cross-slide batch yet. Rectangle pixel/physical area, perimeter and side lengths, CSV UTF-8 BOM with formula escaping. Correct anisotropic rotated area uses determinant, not product of side lengths. Historical rectangle metrics are protective bbox only. Unknown calibration leaves physical values blank. No free line/polygon tool yet. New tests pending. No EXE. Real vendor writeback and real tissue relocation pending.

## 0.6.5 manual measurements
Independent line (two clicks) and simple polygon (vertices then right-click/Enter; Escape cancels) in level-zero coordinates. No ROI creation, export count or history exclusion changes. Bounds, duplicates, zero area, self intersections and retracing rejected; up to 256 vertices, 500 records/scene. X/Y calibration used independently, unknown calibration yields pixel units only. Separate editable group/name/note and CSV with vertices; display toggle. Local source-specific autosave plus optional project measurements; identity conflicts reject merge. Relink follows existing manual source metadata validation. New tests submitted. No new algorithm or EXE. V0.6.4 five workflows passed.

## 0.6.6 optional cross-slide export
Only slides reviewed in the current session with saved ROI/view snapshot are offered; manually selected ROI IDs, default unexported, no shared coordinates or automatic selection. Per-slide saved recipe and channels, optional raw TIFF for all compatible ROIs, display PNG, optional scale and labels. One independent reader at a time, same exact source signature and scene; whole output staged before publication. Local ROI archive preflight and postflight prevent overwriting changed snapshots. Counter updates occur after publication; settings write failure is reported and output retained. Does not auto-restore old project review acknowledgements. Source changes block ROI archive writes using the existing opening signature. CI pending. Stage 7 only image-layout; no mechanism graphics integrations.
