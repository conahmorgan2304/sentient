# Dashboard tablet capture

Use a dedicated Home Assistant test instance on the tablet running Fully Kiosk. For a comparison, use the same tablet, orientation, viewport, WebView version and number and type of permitted test feeds on both builds. Use the **Sentient Dashboard** sidebar entry (`/sentient-dashboard`) and leave it on Core. Disable the 30-minute refresh only for the test instance. Keep production settings and feeds outside the test.

1. In the test kiosk, enable **Webview Contents Debugging** under **Advanced Web Settings**. Connect the tablet to your computer using USB debugging and inspect the test WebView in Chrome at `chrome://inspect/#devices`. Close the DevTools screencast if it is showing. [Fully Kiosk WebView settings](https://www.fully-kiosk.com/docs/en/configuration/advanced-web)
2. Run [the probe](../scripts/dashboard-soak.js) as a DevTools snippet. Select the `<sentient-dashboard-card>` element in Elements, then run the following in the Console once the orb and test feeds have warmed up. Turn on **Preserve log** so the completed numbers survive an unexpected page reload.

   ```js
   var testDashboard = $0;
   var stopCapture = new AbortController();
   sentientDashboardSoak.run(testDashboard, {
     signal: stopCapture.signal,
     onCheckpoint: (entry) => console.log(JSON.stringify(entry)),
   });
   ```

3. For the shortest useful native capture, keep the first three checkpoints at 0, 30 and 60 minutes. If lag starts between them, run `await sentientDashboardSoak.sample(testDashboard)` once while it is happening. The full run also captures 120, 240 and 480 minutes. Return to Core before each checkpoint. Between checkpoints, background Fully briefly and return to it. The following checkpoint records visibility events and pending animation frames. If the test WebView reloads, keep the existing checkpoint lines and record the elapsed time of the reload.
4. After the final checkpoint, run `await sentientDashboardSoak.contextRecovery(testDashboard)` on Core to force one test-only loss of the orb's WebGL context. If authorised to simulate repeated loss on this test instance, repeat it after the recovered orb renders. Compare the camera identities before and after. Run `stopCapture.abort()` to stop a scheduled run early.

Each checkpoint takes an eight-second sample on Core, then opens Vision and the camera drawer using the usual buttons and returns to Core. It records WebGL submission intervals and CPU submission time, Three.js geometries, textures, materials, programs and target dimensions, canvas resize and gradient counts, visible timer and pulse counts, and JavaScript heap where exposed. Three.js counters describe tracked objects, and submission time measures JavaScript work. Android GPU memory and driver timing need a device trace.

Camera cards, players and sources are assigned session-local numbers. A change in identity is visible without revealing camera names, URLs or media. The probe records whether HTML video already had a decoded frame and the elapsed time from the tap to the next video-frame callback. The latter includes the natural frame cadence and compositor scheduling. A missing callback, or an MJPEG or inaccessible player, gives null timing. Check screen responsiveness separately during those cases. The return value contains at most six checkpoint records. Take only the numeric probe results and device, WebView and HA versions back to the issue or PR.

A rising DOM count under the same workload can warrant a separate short detached-element capture in DevTools. Use the test instance only. Take such captures outside the frame samples, because heap snapshots, forced collection and screencasts can change the timings.

## Local smoke check

```sh
node --test --test-name-pattern='soak probe' tests/frontend_dashboard.test.cjs
```

The smoke check drives the shipped custom element with a mock HA connection and two locally generated video streams in Chromium. To save an eight-second sample and screenshots, set `SENTIENT_DASHBOARD_SAMPLE_MS=8000` and set `SENTIENT_DASHBOARD_SAMPLE_OUTPUT` to an output path prefix. Use `SENTIENT_DASHBOARD_BASELINE` to serve the frontend directory from a baseline checkout and `SENTIENT_DASHBOARD_CHROMIUM` to choose the browser executable. Compare matching runs. The smoke check takes seconds and uses synthetic inputs.
