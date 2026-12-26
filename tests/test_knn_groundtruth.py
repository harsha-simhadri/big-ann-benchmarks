import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from dataset_preparation.validate_knn_groundtruth import validate_groundtruth


class TestGroundTruth(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "gt.bin"

    def write_gt(self, ids):
        with self.path.open("wb") as f:
            np.asarray(ids.shape, dtype="<u4").tofile(f)
            ids.astype("<i4").tofile(f)
            np.ones(ids.shape, dtype="<f4").tofile(f)

    def test_subset_bounds(self):
        self.write_gt(np.array([[0, 1], [2, 3]]))
        validate_groundtruth(self.path, 4)
        with self.assertRaisesRegex(ValueError, "2 of 4"):
            validate_groundtruth(self.path, 2)
        with self.assertRaisesRegex(ValueError, "positive"):
            validate_groundtruth(self.path, 0)

    def test_negative_and_late_ids(self):
        ids = np.zeros((10001, 100), dtype=np.int32)
        ids[0, 0] = -1
        ids[-1, -1] = 10
        self.write_gt(ids)
        with self.assertRaisesRegex(ValueError, "2 of 1000100"):
            validate_groundtruth(self.path, 10)

    def test_bad_layout(self):
        self.write_gt(np.array([[0]]))
        data = self.path.read_bytes()
        for bad in (data[:4], data[:-1], data + b"x", bytes(8)):
            with self.subTest(length=len(bad)):
                self.path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    validate_groundtruth(self.path, 1)
