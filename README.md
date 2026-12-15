# BioSlide Studio

科研数字切片工作站 / Research whole-slide imaging workstation

**0.1.0-dev0 — early reader foundation, not a validated release.**
CPU-first, offline-first, source-preserving. Research only, not clinical diagnosis.

Current scope: bounded CYX native-pixel ROI API, procedural synthetic reader,
byte-limited tile cache, restricted read-only memory-mapped TIFF adapter, and
Windows/Linux CI. No GUI or VSI/XLEF support yet. No installation package.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python -m bioslide path/to/uncompressed.tif
```

- [Roadmap V2.0](docs/ROADMAP.md)
- [Stage 1 scope and limits](docs/STAGE1.md)

Planned: VSI/ETS, XLEF/XLIF/LOF, tiled WSI readers, multichannel visualization,
ROI export, measurement and scientific figure workflows. Final source license
pending dependency review; public visibility does not itself grant reuse rights.
Do not upload unpublished or identifiable clinical data.
