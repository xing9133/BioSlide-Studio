# Stage 2.6 metadata and viewport foundation
Previous tiled TIFF, Java and base CI passed (49463353244, 49463353225, 49463353320).
New: Bio-Formats and TIFF scene enumeration via CLI --list-series, OME physical X/Y units and channel names in tiled TIFF, explicit inch/cm TIFF resolution conversion, pure viewport tile geometry with clipped boundary tiles and tile budget. No GUI yet.
XLEF: official samples are documented at https://docs.openmicroscopy.org/bio-formats/6.11.0/formats/leica-xlef.html ; directory retrieval remains blocked in current session. Python liffile (https://github.com/cgohlke/liffile) is an additional candidate, not integrated. Do not claim XLEF validated. Keep sample paths private unless licensed.
Calibration is metadata-derived, not independently calibrated; unknown units remain unknown. OME series mapping assumes standard image order, unsupported complex layouts remain excluded. No package build. New tests pending.
