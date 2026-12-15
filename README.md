# BioSlide Studio

科研数字切片工作站 / Research whole-slide imaging workstation

**0.2.3-dev0 — reader prototype, not a validated release.**
CPU-first, offline-first, source-preserving. Research only, not clinical diagnosis.

Stage 1 and Java integration passed CI. Real VSI and SVS fixture jobs passed
(run 49463127664). New chunked TIFF/BigTIFF pyramid adapter and unified suffix
dispatch passed CI. Metadata and viewport geometry additions pending CI. XLEF real sample verification remains pending.
No GUI or installer.

    python -m pip install -e ".[test,tiled]"
    python -m pytest -q
    python -m bioslide path/to/example.tif

- [Roadmap](docs/ROADMAP.md)
- [Stage 1](docs/STAGE1.md)
- [Java backend](docs/STAGE2.md)
- [Real vendor samples](docs/VENDOR-SAMPLES.md)
- [Chunked TIFF and unified dispatch](docs/STAGE2-TIFF.md)
- [Metadata and viewport geometry](docs/STAGE2-METADATA.md)

Final license pending dependency review. Public visibility does not itself grant
reuse rights. Never upload unpublished or identifiable clinical data.
