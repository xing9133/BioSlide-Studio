import pytest
from bioslide.magnification import optical_to_zoom,zoom_to_optical,objective_value
from bioslide.metadata import ome_objective

@pytest.mark.parametrize("n",[2.5,27.5,63,63.25,100,400])
def test_free_magnification(n):
    z=optical_to_zoom(n,40)
    assert zoom_to_optical(z,40)==pytest.approx(n)

@pytest.mark.parametrize("n",[0,-1,"nan","inf","invalid",None,9999999])
def test_invalid(n):
    with pytest.raises(ValueError):
        optical_to_zoom(n,40)

def test_no_guessed_objective():
    assert objective_value(None) is None
    assert zoom_to_optical(1,None) is None
    with pytest.raises(ValueError):
        optical_to_zoom(63,None)

def test_ome_objective_reference():
    xml='<OME><Instrument ID="I"><Objective ID="O1" NominalMagnification="20"/><Objective ID="O2" NominalMagnification="40"/></Instrument><Image><InstrumentRef ID="I"/><ObjectiveSettings ID="O2"/></Image></OME>'
    assert ome_objective(xml,0)==40
    assert ome_objective(xml.replace('ID="O2"/></Image>','ID="missing"/></Image>'),0) is None
