from pathlib import Path
from bioslide import bioformats_reader as bf


def test_frozen_jar_is_located_without_dialog(tmp_path,monkeypatch):
    vendor=tmp_path/'vendor';vendor.mkdir()
    jar=vendor/'bioformats_package-8.5.0.jar';jar.write_bytes(b'test jar')
    monkeypatch.delenv('BIOSLIDE_BF_JAR',raising=False)
    monkeypatch.setattr(bf.sys,'_MEIPASS',str(tmp_path),raising=False)
    assert bf.default_jar()==str(jar)


def test_explicit_jar_override_precedes_bundle(tmp_path,monkeypatch):
    jar=tmp_path/'alternate.jar';jar.write_bytes(b'test jar')
    monkeypatch.setenv('BIOSLIDE_BF_JAR',str(jar))
    assert bf.default_jar()==str(jar.resolve())
