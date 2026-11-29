# Telegram messages and voice notes

Sentient uses Home Assistant's Telegram bot integration. For a sending-only setup, choose **Broadcast** so Home Assistant can send messages without receiving commands from Telegram.

1. Open [@BotFather](https://t.me/BotFather) in Telegram and send `/newbot`. Keep the token it gives you. Each recipient needs to open your bot's chat and tap **Start** once. For a group chat, add the bot to the group.
2. In Home Assistant, add **Telegram bot → Broadcast** and enter the token directly in the integration form. Add an allowed chat for each intended recipient. Each allowed chat gets a `notify` entity. [Telegram bot setup](https://www.home-assistant.io/integrations/telegram_bot/)
3. In **Sentient → Settings → Speaking → Personal assistance**, enable **Telegram messages and voice notes** and select those entities under **Telegram contacts**. Use distinct chat names. You can rename a notify entity in Home Assistant to give it a name that's easy to say.
4. In signed-in Assist, ask “Send Emma a Telegram message saying I'm on my way.” Sentient reads back the recipient and the message. Say “yes” in the same conversation to send it. Disabling Telegram in Sentient keeps the selected contacts.

For a voice note, use “Send Emma a Telegram voice note saying I'll be home at six.” Sentient uses its configured text-to-speech engine and Home Assistant's local media directory, then removes the temporary audio file after the send. The engine can be local. “Ring my phone” still uses the Companion app and the Android timer if configured.

To mirror watches, timed reminders or alerts to Telegram, select the Telegram chat's notify entity under Sentient's **Phone notifications** and choose the kinds you want to receive. Companion notifications can keep their interactive buttons while Telegram receives the text. Personal zone and departure reminders use the Companion phone selected for each account.
