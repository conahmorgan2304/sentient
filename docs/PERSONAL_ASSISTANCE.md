# Personal assistance

Sentient's personal features are off by default. Open **Settings → Speaking → Personal assistance** on the Sentient sidebar. You can turn each feature on separately.

For messages, voice notes and selected notifications, see the [Telegram setup](TELEGRAM.md).

## Find and ring your phone

Install the Home Assistant Companion app on the phone and sign in with your own Home Assistant account. Under **Companion phones**, select its Mobile App notify entity and turn on **Find and ring a phone**. From Assist while signed in, ask “Which room is my phone in?” or “Ring my phone.” If your account has several selected phones, say the phone's name.

For room lookup, turn on **Room tracking** and choose a room sensor that tracks that phone. Sentient matches sensors on the same device automatically. If your Bluetooth integration registers a separate device, add a link under **Phone and room sensor links**, such as `notify.my_phone=sensor.my_phone_area`. The ring works without room tracking. On iOS allow critical notifications in the Companion app and phone settings. On Android use the alarm notification channel. Assist reports that it sent the request, since the app cannot verify that you heard the sound. [Companion notification settings](https://companion.home-assistant.io/docs/notifications/critical-notifications/)

If the Android notification arrives silently, select that phone under **Android phones using the clock timer**. Enable Companion notification commands and grant **Display over other apps** when prompted. The test ring uses your clock app's one-second timer. Check its behaviour with your phone's silent and Do Not Disturb settings. To raise the alarm volume temporarily, set **Temporary Android alarm volume** and enable the **Volume level alarm** sensor in Companion. Sentient uses the sensor's reported volume to restore it after sending the timer request. The phone must receive both volume commands for the restore to take effect. [Companion notification commands](https://companion.home-assistant.io/docs/notifications/commands/#activity)

## Location reminders

Assign the user account and Companion GPS tracker to a Home Assistant **Person**. Create a zone such as **Work**, select the user's Companion notify entity, and turn on **Location reminders**. Try “Remind me to submit my expenses when I arrive at work” or “Remind me to pick up milk when I leave work.” The reminder waits for the next detected entry or exit and has no expiry. Use “List my location reminders” and “Cancel my location reminder about expenses” to manage them.

For “Notify me when Sam leaves work,” add Sam's GPS-tracked Person under **People sharing location reminders** with their agreement. This allows signed-in users who can read that Person and zone to request one-off alerts. Sentient sends the alert privately to the requester’s configured Companion phone.

Turning the feature off pauses pending reminders. Home Assistant needs to observe the boundary crossing while the feature is running, with GPS data on both sides. Sentient records the reminder as consumed before dispatch so one request cannot send twice after a restart. Existing general watches retain their original trigger and expiry. Recreate those requests as location reminders to use the private delivery and persistent trigger.

## Departure reminders

Select a Person, calendar, exact calendar location and a travel-time sensor for the same route from home. The sensor value must be in minutes. Choose an arrival buffer and select the phone if the account has more than one enabled. Optionally select a weather entity for the current conditions and a routine switch or binary sensor, such as a workday sensor, to limit when reminders run.

The selected person gets one private notification per timed calendar event when they are home and the remaining time reaches the route time plus the buffer. This runs without an AI model. Calendar data is refreshed at most every ten minutes while the configured inputs are available. [Travel time integrations](https://www.home-assistant.io/integrations/waze_travel_time/)

## Use Ground Control Voice Match

Enable **Use Ground Control Voice Match** and select the ESPHome devices for the Kiosk Satellites using Voice Match. Map enrolled voices to Home Assistant People in Ground Control. Set the kiosks' Home Assistant Assist pipeline to use the Sentient **With backup** conversation agent, and select the Sentient tools on its downstream AI agent.

Sentient uses a recent confident speech match for the same kiosk's active voice interaction. For an unsupported or ambiguous turn, it skips the match. **Share the matched name with the conversation agent** allows personalised replies and first-person memory attribution. **Use speaker-aware memories with Ground Control** limits personal memories to the matched speaker. A voice match never authorises ringing phones, changing automations or accessing an account. [Kiosk Satellite events](https://kiosksatellite.com/docs/events/#speaker)

**Ground Control minimum match score** defaults to 0.70. Lower it if Ground Control regularly recognises the right person below that score. When asked “Who is speaking?”, Sentient can report a possible match for scores that meet the new minimum. Enable **Allow wake-word matches for speaker checks** to include matches based on who said the wake word. Wake-word matches are used for that answer only.

With **Use speaker-aware memories with Ground Control** on, **Ground Control personal memory minimum score** sets the score for a command-speech match independently of the speaker check. The recommended default is 0.70. If you already set a higher minimum, Sentient keeps that protection until you set the personal memory score. Lowering the score increases the chance of showing the wrong person's memories or saving a memory under their name. First-person attribution and name sharing with the agent also need **Share the matched name with the conversation agent** enabled.

## Connect external tools

Add Home Assistant's **Model Context Protocol Client** for an MCP server, then enable the named server beside Sentient in the AI agent's tool settings. For a REST API or n8n webhook, use a Home Assistant REST command behind a purpose-built script and expose the script to Assist. Keep the endpoint and credentials in the server-side configuration. Give the script inputs that describe your use case, such as a project name, and a description that tells Assist when to use it. A connected server or script is available to the agents you select. [MCP client](https://www.home-assistant.io/integrations/mcp/) · [REST commands](https://www.home-assistant.io/integrations/rest_command/) · [Scripts for Assist](https://www.home-assistant.io/voice_control/exposing_scripts_to_llms/)

For example, a Home Assistant configuration can wrap a read-only n8n project lookup. Configure the webhook to authenticate the request and return the lookup result.

```yaml
rest_command:
  project_lookup:
    url: !secret n8n_project_lookup_url
    method: POST
    headers:
      Authorization: !secret n8n_project_lookup_authorization
    content_type: application/json
    payload: "{{ {'project': project} | to_json }}"

script:
  sentient_project_lookup:
    alias: Project lookup
    description: Look up the status of a named project.
    fields:
      project:
        description: Project name to look up.
        required: true
        selector:
          text:
    sequence:
      - action: rest_command.project_lookup
        data:
          project: "{{ project }}"
        response_variable: result
      - stop: Return the project lookup result.
        response_variable: result
```

Expose **Project lookup** to Assist after adding the script. The same pattern works with a REST API.

## Review and edit automations

Turn on **Review and edit automations** in **Settings → Brain → Extra skills**. As a signed-in administrator, ask “Why didn't the Porch Light automation run?” Sentient can show the latest retained trace and which recorded conditions returned false. Open that trace in Home Assistant for raw values and error details. An edit previews the replacement fields before saving, and requires a separate clear yes. Edits cover eligible non-blueprint automations in Home Assistant's editor. Use the Home Assistant editor for templates and security-sensitive actions. [Home Assistant traces](https://www.home-assistant.io/docs/automation/testing/)

## Exchange personal memories with another app

Turn on **Personal memory API**. Connect to Home Assistant's authenticated WebSocket API at `/api/websocket` using an access token for the person whose memories the client manages. Use a trusted network or a TLS connection and keep the token in the client's secret storage. Account memories stay private to that account and can be retrieved from signed-in Assist by asking it to search imported personal memories. Use the sidebar's **Backup** page for the existing household memory and settings exports. [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/)

After authenticating, send commands of type `sentient/personal_memory` with an `id` and one of these actions.

| Action | Result |
| --- | --- |
| `export` | Export the current account's personal memories. |
| `search` | Find entries in the current account using the supplied `query`. |
| `import` | Import up to 100 entries per request. Each account holds up to 500 by default. Repeating an import with the same wording and category skips duplicates. |
| `delete` | Delete one entry in the current account by `memory_id`. |

An import command looks like this.

```json
{
  "id": 1,
  "type": "sentient/personal_memory",
  "action": "import",
  "version": 1,
  "memories": [
    {"text": "I prefer decaf tea in the evening.", "category": "preference"}
  ]
}
```

Exports include each entry's timestamp and ID. Import retains a provided timestamp and assigns its own ID. Turning the API off retains the notes and blocks both app and Assist access.

Set **Personal memories per account** to a value from 1 to 5,000 to change the import limit. Lowering it keeps existing notes available for search, export and deletion.

## Read shared memories from external apps

Turn on **Shared memory API**, authenticate to `/api/websocket` as a Home Assistant administrator, and send `export` or `search` with the type `sentient/shared_memory`. Search also takes `query`. The response has the same memory fields as the personal API. This command includes only shared household entries. It excludes account notes and entries attributed to individual voice profiles.

On Home Assistant versions where the **Model Context Protocol** server can expose an integration's AI tools, select **Sentient** as the tool set. The authenticated administrator can call `sentient_shared_memory` for shared search when **Shared memory API** is on, and `sentient_personal_memory` for their own imported notes when **Personal memory API** is on. Use the WebSocket commands for bulk export and personal imports. The MCP server's **Read-only** option limits the tools exposed through its main URL. [Home Assistant MCP server](https://www.home-assistant.io/integrations/mcp_server/)
