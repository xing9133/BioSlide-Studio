# BioSlide Studio

科研数字切片工作站 / Research whole-slide imaging workstation

**0.2.1-dev0 — reader prototype, not a validated release.**
CPU-first, offline-first, source-preserving. Research only, not clinical diagnosis.
Stage 1 and Stage 2.1 Java integration passed CI (49461908743, 49462197415,
49462194826). OpenSlide RGBA backend and real VSI/SVS fixture checks added;
results pending. XLEF sample verification pending. No GUI or installer.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python -m bioslide path/to/uncompressed.tif
```

- [Roadmap](docs/ROADMAP.md)
- [Stage 1](docs/STAGE1.md)
- [Stage 2 Java backend](docs/STAGE2.md)
- [Real vendor samples and OpenSlide limitations](docs/VENDOR-SAMPLES.md)

Final source license pending dependency review. Public visibility does not
itself grant reuse rights. Never upload unpublished or identifiable clinical data.
