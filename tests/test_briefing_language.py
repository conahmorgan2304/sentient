"""The scheduled Briefing in the house's language: what the speaker, the Timeline and the phones each receive.

Spoken words follow "Say built-in sentences in the house's language" and the voice language; written words
(Timeline, phones) follow Home Assistant's language and "Sentient's own words in the house's language". They are
separate settings, so a house may hear English and read Italian. All of it from one AI call."""
from unittest.mock import patch

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN

BASE = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
    "briefings": True,
    "briefing_time": "07:30:00",
    "notify_targets": ["notify.phone"],
    "notify_when": ["urgent", "unheard"],
}
FACTS = {"weather": "rainy, 9°C"}
EN = "Good morning. It's rainy and nine degrees out. Nothing else needs doing."
IT = "Buongiorno. Fuori piove e ci sono nove gradi. Nient'altro da fare."
IT_PLAIN = "Fuori ci sono Piovoso, 9°C."  # the no-AI sentence, from Sentient's own Italian phrases


class Run:
    """One scheduled Briefing: what the AI was asked and what each destination received."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.structures: list[dict | None] = []
        self.speaker: list[str] = []
        self.phone: list[str] = []
        self.timeline: list[str] = []
        self.providers: list[str | None] = []
        self.trial: dict = {}
        self.usage: dict = {}


async def scheduled_briefing(hass: HomeAssistant, freezer, options: dict, reply, *, house="it", speaker=True,
                             urgent=False, local_reply=None) -> Run:
    """Drive the real scheduled entry point (the time-of-day check), not async_speak_briefing directly."""
    hass.config.language = house
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=7, minute=30, second=0, microsecond=0)))
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**BASE, **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    hass.states.async_set("notify.phone", "unknown")
    if local_reply is not None:
        hass.states.async_set("ai_task.cloud", "idle")
        hass.states.async_set("ai_task.local", "idle")
    announce = async_mock_service(hass, "assist_satellite", "announce")
    notify = async_mock_service(hass, "notify", "send_message")
    run = Run()

    async def generate(call: ServiceCall):
        if "Sentence:" in call.data["instructions"]:  # the router's own translation of English speech
            run.prompts.append("TRANSLATION")
            return {"conversation_id": "x", "data": IT}
        run.prompts.append(call.data["instructions"])
        run.structures.append(call.data.get("structure"))
        run.providers.append(call.data.get("entity_id"))
        if local_reply is not None and call.data.get("entity_id") == "ai_task.local":
            return {"data": local_reply}
        if reply is None:
            raise HomeAssistantError("no model")
        return {"conversation_id": "x", "data": reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    rt = entry.runtime_data
    rt.speech.nobody_about = False
    chosen = ["assist_satellite.kitchen"] if speaker else []
    with patch.object(type(rt.speech), "pick_speaker", lambda self, important=True: chosen), \
            patch.object(rt.tracker, "best_area", lambda candidates=None: "kitchen"), \
            patch("custom_components.sentient.upkeep.gather_briefing", return_value=dict(FACTS)):
        if urgent:
            await rt.upkeep.async_speak_briefing("urgent")
        else:
            rt.upkeep._maybe_briefing(rt, dt_util.utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)
    run.speaker = [c.data["message"] for c in announce]
    run.phone = [c.data["message"] for c in notify]
    run.timeline = [i["text"] for i in rt.timeline.items if i.get("kind") in ("said", "held")]
    if local_reply is not None:
        run.trial = rt.ai.background_trial.report()
        run.usage = rt.ai.describe()["routing_usage"]["today"]
    return run


def asked_for(run: Run) -> str:
    return next(p for p in run.prompts if p != "TRANSLATION")


# ----- the house speaks and reads the same language -------------------------------------------------------------

async def test_spoken_and_written_italian_is_one_text_and_one_ai_call(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": True}, IT)
    assert run.speaker == [IT] and run.timeline == [IT]
    assert run.prompts.count("TRANSLATION") == 0 and len(run.prompts) == 1
    assert "in Italian" in asked_for(run) and run.structures == [None]  # nothing about a second text


async def test_an_explicit_italian_voice_is_the_same(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": True, "voice_language": "it"}, IT)
    assert run.speaker == [IT] and run.timeline == [IT] and len(run.prompts) == 1


async def test_english_house_is_unchanged(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": True}, EN, house="en")
    assert run.speaker == [EN] and run.timeline == [EN] and run.structures == [None]
    assert "in British English" in asked_for(run)


# ----- spoken and written settings are separate -----------------------------------------------------------------

async def test_built_in_sentences_off_still_writes_the_timeline_in_italian(hass, freezer) -> None:
    """The reporter's case: Home Assistant and Sentient in Italian, nothing forcing the voice. The voice is left
    as it is (English: that setting is off), but what is written down is Italian."""
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, {"spoken": EN, "written": IT})
    assert run.speaker == [EN]  # the setting's promise: the voice may be an English one
    assert run.timeline == [IT]  # written words follow Home Assistant's language
    assert len(run.prompts) == 1 and set(run.structures[0]) == {"spoken", "written"}
    assert "Italian" in asked_for(run) and "British English" in asked_for(run)


async def test_an_english_voice_with_italian_text(hass, freezer) -> None:
    options = {"speak_house_language": True, "voice_language": "en"}
    run = await scheduled_briefing(hass, freezer, options, {"spoken": EN, "written": IT})
    assert run.speaker == [EN] and run.timeline == [IT] and len(run.prompts) == 1


async def test_text_in_the_house_language_switched_off_stays_as_it_was(hass, freezer) -> None:
    options = {"speak_house_language": False, "house_language_text": False}
    run = await scheduled_briefing(hass, freezer, options, EN)
    assert run.speaker == [EN] and run.timeline == [EN] and run.structures == [None]


# ----- the AI answers in English anyway --------------------------------------------------------------------------

async def test_english_written_text_from_the_ai_is_replaced_without_another_call(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, {"spoken": EN, "written": EN})
    assert run.speaker == [EN]
    assert run.timeline == [IT_PLAIN]  # Sentient's own Italian sentence, no model
    assert len(run.prompts) == 1


async def test_a_plain_english_reply_where_two_texts_were_asked(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, EN)
    assert run.speaker == [EN] and run.timeline == [IT_PLAIN] and len(run.prompts) == 1


async def test_a_missing_spoken_text_falls_back_to_sentients_own_sentence(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, {"written": IT})
    assert run.speaker == ["It's rainy, 9°C out."] and run.timeline == [IT]


# ----- no AI --------------------------------------------------------------------------------------------------------

async def test_without_the_ai_each_destination_gets_its_own_language(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, None)
    assert run.speaker == ["It's rainy, 9°C out."] and run.timeline == [IT_PLAIN]


async def test_without_the_ai_italian_voice_and_text(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": True}, None)
    assert run.speaker == ["Fuori ci sono Piovoso, nove gradi."]  # "Say numbers as words" is for the voice only
    assert run.timeline == [IT_PLAIN]


async def test_nothing_to_say_is_also_in_italian(hass, freezer) -> None:
    from custom_components.sentient import phrases
    from custom_components.sentient.upkeep import plain_briefing

    await phrases.async_load(hass, "it")
    assert plain_briefing({}, "it") == "Non c'è niente da fare adesso."


# ----- phones ----------------------------------------------------------------------------------------------------------

async def test_the_phone_gets_the_written_text_when_nobody_could_hear_it(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, {"spoken": EN, "written": IT},
                                   speaker=False)
    assert run.speaker == [] and run.timeline == [IT] and run.phone == [IT]


async def test_the_phone_gets_the_written_text_of_an_urgent_briefing(hass, freezer) -> None:
    run = await scheduled_briefing(hass, freezer, {"speak_house_language": False}, {"spoken": EN, "written": IT},
                                   urgent=True)
    assert run.speaker == [EN] and run.timeline == [IT] and run.phone == [IT]


async def test_plain_english_scheduled_briefing_compares_local_text_but_never_serves_it(hass, freezer):
    options = {"speak_house_language": True, "ai_task_entity": "ai_task.cloud", "ai_routing_enabled": True,
               "ai_routing_alternative": "ai_task.local", "ai_routing_alternative_cost": 0,
               "ai_routing_background_trial": True}
    run = await scheduled_briefing(hass, freezer, options, EN, house="en",
                                   local_reply="A differently worded candidate.")
    assert run.speaker == run.timeline == [EN]
    assert run.providers == ["ai_task.cloud", "ai_task.local"]
    assert run.prompts[0] == run.prompts[1]
    assert run.structures == [None, None]
    assert run.trial["attempts_today"] == 1 and run.usage["trial_calls"] == 1
    assert run.usage["replaced"] == 0 and not run.trial["serving"]
    job = next(row for row in run.trial["readiness"] if row["job"] == "briefing")
    assert job["samples"] == job["valid"] == 1 and job["checks"] == job["decisions"] == 0
    assert not job["eligible_to_serve"]


async def test_plain_italian_scheduled_briefing_keeps_only_the_real_provider_reply(hass, freezer):
    options = {"speak_house_language": True, "ai_task_entity": "ai_task.cloud", "ai_routing_enabled": True,
               "ai_routing_alternative": "ai_task.local", "ai_routing_alternative_cost": 0,
               "ai_routing_background_trial": True}
    run = await scheduled_briefing(hass, freezer, options, IT, house="it",
                                   local_reply="Una risposta alternativa.")
    assert run.speaker == run.timeline == [IT]
    assert run.providers == ["ai_task.cloud", "ai_task.local"]
    assert run.prompts[0] == run.prompts[1] and "in Italian" in run.prompts[0]
    assert run.structures == [None, None]
    assert run.trial["jobs"][0]["valid"] == 1 and not run.trial["serving"]


async def test_split_language_scheduled_briefing_retains_structured_validation(hass, freezer):
    options = {"speak_house_language": False, "ai_task_entity": "ai_task.cloud", "ai_routing_enabled": True,
               "ai_routing_alternative": "ai_task.local", "ai_routing_alternative_cost": 0,
               "ai_routing_background_trial": True}
    run = await scheduled_briefing(hass, freezer, options, {"spoken": EN, "written": IT}, house="it",
                                   local_reply={"spoken": "Candidate speech", "written": "Testo alternativo"})
    assert run.speaker == [EN] and run.timeline == [IT]
    assert run.providers == ["ai_task.cloud", "ai_task.local"]
    assert run.prompts[0] == run.prompts[1] and run.structures[0] == run.structures[1]
    assert run.trial["jobs"][0]["valid"] == 1 and run.trial["jobs"][0]["decisions"] == 0
