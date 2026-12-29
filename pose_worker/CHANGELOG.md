# Changelog

## 0.4.1

- Sends one small picture of the clearest frame with a check when Sentient asks for it, so Sentient 2.12.0 can show the skeleton on it. Nothing is kept in the app.
- Says when it only stopped because Frigate has to catch up, so Sentient waits and tries again instead of giving up.
- A camera that keeps losing its connection no longer holds up checks on the others. The processor and graphics limits still apply.

## 0.4.0

- Finds people who are further away. When the look at the whole picture finds nobody where Frigate tracked the person, the app now searches that part of the picture at full detail. It uses the path Frigate already saved with the event, for both engines. No new settings.
- This helps at night too, wherever the person can still be made out. A very grainy or black picture still gives no skeleton, and the app doesn't guess one.
- A frame that needs the extra search takes longer to check.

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
