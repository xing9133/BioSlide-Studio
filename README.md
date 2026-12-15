# BioSlide Studio

科研数字切片工作站 / Research whole-slide imaging workstation

**0.6.1-dev0 — desktop viewer prototype, not a validated release.**
CPU-first, offline-first, source-preserving. Research only, not clinical diagnosis.
Stage 2.6 metadata and viewport geometry tests passed. Real VSI and SVS fixture
jobs passed previously; real XLEF verification remains pending.
Windows/Linux GUI, rotation and multi-file CI passed. Navigator, flips, physical scale bar and percent zoom CI passed. Free equivalent magnification and wheel GUI tests passed. Custom shortcuts and local view persistence CI passed. Serial background decoding and real VSI GUI CI passed. Stage 4 fluorescence compositor/base tests passed; Java download failed and GUI result pending when inspected. Per-channel windows, gamma and histogram passed base and Linux GUI tests; Windows GUI blocked by SVS DNS failure. Java and vendor smoke passed. RGB correction and recipes submitted; base, TIFF and vendor CI passed, GUI/Java pending at initial check. Stage 5 ROI geometry/base, TIFF and Java CI passed; GUI pending at inspection. Native TIFF/BigTIFF and display ROI export CI passed. Persistent ROI annotation and overlap prevention CI passed. Legacy XML base/TIFF/Java tests passed; GUI was pending at inspection. GeoJSON exchange and full portable ROI backups submitted; vendor write-back not implemented. No installer.

    python -m pip install -e ".[gui,tiled,openslide]"
    python -m bioslide.viewer

For vendor microscopy formats install the optional bioformats extra and obtain
Java and Bio-Formats JAR separately. See [Stage 3](docs/STAGE3.md).

- [Roadmap](docs/ROADMAP.md)
- [Stage 4 fluorescence](docs/STAGE4.md)
- [Stage 5 ROI](docs/STAGE5.md)
- [Stage 1](docs/STAGE1.md)
- [Java backend](docs/STAGE2.md)
- [Real vendor samples](docs/VENDOR-SAMPLES.md)
- [Chunked TIFF](docs/STAGE2-TIFF.md)
- [Metadata and viewport geometry](docs/STAGE2-METADATA.md)

Final license pending dependency review. Public visibility does not grant reuse
rights. Never upload unpublished or identifiable clinical data.

Experimental local SSI adapter: [validation guide](docs/SSI-VALIDATION.md). Copy-only write, real vendor validation pending.

SSI GUI connection/read/copy-only write and annotation identity conflict protection submitted. Real vendor validation still pending.

Historical crop search: bounded CPU normalized correlation, manual candidate review only. See docs/CROP-RELOCATION.md.

Multi-slide project snapshots (.bioslide): see docs/PROJECT-ARCHIVE.md. CI pending.

Multi-ROI batch export, export-only channel aliases and rectangle geometry CSV submitted; see docs/STAGE5.md. CI pending.

Stage 6.1 explicit dual-engine local analysis handoff: [guide](docs/ANALYSIS-BRIDGE.md). Not a direct receiver integration or quantitative validation.

Stage 6.2–6.4 receiver adapters and explicit local launcher submitted across three repositories; validation pending.
