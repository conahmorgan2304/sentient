# Changelog

## 0.3.0

- Can check one part of a longer visit, by asking Frigate for just those seconds. Sentient 2.11.0's automatic body checks use this for visits over 16 seconds. No new settings.
- Accepts up to 10 samples a second, with longer to finish at higher rates. 2 a second now needs 4.5 processed FPS on every camera instead of 5. Needs Sentient 2.11.0 for anything above 1.
- The log shows how many frames each check looked at and how long it took.

## 0.2.0

- **Download MediaPipe's model files** on the Configuration tab fetches both files from Google when the app starts. Off by default. A file is kept only if it matches the expected SHA-256.
- The Documentation tab has a full Windows guide for making the YOLO26 file.

## 0.1.1

- Recordings from cameras that don't state a pixel shape are checked. They were refused with "The recording's format or timing isn't supported", which ruled out many ordinary cameras.

## 0.1.0

- First release.
