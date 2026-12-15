import numpy as np
import pytest
from bioslide.reader import SyntheticReader, Region, RegionTooLarge, ReaderError


def test_native_region_and_channel_order():
    with SyntheticReader() as reader:
        result = reader.read_region(Region(0, 13, 17, 4, 3), [1, 0])
        assert result.shape == (2, 3, 4)
        assert result.dtype == np.uint16
        assert result[0, 0, 0] == 1073
        np.testing.assert_array_equal(result[0] - result[1], 1009)


def test_level_coordinates():
    with SyntheticReader() as reader:
        lower = reader.read_region(Region(1, 3, 5, 4, 3), [0])
        native = reader.read_region(Region(0, 12, 20, 16, 12), [0])
        np.testing.assert_array_equal(lower, native[:, ::4, ::4])


@pytest.mark.parametrize("region", [Region(0,-1,0,2,2), Region(0,99999,0,2,2),
                                    Region(2,0,0,1,1), Region(0,0,0,0,1)])
def test_invalid_regions(region):
    with SyntheticReader() as reader, pytest.raises(ValueError):
        reader.read_region(region)


def test_budget_before_backend(monkeypatch):
    with SyntheticReader(max_region_bytes=8) as reader:
        monkeypatch.setattr(reader, "_read_region", lambda *a: pytest.fail("backend called"))
        with pytest.raises(RegionTooLarge):
            reader.read_region(Region(0,0,0,3,3))


def test_closed_and_invalid_channels():
    with SyntheticReader() as reader:
        for channels in ([], [0,0], [2], [-1]):
            with pytest.raises(ValueError):
                reader.read_region(Region(0,0,0,1,1), channels)
        with pytest.raises(TypeError):
            reader.read_region(Region(0,0.5,0,1,1))
    with pytest.raises(ReaderError):
        reader.read_region(Region(0,0,0,1,1))
