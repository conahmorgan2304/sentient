"""Optional local MediaPipe engine. Supply your own detector and pose model files."""
from __future__ import annotations

import os

COCO_FROM_MEDIAPIPE = (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
SIDE = 640
MAX_CROPS = 4
MAX_DETECTIONS = 12


def _window(box, width, height):
    left, top, right, bottom = box
    side = max(256, round(2 * max(right - left, bottom - top)))
    x = (left + right - side) // 2
    y = (top + bottom - side) // 2
    return max(x, 0), max(y, 0), min(x + side, width), min(y + side, height)


def create():
    import mediapipe as mp
    import numpy as np
    from PIL import Image

    tasks = mp.tasks.vision
    base = mp.tasks.BaseOptions
    detector = tasks.ObjectDetector.create_from_options(tasks.ObjectDetectorOptions(
        base_options=base(model_asset_path=os.environ["SENTIENT_PERSON_MODEL"], delegate=base.Delegate.CPU),
        category_allowlist=["person"], score_threshold=0.5, max_results=MAX_DETECTIONS,
    ))
    landmarker = tasks.PoseLandmarker.create_from_options(tasks.PoseLandmarkerOptions(
        base_options=base(model_asset_path=os.environ["SENTIENT_POSE_MODEL"], delegate=base.Delegate.CPU),
        running_mode=tasks.RunningMode.IMAGE, num_poses=MAX_CROPS,
        min_pose_detection_confidence=0.5, min_pose_presence_confidence=0.5,
    ))

    def image(data):
        return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(data))

    def resize(rgb, width, height):
        return np.asarray(Image.fromarray(rgb).resize((width, height), Image.Resampling.BILINEAR))

    def poses(rgb, crop):
        height, width = rgb.shape[:2]
        left, top, right, bottom = crop
        w, h = right - left, bottom - top
        scale = SIDE / max(w, h)
        scaled_w, scaled_h = max(1, round(w * scale)), max(1, round(h * scale))
        pad_x, pad_y = (SIDE - scaled_w) // 2, (SIDE - scaled_h) // 2
        padded = np.full((SIDE, SIDE, 3), 114, dtype=np.uint8)
        padded[pad_y:pad_y + scaled_h, pad_x:pad_x + scaled_w] = resize(rgb[top:bottom, left:right], scaled_w, scaled_h)
        candidates = []
        for landmarks in landmarker.detect(image(padded)).pose_landmarks:
            points = []
            for index in COCO_FROM_MEDIAPIPE:
                point = landmarks[index]
                x = (point.x * SIDE - pad_x) * w / scaled_w
                y = (point.y * SIDE - pad_y) * h / scaled_h
                score = min(point.visibility or 0, point.presence or 0)
                points.append([(left + x) / width, (top + y) / height, score]
                              if 0 <= x < w and 0 <= y < h and 0.5 <= score <= 1 else None)
            visible = [point for point in points if point is not None]
            if len(visible) < 8:
                continue
            x0, x1 = min(p[0] for p in visible), max(p[0] for p in visible)
            y0, y1 = min(p[1] for p in visible), max(p[1] for p in visible)
            if x1 <= x0 or y1 <= y0:
                continue
            dx, dy = 0.1 * (x1 - x0), 0.1 * (y1 - y0)
            candidates.append({"box": [max(x0 - dx, 0), max(y0 - dy, 0), min(x1 + dx, 1), min(y1 + dy, 1)],
                               "score": sum(p[2] for p in visible) / len(visible), "points": points})
        return candidates

    def infer(rgb):
        height, width = rgb.shape[:2]
        scale = min(1, SIDE / max(width, height))
        scan_w, scan_h = max(1, round(width * scale)), max(1, round(height * scale))
        detections = []
        for result in detector.detect(image(resize(rgb, scan_w, scan_h))).detections:
            b = result.bounding_box
            left = max(0, round(b.origin_x * width / scan_w))
            top = max(0, round(b.origin_y * height / scan_h))
            right = min(width, round((b.origin_x + b.width) * width / scan_w))
            bottom = min(height, round((b.origin_y + b.height) * height / scan_h))
            if right > left and bottom > top:
                detections.append((left, top, right, bottom))
        if not detections:
            return [], []
        candidates = poses(rgb, (0, 0, width, height))
        for box in detections[:MAX_CROPS]:
            candidates.extend(poses(rgb, _window(box, width, height)))
        boxes = [[left / width, top / height, right / width, bottom / height]
                 for left, top, right, bottom in detections]
        return boxes, candidates

    return infer
