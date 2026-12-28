# Sentient Pose Worker

The app runs the optional CPU pose provider on the same Home Assistant OS machine as the Frigate app. It needs no host port, GPU, or Home Assistant API access.

1. Set **Frigate app hostname** to the existing Frigate app's internal hostname. The official Frigate app normally uses `ccab4aaf-frigate`.
2. Add approved Frigate camera names and set a new random **Provider access token** with at least 32 letters, digits, hyphens or underscores.
3. Choose the **Pose engine** and put its model files in the app's own public configuration folder. `mediapipe` needs `efficientdet_lite0.tflite` and `pose_landmarker_lite.task`. `yolo26` needs `yolo26n-pose.onnx`, exported with `nms=False`. The worker opens these files read-only and performs no model downloads.
4. Start the app and use `http://APP_HOSTNAME:8765` with the same token in Sentient's **Camera security** settings. `APP_HOSTNAME` is the app ID with underscores replaced by hyphens.
5. Leave sampling at 1 FPS and open a short retained Frigate person recording from the existing Security search. The overlay is off until chosen for that recording.

If a check doesn't run, the **Log** tab gives the reason.

See [Sentient Vision](https://github.com/conahmorgan2304/sentient/blob/main/docs/SENTIENT_VISION.md) for setup, model terms and verification steps.
