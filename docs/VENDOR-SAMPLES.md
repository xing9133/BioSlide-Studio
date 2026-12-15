# Stage 2 real-format checks

Stage 2.1 Java integration and base CI succeeded (49462197415, 49462194826).
Stage 2.2 VSI and Stage 2.4 OpenSlide initial tests added; results pending.
- VSI: Aafke Gros, Zenodo 17590655, CC BY 4.0, https://downloads.openmicroscopy.org/images/CellSens/zenodo-17590655/readme.txt . Preserve original .vsi and ETS hierarchy. Sizes pinned from OME directory; download hashes printed, not yet pinned. This is a microscopy dataset, not proof of large tissue slide performance.
- SVS: CMU-1-Small-Region, CC0, https://openslide.cs.cmu.edu/download/openslide-testdata/Aperio/CMU-1-Small-Region.svs . SHA256 from https://pyslyde.readthedocs.io/en/latest/api/generated/pyslyde.datasets.html . One-level real slide, not a pyramid stress test.
- XLEF: official public sample collection https://downloads.openmicroscopy.org/images/Leica-XLEF/ . Leica contribution https://www.openmicroscopy.org/2022/02/24/bio-formats-6-9-0.html . Explicit redistribution license not yet confirmed; no copying into repo. Local test: set BIOSLIDE_XLEF to original intact project and BIOSLIDE_BF_JAR, run pytest -v -s tests/test_vendor_samples.py -k BIOSLIDE_XLEF. Need full sample, including linked directories, and select meaningful series. Current all-series smoke can fail on unsupported packed/indexed layouts; record rather than hide failures.

OpenSlide backend returns decoded RGBA8, not native fluorescence intensity. Alpha
and ICC retained (ICC as reader property); use Bio-Formats for native multichannel
intensity. Fractional downsample coordinates use rounded level-zero origins.
Only level-zero actual-file verification currently planned. Source files downloaded
only into CI workspace; no public specimen uploads. External network can fail.
Do not infer quantitative accuracy from consistency against the same backend.
