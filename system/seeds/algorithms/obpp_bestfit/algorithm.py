import numpy as np


class Packer:
    """Best fit: put the item in the fullest bin that still has room."""

    def __init__(self, capacity, seed):
        self.capacity = capacity

    def place(self, item, residuals):
        ok = residuals >= item
        if not ok.any():
            return -1
        return int(np.where(ok, residuals, np.inf).argmin())
