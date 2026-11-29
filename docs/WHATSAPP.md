# WhatsApp messages and calls

Sentient can send WhatsApp messages and place WhatsApp calls through Home Assistant scripts. Both start with a read-back in signed-in Assist and require a clear yes in the same conversation. The provider sends from its configured WhatsApp Business number. Recipients use their regular WhatsApp app.

## Set up Sentient

1. Set up an official WhatsApp Business sender with a provider such as Twilio. Enable Business Calling for that sender if you want calls, and have the recipients grant calling permission. [Twilio WhatsApp setup](https://www.twilio.com/docs/whatsapp) · [Business Calling setup](https://www.twilio.com/docs/voice/whatsapp-business-calling)
2. Create a Home Assistant script for messages and, optionally, one for calls. The scripts can use a REST command, a provider integration or a webhook that you run. Keep these provider scripts out of Assist's exposed entities so the Sentient tool handles the read-back and confirmation.
3. In **Sentient → Settings → Speaking → Personal assistance**, enable **WhatsApp messages and calls**, select the scripts, and enter contacts one per line as `Name=+international_number`. Use a unique name for every contact.
4. In signed-in Assist with the Sentient tools enabled, try “Send Emma a WhatsApp message saying I'm on my way” or “Call Emma on WhatsApp”. Reply “yes” after Sentient reads back the action. It reports whether the provider accepted the request. “Ring my phone” uses the Companion app when it's configured.

The message script receives `recipient` (an international number including `+`) and `message`. The call script receives `recipient`. Each script returns a response mapping with the boolean `accepted`. Set it to `true` only when the provider has accepted the request. WhatsApp runs depend on the provider's messaging window, templates, country support and permissions. Your Home Assistant account needs permission to control the selected script. [WhatsApp messaging policy](https://business.whatsapp.com/policy) · [Meta Calling API](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/)

## Example with Twilio

For a message-only test, join the **Twilio Sandbox for WhatsApp** from your phone. Use `whatsapp:+14155238886` as the sender in the example below and your own number as the contact. Joining opens the 24-hour window for a test message. [Twilio Sandbox](https://www.twilio.com/docs/whatsapp/sandbox)

Use a Twilio API key SID and secret for HTTP basic authentication. Define these values in Home Assistant's `secrets.yaml`.

| Secret | Value |
| --- | --- |
| `sentient_twilio_key_sid` | Your Twilio API key SID |
| `sentient_twilio_key_secret` | Your Twilio API key secret |
| `sentient_twilio_whatsapp_from` | Your enabled WhatsApp sender, formatted as `whatsapp:+international_number` |
| `sentient_twilio_messages_url` | `https://api.twilio.com/2010-04-01/Accounts/AC…/Messages.json` using your account SID |
| `sentient_twilio_calls_url` | `https://api.twilio.com/2010-04-01/Accounts/AC…/Calls.json` using your account SID |

Add these entries under your existing `rest_command:` configuration. Add the call command only if the WhatsApp sender has calling enabled. The example call plays a short message when answered.

```yaml
rest_command:
  sentient_whatsapp_send:
    url: !secret sentient_twilio_messages_url
    method: POST
    username: !secret sentient_twilio_key_sid
    password: !secret sentient_twilio_key_secret
    content_type: application/x-www-form-urlencoded
    headers:
      Accept: application/json
    payload: >-
      {{ {'From': sender, 'To': 'whatsapp:' ~ recipient, 'Body': message} | urlencode }}

  sentient_whatsapp_call:
    url: !secret sentient_twilio_calls_url
    method: POST
    username: !secret sentient_twilio_key_sid
    password: !secret sentient_twilio_key_secret
    content_type: application/x-www-form-urlencoded
    headers:
      Accept: application/json
    payload: >-
      {{ {'From': sender, 'To': 'whatsapp:' ~ recipient,
          'Twiml': '<Response><Say>This is Sentient calling from Home Assistant.</Say></Response>'} | urlencode }}
```

Add these scripts under `script:` or in your included `scripts.yaml` file. Select **Sentient WhatsApp message** and **Sentient WhatsApp call** in Sentient's settings. [Home Assistant REST commands](https://www.home-assistant.io/integrations/rest_command/) · [Twilio Messages API](https://www.twilio.com/docs/messaging/api/message-resource) · [Twilio Calls API](https://www.twilio.com/docs/voice/api/call-resource)

```yaml
sentient_whatsapp_message:
  alias: Sentient WhatsApp message
  mode: queued
  variables:
    sender: !secret sentient_twilio_whatsapp_from
  sequence:
    - action: rest_command.sentient_whatsapp_send
      data: "{{ {'sender': sender, 'recipient': recipient, 'message': message} }}"
      response_variable: provider
    - variables:
        result:
          accepted: "{{ 200 <= provider.status < 300 }}"
    - stop: Return provider acceptance
      response_variable: result

sentient_whatsapp_call:
  alias: Sentient WhatsApp call
  mode: queued
  variables:
    sender: !secret sentient_twilio_whatsapp_from
  sequence:
    - action: rest_command.sentient_whatsapp_call
      data: "{{ {'sender': sender, 'recipient': recipient} }}"
      response_variable: provider
    - variables:
        result:
          accepted: "{{ 200 <= provider.status < 300 }}"
    - stop: Return provider acceptance
      response_variable: result
```

For a first text test, have the recipient message the sender so the 24-hour customer service window is open. For scheduled messages outside that window, use an approved WhatsApp template. In Twilio, configure the script to pass the template's `ContentSid` and its `ContentVariables` in place of `Body`. [Twilio messaging windows and templates](https://www.twilio.com/docs/whatsapp/key-concepts)
