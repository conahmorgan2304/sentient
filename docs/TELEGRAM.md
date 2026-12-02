# Telegram messages and voice notes

Sentient uses Home Assistant's Telegram bot integration. For a sending-only setup, choose **Broadcast** so Home Assistant can send messages without receiving commands from Telegram.

1. Open [@BotFather](https://t.me/BotFather) in Telegram and send `/newbot`. Keep the token it gives you. Each recipient needs to open your bot's chat and tap **Start** once. For a group chat, add the bot to the group.
2. In Home Assistant, add **Telegram bot → Broadcast** and enter the token directly in the integration form. Add an allowed chat for each intended recipient. Each allowed chat gets a `notify` entity. [Telegram bot setup](https://www.home-assistant.io/integrations/telegram_bot/)
3. In **Sentient → Settings → Speaking → Personal assistance**, enable **Telegram messages and voice notes** and select those entities under **Telegram contacts**. Use distinct chat names. You can rename a notify entity in Home Assistant to give it a name that's easy to say.
4. In signed-in Assist, ask “Send Emma a Telegram message saying I'm on my way.” Sentient reads back the recipient and the message. Say “yes” in the same conversation to send it. Disabling Telegram in Sentient keeps the selected contacts.

For a voice note, use “Send Emma a Telegram voice note saying I'll be home at six.” Sentient uses its configured text-to-speech engine and Home Assistant's local media directory, then removes the temporary audio file after the send. The engine can be local. “Ring my phone” still uses the Companion app and the Android timer if configured.

To mirror watches, timed reminders or alerts to Telegram, select the Telegram chat's notify entity under Sentient's **Phone notifications** and choose the kinds you want to receive. Companion notifications can keep their interactive buttons while Telegram receives the text. Personal zone and departure reminders use the Companion phone selected for each account.

## Chat with Sentient in Telegram

The optional two-way text chat blueprint requires **Home Assistant 2026.7 or later** and a working Sentient Assist pipeline. Use a private chat with your bot. Messages are handled by the conversation agent you select, using the same tools configured for that agent.

1. In Home Assistant, add the Telegram bot in **Polling** mode or use **Reconfigure** to switch your existing bot to Polling. Open the bot in Telegram, tap **Start**, and add your private chat ID as an allowed chat in Home Assistant. [Telegram bot setup](https://www.home-assistant.io/integrations/telegram_bot/)
2. Open **Settings → Automations & scenes → Blueprints → Import blueprint** and paste the blueprint link. Select **Create automation** on the imported blueprint. [Sentient Telegram chat blueprint](../blueprints/automation/sentient/telegram_chat.yaml)
3. Select your bot's **Update event**, enter the same private chat ID you allowed, and choose the conversation agent from your Sentient Assist pipeline. Save one automation per bot and private chat.
4. Send `What is 8 times 7?` as a text message to your bot. Sentient replies in the same chat. You can disable the automation from **Automations & scenes**.

## Questions on Telegram

Sentient normally asks its questions out loud, or on the Companion app when nobody is near a speaker. It can ask them on a Telegram contact instead, or as well.

1. Add the Telegram bot in **Polling** or **Webhook** mode, because Sentient has to receive the replies. **Broadcast** can only send. Open the bot in Telegram, tap **Start**, and add your chat as an allowed chat in Home Assistant.
2. In **Sentient → Settings → Voice & sound → Phone notifications**, turn on **Ask questions on Telegram** and choose the contact under **Telegram contact for questions**.
3. Under **Questions sent to Telegram**, choose which kinds go there: curiosity, offers and suggestions, routines it has noticed, ask-first requests, or everything else. The kinds you leave out are asked as before.
4. Under **When to use Telegram**, keep **Always**, or choose **Only when away** to have questions come to your phone only while you're out. Pick yourself under **Person to follow**: your phone, through your Home Assistant person entry, decides when you're away. With nobody chosen, it waits until everyone chosen under **Away lights → Away when all of these are out** (everyone with a person entry if none is chosen) is out. At home, questions are asked out loud as before. To keep some kinds in the house whatever happens (offers, say), leave them out of **Questions sent to Telegram**.
5. Turn on **Also speak them** if you want the question spoken (or sent to the Companion app) as well. Whichever is answered first counts, and the other does nothing.

Yes / No questions arrive with **Yes** and **No** buttons. A tap, or a plain “yes” or “no” typed in that chat, is handled exactly as it would be on a speaker, so it never goes through the AI. Open questions, and any reply that isn't a plain yes or no, go to your voice agent with the question attached, and its answer comes back in the same chat. A button or typed answer works for two hours at most.

Only the chosen chat can answer, and only while a question is open: Sentient does not read the rest of the chat. The text of each question passes through Telegram, which is why the setting is off until you turn it on. If Telegram can't take a question, it is asked as before. Automations that listen for `sentient_spoke` still see the question, with `question: true` and `telegram: true`.

If you also use the two-way chat blueprint above for the same chat, it answers typed messages too, so a typed "yes" would be answered twice. Add a condition to the automation that skips plain yes and no replies, for example `{{ (trigger.to_state.attributes.get('text') or '') | trim | lower not in ['yes', 'no', 'yeah', 'yep', 'nope', 'ok', 'okay'] }}`, or use the buttons.
