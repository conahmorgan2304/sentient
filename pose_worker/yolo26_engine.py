"""Optional YOLO26 pose engine for a model file you supply. Runs on ONNX Runtime's CPU provider.

This adapter is Sentient's own MIT code and reads a plain ONNX file. It contains no Ultralytics code, weights or
downloader. The model file keeps its own licence (AGPL-3.0 or Ultralytics Enterprise).
"""
from __future__ import annotations

import os

if __package__:
    from .crops import MAX_CROPS, MAX_DETECTIONS, SIDE, add_new, letterbox, missed, search_area, window
else:
    from crops import MAX_CROPS, MAX_DETECTIONS, SIDE, add_new, letterbox, missed, search_area, window

POINTS = 17
ROW = 6 + POINTS * 3  # box corners, score, class, then x, y and confidence for each COCO landmark
CONFIDENCE = 0.5
CROP_POSES = 3
CLOSE_ENOUGH = SIDE * 0.4  # a person this long in the full-frame pass gains nothing from a closer look


def create():
    import numpy as np
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = onnxruntime.InferenceSession(os.environ["SENTIENT_YOLO26_MODEL"], options,
                                           providers=["CPUExecutionProvider"])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    # Only the end-to-end pose export. Other exports use another layout or scale and would draw nonsense.
    if (len(inputs) != 1 or inputs[0].shape != [1, 3, SIDE, SIDE] or inputs[0].type != "tensor(float)"
            or len(outputs) != 1 or len(outputs[0].shape) != 3 or outputs[0].shape[-1] != ROW):
        raise ValueError("Expected an end-to-end YOLO26 pose export at 640 pixels")
    name = inputs[0].name

    def people(rgb, crop, limit):
        height, width = rgb.shape[:2]
        padded, back = letterbox(rgb, crop)
        tensor = padded.transpose(2, 0, 1)[None].astype(np.float32) / 255
        rows = session.run(None, {name: tensor})[0][0]
        rows = rows[(rows[:, 4] >= CONFIDENCE) & (rows[:, 5] == 0)]
        found = []
        for row in rows[np.argsort(-rows[:, 4])][:limit].tolist():
            (left, top), (right, bottom) = back(*row[:2], clamp=True), back(*row[2:4], clamp=True)
            if right <= left or bottom <= top:
                continue
            points = []
            for x, y, score in zip(*[iter(row[6:])] * 3):
                spot = back(x, y)
                points.append([spot[0] / width, spot[1] / height, min(score, 1.0)]
                              if spot and score >= CONFIDENCE else None)
            box = [left / width, top / height, right / width, bottom / height]
            found.append(({"box": box, "score": min(row[4], 1.0), "points": points},
                          max(row[2] - row[0], row[3] - row[1])))
        return found

    def infer(rgb, near=None):
        height, width = rgb.shape[:2]
        full = people(rgb, (0, 0, width, height), MAX_DETECTIONS)
        detections = [person["box"] for person, _ in full]
        candidates = [person for person, _ in full]
        closer_looks = MAX_CROPS
        if missed(near, detections):
            closer_looks -= 1  # this one takes a turn, so the total stays within the result limits
            closer = people(rgb, search_area(near, width, height), CROP_POSES)
            add_new(detections, [person["box"] for person, _ in closer])
            candidates.extend(person for person, _ in closer)
        distant = [person["box"] for person, length in full if length < CLOSE_ENOUGH]
        for left, top, right, bottom in distant[:closer_looks]:
            box = round(left * width), round(top * height), round(right * width), round(bottom * height)
            candidates.extend(person for person, _ in people(rgb, window(box, width, height), CROP_POSES))
        return detections, candidates

    infer.uses_near = True
    return infer
