# Sentient Pose Worker

The app runs the optional CPU pose provider on the same Home Assistant OS machine as the Frigate app. It needs no host port, GPU, or Home Assistant API access.

1. Set **Frigate app hostname** to the existing Frigate app's internal hostname. The official Frigate app normally uses `ccab4aaf-frigate`.
2. Add approved Frigate camera names and set a new random **Provider access token** with at least 32 letters, digits, hyphens or underscores.
3. Choose the **Pose engine**.
   - `mediapipe` is the easy one. Turn on **Download MediaPipe's model files** and the app fetches them from Google when it starts, about 10 MB. To stay offline, put `efficientdet_lite0.tflite` and `pose_landmarker_lite.task` in the app's configuration folder yourself.
   - `yolo26` needs `yolo26n-pose.onnx` in the app's configuration folder. You make that file on your own computer, as shown below.
4. Start the app and use `http://APP_HOSTNAME:8765` with the same token in Sentient's **Camera security** settings. `APP_HOSTNAME` is the app ID with underscores replaced by hyphens.
5. Leave sampling at 1 FPS and open a short retained Frigate person recording from the existing Security search. The overlay is off until chosen for that recording.

If a check doesn't run, the **Log** tab gives the reason.

## Make the YOLO26 file on Windows

The YOLO26 model is licensed by Ultralytics under AGPL-3.0 or a paid Enterprise licence, so Sentient doesn't include or download it. Following that licence is up to you. The tools below include PyTorch, so they're a large download for your PC. Nothing extra is installed on Home Assistant.

1. Open **PowerShell** from the Start menu and install Python:

   ```powershell
   winget install Python.Python.3.12
   ```

   Close PowerShell and open it again. The `py` command doesn't work until you do.

2. Install the export tools. This can take several minutes:

   ```powershell
   py -3.12 -m pip install ultralytics onnx
   ```

3. Make the file in a new folder:

   ```powershell
   mkdir $HOME\pose
   cd $HOME\pose
   py -3.12 -c "from ultralytics import YOLO; YOLO('yolo26n-pose.pt').export(format='onnx', imgsz=640, nms=False)"
   ```

   Keep `nms=False`. Without it the app refuses the file. The output should mention the shape `(1, 1000, 57)`.

4. Copy it to Home Assistant. This uses the **Samba share** app, with its `app_configs` share turned on. Replace `HA_ADDRESS` with Home Assistant's IP address, `SAMBA_USER` with the username from the Samba share app's Configuration tab, and `APP_ID` with this app's ID, which is at the end of its page address.

   ```powershell
   net use \\HA_ADDRESS\app_configs /user:SAMBA_USER
   copy yolo26n-pose.onnx \\HA_ADDRESS\app_configs\APP_ID\
   ```

   `net use` asks for the Samba share app's password, which may differ from your Home Assistant one. "The user name or password is incorrect" from `copy` means this sign-in is missing. If the folder doesn't exist, start this app once and try again.

5. Restart this app. The **Log** tab should say it's listening with the yolo26 engine.

See [Sentient Vision](https://github.com/conahmorgan2304/sentient/blob/main/docs/SENTIENT_VISION.md) for setup, model terms and verification steps.
