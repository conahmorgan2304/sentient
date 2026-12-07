# Verify driveway evidence, speaker delivery and Frigate labels

Use non-sensitive test inputs. Verify the current Sentient and Home Assistant versions first. Do not change the camera outline, activate a security device, or enable guest-sensitive features just to complete a test. Tests that only simulate hardware do not replace the checks below.

## Driveway

1. Ask Sentient to check the saved driveway spot when it has a clear view. Confirm it names the spot and the existing Timeline shows a fresh cropped snapshot. Check that a vehicle outside the drawn outline is not counted.
2. Repeat the identical question when camera answer caching is enabled. If it reuses the result, the evidence should say it is cached and refer to the original look. “Check again now” should request a fresh snapshot, not update the age of old evidence.
3. Simulate a snapshot or crop failure on a test instance. The reply should say that it could not check, rather than report an empty drive or submit an unmasked frame.
4. Ask “How do you know?” in the same conversation. The answer should use the same evidence without making another camera or AI request. Try another conversation and guest mode: neither should recover that private reply.
5. Evidence entries should not contain an image, a media URL, an attachment name, or inferred identities. A service accepting a snapshot request alone does not establish that the AI got a usable image.

## Speaker delivery

Send one clearly labelled test message to one consenting test speaker. Compare the Timeline and the same conversation's follow-up with the delivery receipt. A successful Home Assistant service call means the service accepted the request; it is not evidence that anyone heard it. Separately note whether someone actually heard the message. On a test instance, simulate a device error, a timeout and a message held by quiet hours. None of those should appear as playback confirmed, and a test must not replay a message simply because verification was unavailable.

## Frigate labels

Use a test feed or the normal camera configuration, with the new option enabled only on a test installation. Confirm that Frigate itself has produced a confirmed label before comparing what Sentient reports.

- Put two separately tracked, labelled vehicles in view. End the first track; only the second should remain eligible for a live answer. Verify the same behaviour when the tracker reuses an ID on a different camera or broker prefix.
- Send unconfirmed recognition attempts, a duplicate update, a missed end event and a source disconnect. Those tests must not create confirmed labels or resurrect a track. If evidence expires, the system should say it cannot confirm a label.
- Verify guest mode and a user without access to the camera. No label should become visible there, and labels should not appear in the general Timeline, exports or backups.

## Hallway tablet follow-up (separate)

Keep the same Fully Kiosk tablet, dashboard resource, colours and animation, and leave camera preloading on. Record the app and Android WebView versions, the card resource/version, and whether the normal 30-minute refresh is enabled. For a controlled run only, arrange one observation interval that can last 65–75 minutes without the refresh masking the symptom, and restore the normal refresh afterward. Use Android WebView inspection if available. Compare animation frame intervals, long tasks and renderer memory before and after the slowdown, and compare camera page opening time and player/connection counts. Do not call a desktop simulation a successful tablet test. Keep camera contents out of the diagnostic capture.
