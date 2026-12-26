"""Check dense k-NN ground truth with zero-based, contiguous database IDs.

Example: python dataset_preparation/validate_knn_groundtruth.py gt.bin 1000000
Do not use for filtered results with padding or streaming IDs.
"""

import argparse
import os

import numpy as np


def validate_groundtruth(path, nb):
    """Check file layout and ID bounds without loading the distance matrix."""
    if nb <= 0:
        raise ValueError("Database size must be positive")
    with open(path, "rb") as f:
        header = np.fromfile(f, dtype="<u4", count=2)
        if header.size != 2:
            raise ValueError("Incomplete ground-truth header")
        nq, k = map(int, header)
        count = nq * k
        # Each neighbor has an int32 ID and a float32 distance.
        if not count or os.fstat(f.fileno()).st_size != 8 + 8 * count:
            raise ValueError(f"Invalid ground-truth size for {nq} queries and k={k}")

        invalid = 0
        for start in range(0, count, 1_000_000):
            size = min(count - start, 1_000_000)
            ids = np.fromfile(f, dtype="<i4", count=size)
            if ids.size != size:
                raise ValueError("Incomplete neighbor IDs")
            invalid += np.count_nonzero((ids < 0) | (ids >= nb))
        if invalid:
            raise ValueError(f"{invalid} of {count} neighbor IDs outside [0, {nb})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Binary dense k-NN ground-truth file")
    parser.add_argument("nb", type=int, help="Number of database vectors")
    args = parser.parse_args()
    try:
        validate_groundtruth(args.path, args.nb)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
