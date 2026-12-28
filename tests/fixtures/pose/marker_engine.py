"""Test-only marker reader for the generated red rectangle MP4."""
import numpy as np


def create():
    def infer(rgb):
        ys, xs = np.where((rgb[:, :, 0] > 150) & (rgb[:, :, 1] < 75) & (rgb[:, :, 2] < 75))
        if not len(xs):
            return [], []
        height, width = rgb.shape[:2]
        left, right = int(xs.min()) / width, (int(xs.max()) + 1) / width
        top, bottom = int(ys.min()) / height, (int(ys.max()) + 1) / height
        box = [left, top, right, bottom]
        points = [[left + (i % 4 + 1) * (right - left) / 5, top + (i // 4 + 1) * (bottom - top) / 6, 0.9]
                  for i in range(17)]
        return [box], [{"box": box, "points": points, "score": 0.9}]
    return infer
