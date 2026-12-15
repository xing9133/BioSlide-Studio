import pytest
from bioslide.analysis_launch import launch_spec

def test_explicit_launch_paths(tmp_path):
    python=tmp_path/"python.exe";python.write_bytes(b"test")
    folder=tmp_path/"folder with spaces";folder.mkdir()
    (folder/"handoff.json").write_text("{}")
    argv,cwd=launch_spec("quant-pro",python,folder)
    assert argv==[str(python),"-I","-m","bioimage_quant.modern_ui","--bioslide-handoff",str(folder/"handoff.json")]
    app=tmp_path/"adaptive";app.mkdir()
    for name in ("app.py","native_dialog.py","bioslide_receive.py"):(app/name).write_text("")
    argv,cwd=launch_spec("adaptive-lab",python,folder,app/"app.py")
    assert argv[1]==str(app/"app.py") and cwd==str(app)
    with pytest.raises(ValueError):launch_spec("auto",python,folder)
    with pytest.raises(ValueError):launch_spec("adaptive-lab",python,folder,None)
