"""Verify candidate JAR classes, not actual vendor pixels."""
import os
import jpype
from bioslide.bioformats_reader import _open_java
from bioslide.vendor_bundle import require_version
reader,meta,unit,version=_open_java(os.environ["BIOSLIDE_BF_JAR"],512)
try:
    require_version("candidate.aqproj",version)
    assert version.startswith("8.5.")
    cls=jpype.JClass("loci.formats.in.TissueFAXSReader")
    obj=cls()
    try:
        suffixes={str(s).lower() for s in obj.getSuffixes()}
        assert {"aqproj","tfcyto"}<=suffixes,suffixes
        print("Candidate reader class and suffixes confirmed:",version,sorted(suffixes))
    finally:obj.close()
finally:reader.close()
