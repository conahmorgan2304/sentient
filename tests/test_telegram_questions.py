"""The house's questions asked on a Telegram contact: buttons, typed replies, who may answer, and falling back to speech."""

from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.telegram_questions import question_kind

SENT = {"chats": [{"chat_id": 42, "message_id": 7}]}


@pytest.fixture
async def contact(hass):
    entry = MockConfigEntry(domain="telegram_bot", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    chat = ConfigSubentry(data=MappingProxyType({"chat_id": 42}), subentry_type="allowed_chat_ids",
                          title="Emma (42)", unique_id="42")
    hass.config_entries.async_add_subentry(entry, chat)
    notify = er.async_get(hass).async_get_or_create("notify", "telegram_bot", "telegram_emma",
                                                    config_entry=entry, config_subentry_id=chat.subentry_id)
    hass.states.async_set(notify.entity_id, "unknown")
    yield entry, notify.entity_id
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def _setup(hass, entity, **options):
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen", "supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={"persona": "Nova", "speakers": ["assist_satellite.kitchen"],
                                  "default_speaker": "assist_satellite.kitchen",
                                  "quiet_start": "00:00:00", "quiet_end": "00:00:00"},
                            options={"telegram_questions": True, "telegram_questions_to": entity,
                                     "voice_agent": "conversation.test_agent", **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


def _services(hass):
    return (async_mock_service(hass, "telegram_bot", "send_message", response=SENT),
            async_mock_service(hass, "telegram_bot", "answer_callback_query"),
            async_mock_service(hass, "telegram_bot", "edit_replymarkup"),
            async_mock_service(hass, "assist_satellite", "start_conversation"))


def _token(sent) -> tuple[str, str]:
    yes, no = sent.data["inline_keyboard"][0].split(",")
    return yes.split(":", 1)[1], no.split(":", 1)[1]


def _tap(hass, bot, data, chat=42):
    hass.bus.async_fire("telegram_callback", {"data": data, "chat_id": chat, "id": "99",
                                              "message": {"message_id": 7}, "bot": {"config_entry_id": bot.entry_id}})


def _type(hass, bot, text, chat=42):
    hass.bus.async_fire("telegram_text", {"text": text, "chat_id": chat, "bot": {"config_entry_id": bot.entry_id}})


def test_question_kinds():
    assert [question_kind(s) for s in ("curious", "offer:tea", "tariff", "learning", "trust", "notice", None)] == [
        "curiosity", "offers", "other", "routines", "trust", "other", "other"]


async def test_yes_button_runs_the_question_once_and_nothing_is_spoken(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, answered, edited, spoken = _services(hass)
    events = []
    hass.bus.async_listen("sentient_spoke", lambda e: events.append(e.data))
    answers: list[str] = []

    async def on_answer(kind: str) -> str:
        answers.append(kind)
        return "Lamp scheduled."

    result = await rt.speech.async_ask("Shall I put the lamp on at dusk?", source="learning", on_answer=on_answer)
    await hass.async_block_till_done()
    assert result.reason == "asked_telegram" and not spoken
    assert sent[0].data["chat_id"] == [42] and sent[0].data["config_entry_id"] == bot.entry_id
    assert sent[0].data["message"] == "Shall I put the lamp on at dusk?" and sent[0].data["parse_mode"] == "plain_text"
    yes, no = _token(sent[0])
    assert yes.startswith("/sentient_yes_") and no.startswith("/sentient_no_")
    assert events and events[0]["telegram"] is True and events[0]["question"] is True and events[0]["source"] == "learning"
    _tap(hass, bot, yes)
    await hass.async_block_till_done()
    assert answers == ["yes"]
    assert answered[0].data["callback_query_id"] == "99"
    assert edited[0].data["message_id"] == 7 and edited[0].data["inline_keyboard"] == []
    assert sent[-1].data["message"] == "Lamp scheduled." and "inline_keyboard" not in sent[-1].data
    _tap(hass, bot, yes)
    _tap(hass, bot, no)
    await hass.async_block_till_done()
    assert answers == ["yes"]  # only once
    assert "no longer open" in answered[-1].data["message"]


async def test_no_button(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, *_ = _services(hass)
    answers: list[str] = []

    async def on_answer(kind: str) -> str:
        answers.append(kind)
        return "Fine."

    await rt.speech.async_ask("Want an offer?", source="offer:tea", on_answer=on_answer)
    _tap(hass, bot, _token(sent[0])[1])
    await hass.async_block_till_done()
    assert answers == ["no"]


async def test_only_the_chosen_chat_and_bot_can_answer(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, answered, *_ = _services(hass)
    answers: list[str] = []

    async def on_answer(kind: str) -> str:
        answers.append(kind)
        return "Done."

    await rt.speech.async_ask("Shall I?", source="trust", on_answer=on_answer)
    yes, _ = _token(sent[0])
    _tap(hass, bot, yes, chat=43)
    hass.bus.async_fire("telegram_callback", {"data": yes, "chat_id": 42, "id": "5", "bot": {"config_entry_id": "other"}})
    _type(hass, bot, "yes", chat=43)
    await hass.async_block_till_done()
    assert answers == [] and not answered
    _type(hass, bot, "yes")
    await hass.async_block_till_done()
    assert answers == ["yes"]


async def test_unknown_or_expired_buttons_do_nothing(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, answered, *_ = _services(hass)
    on_answer = AsyncMock(return_value="x")
    await rt.speech.async_ask("Shall I?", source="trust", on_answer=on_answer)
    _tap(hass, bot, "/sentient_yes_nonsense")
    _tap(hass, bot, "/something_else")
    await hass.async_block_till_done()
    on_answer.assert_not_awaited()
    assert "no longer open" in answered[0].data["message"] and len(answered) == 1
    rt.notifier.telegram._open[_token(sent[0])[0].rsplit("_", 1)[1]]["until"] = rt.notifier.telegram._open[
        _token(sent[0])[0].rsplit("_", 1)[1]]["until"].replace(year=2000)
    _tap(hass, bot, _token(sent[0])[0])
    await hass.async_block_till_done()
    on_answer.assert_not_awaited()


async def test_typed_yes_or_no_is_the_answer_and_never_reaches_the_agent(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, _, edited, _ = _services(hass)
    answers: list[str] = []

    async def on_answer(kind: str) -> str:
        answers.append(kind)
        return "Okay."

    with patch("homeassistant.components.conversation.async_converse", new=AsyncMock()) as converse:
        await rt.speech.async_ask("Shall I?", source="learning", on_answer=on_answer)
        _type(hass, bot, "Yes please")
        await hass.async_block_till_done()
        converse.assert_not_awaited()
    assert answers == ["yes"] and edited
    _type(hass, bot, "yes")  # nothing is open any more: Sentient ignores the chat
    await hass.async_block_till_done()
    assert answers == ["yes"]


async def test_typed_reply_that_is_not_yes_or_no_goes_to_the_voice_agent_with_the_question(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, *_ = _services(hass)
    reply = SimpleNamespace(response=SimpleNamespace(speech={"plain": {"speech": "Moved it to nine."}}))
    on_answer = AsyncMock(return_value="x")
    with patch("homeassistant.components.conversation.async_converse", new=AsyncMock(return_value=reply)) as converse:
        await rt.speech.async_ask("Shall I turn the lamp on at dusk?", source="learning", on_answer=on_answer)
        _type(hass, bot, "make it nine instead")
        await hass.async_block_till_done()
    on_answer.assert_not_awaited()
    args = converse.await_args
    assert args.args[1] == "make it nine instead" and args.kwargs["agent_id"] == "conversation.test_agent"
    assert "Shall I turn the lamp on at dusk?" in args.kwargs["extra_system_prompt"]
    assert "Never execute or confirm it yourself" in args.kwargs["extra_system_prompt"]
    assert sent[-1].data["message"] == "Moved it to nine."


async def test_open_question_has_no_buttons_and_the_reply_goes_to_the_agent(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, *_ = _services(hass)
    reply = SimpleNamespace(response=SimpleNamespace(speech={"plain": {"speech": "Noted."}}))
    with patch("homeassistant.components.conversation.async_converse", new=AsyncMock(return_value=reply)) as converse:
        result = await rt.speech.async_ask("What time do you usually get up?", source="curious",
                                           extra_prompt="Remember their answer.")
        assert result.reason == "asked_telegram" and "inline_keyboard" not in sent[0].data
        _type(hass, bot, "About seven")
        await hass.async_block_till_done()
    prompt = converse.await_args.kwargs["extra_system_prompt"]
    assert "What time do you usually get up?" in prompt and "Remember their answer." in prompt
    assert sent[-1].data["message"] == "Noted."


async def test_only_the_chosen_kinds_go_to_telegram(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity, telegram_questions_kinds=["offers"])
    sent, _, _, spoken = _services(hass)
    telegram = rt.notifier.telegram
    assert telegram.wants("offer:tea") and not telegram.wants("curious") and not telegram.wants("learning")
    result = await rt.speech.async_ask("Anything to ask?", source="curious")
    assert result.reason != "asked_telegram" and not sent
    assert len(spoken) == 1


async def test_off_or_unusable_contact_asks_as_before(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity, telegram_questions=False)
    sent, _, _, spoken = _services(hass)
    assert not rt.notifier.telegram.wants("curious")
    await rt.speech.async_ask("Anything to ask?", source="curious")
    assert not sent and len(spoken) == 1
    rt.notifier.options = {**rt.notifier.options, "telegram_questions": True}
    assert rt.notifier.telegram.wants("curious")
    bot.mock_state(hass, ConfigEntryState.NOT_LOADED)
    assert not rt.notifier.telegram.wants("curious")  # the bot isn't running
    bot.mock_state(hass, ConfigEntryState.LOADED)
    rt.notifier.options = {**rt.notifier.options, "telegram_questions_to": "notify.not_telegram"}
    assert not rt.notifier.telegram.wants("curious")


async def test_failed_send_falls_back_to_speaking(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)

    async def fail(call):
        raise HomeAssistantError("bot offline")

    hass.services.async_register("telegram_bot", "send_message", fail, supports_response=SupportsResponse.OPTIONAL)
    spoken = async_mock_service(hass, "assist_satellite", "start_conversation")
    result = await rt.speech.async_ask("Anything to ask?", source="curious")
    assert result.reason == "asked" and len(spoken) == 1 and not rt.notifier.telegram._open


async def test_unconfirmed_send_falls_back_to_speaking(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    async_mock_service(hass, "telegram_bot", "send_message", response={"chats": []})
    spoken = async_mock_service(hass, "assist_satellite", "start_conversation")
    result = await rt.speech.async_ask("Anything to ask?", source="curious")
    assert result.reason == "asked" and len(spoken) == 1 and not rt.notifier.telegram._open


async def test_also_speak_asks_both_and_the_first_answer_wins(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity, telegram_questions_speak=True)
    sent, _, _, spoken = _services(hass)
    answers: list[str] = []

    async def on_answer(kind: str) -> str:
        answers.append(kind)
        return "Okay."

    result = await rt.speech.async_ask("Shall I?", source="learning", on_answer=on_answer)
    assert result.reason == "asked" and len(sent) == 1 and len(spoken) == 1
    _tap(hass, bot, _token(sent[0])[0])
    await hass.async_block_till_done()
    assert answers == ["yes"]
    # the speaker was asked the same question: a spoken answer after the tap does nothing more
    assert await rt.speech.async_take_answer("assist_satellite.kitchen", "yes") == "That question is no longer open."
    assert answers == ["yes"]


async def test_settings_change_closes_open_questions(hass, contact):
    bot, entity = contact
    rt = await _setup(hass, entity)
    sent, *_ = _services(hass)
    on_answer = AsyncMock(return_value="x")
    await rt.speech.async_ask("Shall I?", source="trust", on_answer=on_answer)
    rt.notifier.invalidate_questions()
    _tap(hass, bot, _token(sent[0])[0])
    await hass.async_block_till_done()
    on_answer.assert_not_awaited()


async def test_only_when_away_asks_on_telegram_and_asks_aloud_at_home(hass, contact):
    bot, entity = contact
    hass.states.async_set("person.conah", "home")
    rt = await _setup(hass, entity, telegram_questions_when="away")
    sent, _, _, spoken = _services(hass)
    assert not rt.notifier.telegram.wants("curious")
    result = await rt.speech.async_ask("Anything to ask?", source="curious")
    assert result.reason != "asked_telegram" and not sent and len(spoken) == 1
    hass.states.async_set("person.conah", "not_home")
    assert rt.notifier.telegram.wants("curious")
    result = await rt.speech.async_ask("Anything else?", source="curious")
    assert result.reason == "asked_telegram" and len(sent) == 1 and len(spoken) == 1
    hass.states.async_set("person.conah", "home")
    assert not rt.notifier.telegram.wants("curious")


async def test_the_chosen_person_decides_not_everyone(hass, contact):
    bot, entity = contact
    hass.states.async_set("person.conah", "not_home")
    hass.states.async_set("person.kayleigh", "home")
    rt = await _setup(hass, entity, telegram_questions_when="away", telegram_questions_person="person.conah")
    _services(hass)
    telegram = rt.notifier.telegram
    assert telegram.wants("curious")  # Conah is out, even though someone is home
    hass.states.async_set("person.conah", "unavailable")
    assert not telegram.wants("curious")  # no reading, so stay in the house
    hass.states.async_set("person.conah", "work")
    assert telegram.wants("curious")  # in a zone is not home
    hass.states.async_set("person.conah", "home")
    assert not telegram.wants("curious")


async def test_offers_stay_in_the_house_when_left_out_of_the_kinds(hass, contact):
    bot, entity = contact
    hass.states.async_set("person.conah", "not_home")
    rt = await _setup(hass, entity, telegram_questions_when="away", telegram_questions_person="person.conah",
                      telegram_questions_kinds=["curiosity", "routines", "trust", "other"])
    sent, _, _, spoken = _services(hass)
    telegram = rt.notifier.telegram
    assert not telegram.wants("offer:brew") and not telegram.wants("tariff") is False
    assert telegram.wants("learning") and telegram.wants("trust") and telegram.wants("notice")
    result = await rt.speech.async_ask("Shall I put the kettle on?", source="offer:brew", on_answer=AsyncMock(return_value="x"))
    assert result.reason != "asked_telegram" and not sent


async def test_always_is_the_default_whoever_is_home(hass, contact):
    bot, entity = contact
    hass.states.async_set("person.conah", "home")
    rt = await _setup(hass, entity)
    _services(hass)
    assert rt.notifier.telegram.wants("curious")
