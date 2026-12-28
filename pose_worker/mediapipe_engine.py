"""Optional local MediaPipe engine. Supply your own detector and pose model files."""
from __future__ import annotations

import os

if __package__:
    from .crops import MAX_CROPS, MAX_DETECTIONS, SIDE, add_new, letterbox, missed, resize, search_area, window
else:
    from crops import MAX_CROPS, MAX_DETECTIONS, SIDE, add_new, letterbox, missed, resize, search_area, window

COCO_FROM_MEDIAPIPE = (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)


def create():
    import mediapipe as mp
    import numpy as np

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

    def poses(rgb, crop):
        height, width = rgb.shape[:2]
        padded, back = letterbox(rgb, crop)
        candidates = []
        for landmarks in landmarker.detect(image(padded)).pose_landmarks:
            points = []
            for index in COCO_FROM_MEDIAPIPE:
                point = landmarks[index]
                spot = back(point.x * SIDE, point.y * SIDE)
                score = min(point.visibility or 0, point.presence or 0)
                points.append([spot[0] / width, spot[1] / height, score] if spot and 0.5 <= score <= 1 else None)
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

    def people(rgb, crop):
        """Person boxes in one part of the frame, in whole frame pixels."""
        x, y, x1, y1 = crop
        width, height = x1 - x, y1 - y
        scale = SIDE / max(width, height)
        if crop == (0, 0, rgb.shape[1], rgb.shape[0]):
            scale = min(1, scale)
        scan_w, scan_h = max(1, round(width * scale)), max(1, round(height * scale))
        found = []
        for result in detector.detect(image(resize(rgb[y:y1, x:x1], scan_w, scan_h))).detections:
            b = result.bounding_box
            left = max(0, round(b.origin_x * width / scan_w))
            top = max(0, round(b.origin_y * height / scan_h))
            right = min(width, round((b.origin_x + b.width) * width / scan_w))
            bottom = min(height, round((b.origin_y + b.height) * height / scan_h))
            if right > left and bottom > top:
                found.append((x + left, y + top, x + right, y + bottom))
        return found

    def infer(rgb, near=None):
        height, width = rgb.shape[:2]
        frame = 0, 0, width, height
        detections = people(rgb, frame)
        area = near and [near[0] * width, near[1] * height, near[2] * width, near[3] * height]
        whole = bool(detections)
        if missed(area, detections):
            add_new(detections, people(rgb, search_area(near, width, height)))
        if not detections:
            return [], []
        candidates = poses(rgb, frame) if whole else []
        for box in detections[:MAX_CROPS]:
            candidates.extend(poses(rgb, window(box, width, height)))
        boxes = [[left / width, top / height, right / width, bottom / height]
                 for left, top, right, bottom in detections]
        return boxes, candidates

    infer.uses_near = True
    return infer
