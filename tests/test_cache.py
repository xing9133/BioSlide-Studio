import numpy as np
import pytest
from bioslide.cache import TileCache


def test_lru_and_immutable_snapshot():
    cache = TileCache(max_bytes=8)
    a = np.arange(4, dtype=np.uint8)
    cache.put("a", a)
    a[:] = 0
    cache.put("b", a)
    np.testing.assert_array_equal(cache.get("a"), [0,1,2,3])
    cache.put("c", a)
    assert cache.get("b") is None
    assert cache.used_bytes == 8
    with pytest.raises(ValueError):
        cache.get("a").setflags(write=True)
    cache.clear()
    assert cache.used_bytes == 0


def test_replacement_oversize_and_item_count():
    cache = TileCache(max_bytes=8, max_items=1)
    cache.put("a", np.zeros(4, dtype=np.uint8))
    cache.put("a", np.zeros(10, dtype=np.uint8))
    assert cache.used_bytes == 0 and cache.get("a") is None
    cache.put("a", np.zeros(1, dtype=np.uint8))
    cache.put("b", np.zeros(1, dtype=np.uint8))
    assert cache.get("a") is None and cache.used_bytes == 1


def test_peek_does_not_reorder_lru():
    cache=TileCache(max_bytes=2,max_items=2)
    for k in ("a","b"):cache.put(k,np.zeros(1,dtype=np.uint8))
    assert cache.peek("a") is not None
    cache.put("c",np.zeros(1,dtype=np.uint8))
    assert cache.peek("a") is None and cache.peek("b") is not None
