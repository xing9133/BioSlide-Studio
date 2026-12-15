# BioSlide Studio

科研数字切片工作站 / Research whole-slide imaging workstation

**0.2.0-dev0 — early reader foundation, not a validated release.**
CPU-first, offline-first, source-preserving. Research only, not clinical diagnosis.

Stage 1 foundation passed Windows/Linux CI (run 49461908743).
Stage 2.1 adds an optional Bio-Formats Java region reader prototype; real
VSI/XLEF compatibility and new CI results are not yet verified.
No GUI or installation package.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python -m bioslide path/to/uncompressed.tif
```

- [Roadmap V2.0](docs/ROADMAP.md)
- [Stage 1 scope and limits](docs/STAGE1.md)
- [Stage 2.1 optional Bio-Formats backend](docs/STAGE2.md)

Planned: VSI/ETS, XLEF/XLIF/LOF, tiled WSI readers, multichannel visualization,
ROI export, measurement and scientific figure workflows. Final source license
pending dependency review; public visibility does not itself grant reuse rights.
Do not upload unpublished or identifiable clinical data.
