"""Byte-limited LRU for native tiles, scoped to one reader/session."""
from collections import OrderedDict
from operator import index
import numpy as np


class TileCache:
    def __init__(self, max_bytes=128 * 1024**2, max_items=512):
        self.max_bytes = index(max_bytes)
        self.max_items = index(max_items)
        if self.max_bytes < 0 or self.max_items < 0:
            raise ValueError("negative cache limit")
        self._items = OrderedDict()
        self.used_bytes = 0

    def get(self, key):
        value = self._items.get(key)
        if value is not None:
            self._items.move_to_end(key)
        return value

    def peek(self,key):
        """Paint without reordering LRU; viewport refresh records actual use."""
        return self._items.get(key)

    def put(self, key, array):
        if not isinstance(array, np.ndarray) or array.dtype.hasobject:
            raise TypeError("numeric ndarray required")
        old = self._items.pop(key, None)
        if old is not None:
            self.used_bytes -= old.nbytes
        if array.nbytes > self.max_bytes or not self.max_items or not array.nbytes:
            return
        while self._items and (self.used_bytes + array.nbytes > self.max_bytes
                               or len(self._items) >= self.max_items):
            _, evicted = self._items.popitem(last=False)
            self.used_bytes -= evicted.nbytes
        # Copy to an immutable bytes buffer; callers cannot modify cache pixels.
        frozen = np.frombuffer(array.tobytes(order="C"), dtype=array.dtype).reshape(array.shape)
        self._items[key] = frozen
        self.used_bytes += frozen.nbytes

    def clear(self):
        self._items.clear()
        self.used_bytes = 0
