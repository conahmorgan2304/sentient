# Frigate pipeline health

Enable **Show Frigate pipeline health** in the Camera security settings. The Security page shows broker-reported Frigate availability, per-camera processing rates, the latest event receipt in this Sentient session, and the Home Assistant camera report. If live stats stop arriving for three minutes, the view shows missing fresh stats and treats an earlier online report as unconfirmed. A quiet camera can have zero detections and remain healthy. The rates and receipts cannot verify recording. Telemetry lives in memory and is cleared when the feature is switched off or Sentient is restarted.

To test a live installation, make an ordinary visit through the gate and past the shed, then repeat through the garden. Repeat after dark and compare the contact time, Frigate event time, first Sentient alert, and selected clip. Record observations and missed detections against the current FPS before tuning it. If AI description is enabled, it arrives on the incident timeline after the first alert. It does not create a second initial alert.

## Current Frigate labels

Optional, off by default. Turn on **Keep current Frigate labels** under
**Settings → Camera security**. In the existing Security view, an administrator
can select **Show current Frigate labels**. This reads only active labels from
available Frigate camera entities the admin can read and which are exposed to
Assist. The entries aren't sent to the AI or added to the Timeline.

The Frigate Home Assistant integration and Home Assistant MQTT must receive
the same Frigate topics. Sentient uses the topic prefix reported by each loaded
Frigate integration; if two sources share a prefix it does not guess which
camera sent the event. Face, classification and known vehicle names are shown
as Frigate's published label, not as independent identity proof. Frigate's own
reported plate text is shown separately when present on a vehicle track. Sentient
does not read raw recognition attempts, take camera images, enable recognition
or start a new model.

A label belongs to one Frigate source, camera and object ID. It survives
ordinary updates for that same object with no new label. An end event clears
that object only. Disconnects clear affected tracks; with no fresh updates a
track expires after three minutes. A parked car may still be there after that:
no fresh label does not mean an empty drive. No pictures or label history are
saved. Turning the setting off, entering guest mode, forgetting recent data
or restarting clears the temporary records. The on-demand panel result also
clears after 15 seconds.
