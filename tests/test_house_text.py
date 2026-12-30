"""Sentient's own sentences in the house's language: the catalogue, the matcher and where it's used."""

import json
from pathlib import Path
import re

import pytest
from homeassistant.core import HomeAssistant

from custom_components.sentient import language, phrases
from custom_components.sentient.const import DOMAIN
from tests.test_language import _setup

DIR = Path(phrases.DIR)
EN = json.loads((DIR / "en.json").read_text(encoding="utf-8"))
LANGS = sorted(p.stem for p in DIR.glob("*.json") if p.stem != "en")
SLOTS = re.compile(r"\{[a-z]+\}")


def test_catalogue_is_a_sorted_list_of_unique_templates() -> None:
    assert isinstance(EN, list) and len(EN) > 500
    assert len(set(EN)) == len(EN)
    assert sorted(EN) == EN


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_has_every_template_with_its_slots(lang: str) -> None:
    tr = json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8"))
    assert set(tr) == set(EN)
    for en, text in tr.items():
        assert isinstance(text, str) and text.strip(), en
        # a translation may drop a plural ending's slot, but never invent one
        required = set(re.findall(r"(?<![a-zA-Z])\{[a-z]+\}", en))
        assert required <= set(SLOTS.findall(text)) <= set(SLOTS.findall(en)), en


def test_all_languages_are_there() -> None:
    assert LANGS == [
        "ar", "bn", "cs", "da", "de", "el", "es", "fi",
        "fr", "he", "hi", "hu", "id", "it", "ja", "ko",
        "nb", "nl", "pl", "pt", "pt-br", "ro", "ru", "sv",
        "th", "tr", "uk", "vi", "zh", "zh-hant",
    ]


D = phrases.compile_dictionary({
    "The washing machine's finished.": "Pralka skończyła.",
    "{a} is offline": "{a} jest offline",
    "The AI": "AI",
    "Kitchen": "Kuchnia",
    "{a} thing{b} to look at": "{a} rzeczy do sprawdzenia",
    "Running now: ": "Teraz działa: ",
    " (someone was up)": " (ktoś nie spał)",
    "It's down to {a} degrees in {b}": "Spadło do {a} stopni w {b}",
    " — it's clear now": " — już czysto",
    "Awake": "Czuwa",
})


@pytest.mark.parametrize(("text", "want"), [
    ("The washing machine's finished.", "Pralka skończyła."),
    ("THE WASHING MACHINE'S FINISHED.", "PRALKA SKOŃCZYŁA."),
    ("The AI is offline", "AI jest offline"),
    ("1 thing to look at", "1 rzeczy do sprawdzenia"),
    ("3 things to look at", "3 rzeczy do sprawdzenia"),
    ("Running now: The washing machine's finished.", "Teraz działa: Pralka skończyła."),
    ("Running now: something new", "Teraz działa: something new"),
    ("Lights on (someone was up)", "Lights on (ktoś nie spał)"),
    # the ending stays an ending rather than vanishing into the last slot
    ("It's down to 2 degrees in Kitchen — it's clear now", "Spadło do 2 stopni w Kuchnia — już czysto"),
    ("Awake · The AI is offline · Else", "Czuwa · AI jest offline · Else"),
    ("Awake · The AI is offline", "Czuwa · AI jest offline"),
    ("Not one of ours", None),
])
def test_matcher(text: str, want: str | None) -> None:
    assert phrases._one(text, D) == want


@pytest.mark.parametrize(("head", "reason", "want"), [
    ("TV Studio is offline", "its integration, TV Studio, keeps retrying to connect",
     "TV Studio è offline — la sua integrazione, TV Studio, continua a ritentare la connessione"),
    ("TV Studio is offline (and 2 of its devices)", "its integration, TV Studio, failed to start",
     "TV Studio è offline (e 2 dei suoi dispositivi) — la sua integrazione, TV Studio, avvio non riuscito"),
    ("TV Studio is offline", "its integration, TV Studio, failed to update",
     "TV Studio è offline — la sua integrazione, TV Studio, aggiornamento non riuscito"),
    ("TV Studio is offline", "3 TV Studio devices dropped together — probably TV Studio or the network, not each device",
     "TV Studio è offline — 3 TV Studio dispositivi sono caduti insieme — probabilmente TV Studio o la rete, non ogni dispositivo"),
])
def test_italian_offline_report_translates_status_and_reason(head, reason, want) -> None:
    phrases.load("it")
    assert phrases.translate(f"{head} — {reason}", "it") == want


def test_translate_keeps_unknown_text_and_spacing(monkeypatch) -> None:
    monkeypatch.setitem(phrases._loaded, "xx", D)
    assert phrases.translate("  The AI is offline ", "xx") == "  AI jest offline "
    assert phrases.translate("Something else", "xx") == "Something else"
    assert phrases.translate("42", "xx") == "42"
    assert phrases.translate("The AI is offline", "en") == "The AI is offline"
    assert phrases.translate("The AI is offline", "zz") == "The AI is offline"


def test_real_polish_file() -> None:
    assert phrases.load("pl-PL") is not None
    assert phrases.translate("Cancelled. No action was taken.", "pl-pl") == "Anulowano. Nic nie zostało zrobione."
    assert phrases.translate("Lights on (someone was up)", "pl-pl") == "Lights on (ktoś nie spał)"
    assert phrases.load("en") is None and phrases.load("zz") is None


def test_fixed_voice_replies_are_in_the_house_language() -> None:
    # conversation.py, trust.py, action_recovery.py and clarification.py: whole replies, and replies built in parts
    assert phrases.load("it") is not None and phrases.load("de") is not None
    assert phrases.translate("No devices were changed.", "it") == "Nessun dispositivo è stato modificato."
    assert phrases.translate("Request sent.", "de") == "Anfrage gesendet."
    assert phrases.translate("Okay, I've stopped the repeating reminders.", "de") == "Okay, ich habe die wiederholten Erinnerungen gestoppt."
    assert phrases.translate(
        "The speaker request timed out. I couldn't confirm playback, and I haven't retried it.", "it",
    ) == "La richiesta all'altoparlante è scaduta. Non ho potuto confermare la riproduzione e non ho riprovato."
    # an opening and an ending around text that stays as it was: the topic, the readings
    assert phrases.translate("We were discussing the front door. What would you like to check next?", "it") == (
        "Stavamo parlando di the front door. Cosa vuoi controllare ora?")
    assert phrases.translate("Picking up the heating. Current reports: Lamp: on. What would you like to check next?", "de") == (
        "Ich mache weiter mit the heating. Aktuelle Meldungen: Lamp: on. Was möchtest du als Nächstes prüfen?")
    assert phrases.translate("I could not match that answer. Please use a listed name or number. Which device do you mean?", "it") == (
        "Non sono riuscito ad abbinare quella risposta. Usa un nome o un numero dell'elenco. Quale dispositivo intendi?")
    # what isn't ours stays as it was
    assert phrases.translate("Something we never wrote.", "it") == "Something we never wrote."


def test_an_alarms_own_wording_is_in_the_house_language() -> None:
    # alarms.py: "It's 12:12. Wake-up." — the time is pinned, so no other "It's …" sentence reads as an alarm
    assert phrases.load("it") is not None and phrases.load("de") is not None
    assert phrases.translate("It's 12:12. Wake-up.", "it") == "Sono le 12:12. Wake-up."
    assert phrases.translate("It's 5:45. Work. Take the bins out.", "it") == "Sono le 5:45. Work. Take the bins out."
    assert phrases.translate("It's 7:30. Gym.", "de") == "Es ist 7:30 Uhr. Gym."
    assert phrases.translate("It's cold. Close the window.", "it") == "It's cold. Close the window."
    # an alarm's note ending in " out." isn't "It's {a} out."
    assert phrases.translate("It's 6:00. Bins. Put the bins out.", "it") == "Sono le 6:00. Bins. Put the bins out."


async def test_written_and_spoken_language_follow_the_settings(hass: HomeAssistant) -> None:
    await _setup(hass, house_language="pl", speak_house_language=False)
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert language.written_language(hass, rt.options) == "pl"
    assert language.spoken_language(hass, rt.options) is None
    assert "Polish" in language.write_in_line(hass, rt.options, spoken=False)
    assert language.write_in_line(hass, rt.options, spoken=True) == ""
    off = {**rt.options, "house_language_text": False}
    assert language.written_language(hass, off) is None
    assert language.write_in_line(hass, off, spoken=False) == ""


async def test_english_house_writes_nothing_extra(hass: HomeAssistant) -> None:
    await _setup(hass, house_language="en")
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert language.written_language(hass, rt.options) is None
    assert language.write_in(hass, rt.options, spoken=False) == "British English"
    assert language.write_in_line(hass, rt.options, spoken=False) == ""


async def test_notifications_use_the_catalogue(hass: HomeAssistant) -> None:
    await _setup(hass, house_language="pl")
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    got = await phrases.async_written(hass, rt.options, "Cancelled. No action was taken.\nSomething new")
    assert got == "Anulowano. Nic nie zostało zrobione.\nSomething new"
    off = {**rt.options, "house_language_text": False}
    assert await phrases.async_written(hass, off, "Cancelled. No action was taken.") == "Cancelled. No action was taken."


async def test_speech_uses_the_catalogue_without_ai(hass: HomeAssistant) -> None:
    calls = await _setup(hass, house_language="pl")
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    said = await language.async_in_house_language(hass, rt.options, "Cancelled. No action was taken.")
    assert said == "Anulowano. Nic nie zostało zrobione."
    assert not calls


async def test_mind_sensor_tells_the_page(hass: HomeAssistant) -> None:
    await _setup(hass, house_language="pl", house_language_text=False)
    states = [s for s in hass.states.async_all("sensor") if "house_language_text" in s.attributes]
    assert states and states[0].attributes["house_language_text"] is False


async def test_voice_reply_in_the_conversation_language(hass: HomeAssistant) -> None:
    from dataclasses import replace

    from tests.test_voice_sessions_control import agent, request, response

    obj, _ = agent(hass, {})
    polish = replace(request("anuluj"), language="pl")
    out = await obj._localise_result(response("Cancelled. No action was taken."), polish)
    assert out.response.speech["plain"]["speech"] == "Anulowano. Nic nie zostało zrobione."
    out = await obj._localise_result(response("Cancelled. No action was taken."), request("cancel"))
    assert out.response.speech["plain"]["speech"] == "Cancelled. No action was taken."
    obj, _ = agent(hass, {"house_language_text": False})
    out = await obj._localise_result(response("Cancelled. No action was taken."), polish)
    assert out.response.speech["plain"]["speech"] == "Cancelled. No action was taken."


async def test_safety_alert_wording_comes_before_general_sentences(hass: HomeAssistant) -> None:
    calls = await _setup(hass, house_language="fi")
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    await phrases.async_load(hass, "fi")
    said = await language.async_in_house_language(hass, rt.options, "Smoke in the kitchen!", urgent=True)
    assert said == "Savua havaittu: kitchen!"
    assert not calls


@pytest.mark.parametrize(("lang", "want"), [("ru", "Обнаружен дым: kitchen!"), ("pt-BR", "Fumaça detectada: kitchen!"),
                                            ("de", "Rauch erkannt: kitchen!")])
async def test_every_language_has_safety_alert_wording(hass: HomeAssistant, lang: str, want: str) -> None:
    calls = await _setup(hass, house_language=lang)
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    phrases._loaded.pop(lang.lower(), None)  # not read yet: an urgent alert still gets it
    assert await language.async_in_house_language(hass, rt.options, "Smoke in the kitchen!", urgent=True) == want
    assert not calls


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_can_word_an_alarm(lang: str) -> None:
    from custom_components.sentient.voice_locale import safety_sentence

    phrases.load(lang)
    assert safety_sentence("The burglar alarm has gone off!", lang).endswith(": burglar alarm!")


def test_assembled_overview_mind_and_security_text_in_polish(monkeypatch) -> None:
    # The browser uses both files. Compile those same templates here to check
    # that server-side matching also handles names, states and dotted lists.
    page = json.loads((DIR.parent / "pl.json").read_text(encoding="utf-8"))
    house = json.loads((DIR / "pl.json").read_text(encoding="utf-8"))
    monkeypatch.setitem(phrases._loaded, "pl", phrases.compile_dictionary(house | page))
    cases = json.loads((Path(__file__).parent / "fixtures/assembled_text_pl.json").read_text(encoding="utf-8"))
    for english, polish in cases:
        assert phrases.translate(english, "pl") == polish, english


def test_recent_release_notes_are_translated_in_polish() -> None:
    from custom_components.sentient.whatsnew import NOTES

    house = json.loads((DIR / "pl.json").read_text(encoding="utf-8"))
    assert phrases.load("pl") is not None
    for version, notes in NOTES.items():
        if tuple(map(int, version.split("."))) >= (1, 19, 0):
            for note in notes:
                assert phrases.translate(note, "pl") == house[note] != note


def test_current_release_has_whats_new_notes() -> None:
    """A release with no notes shows nothing after the update; CI stops it here."""
    from custom_components.sentient.whatsnew import NOTES

    manifest = json.loads((DIR.parents[2] / "manifest.json").read_text(encoding="utf-8"))
    assert NOTES.get(manifest["version"]), f"add What's New notes for {manifest['version']} to whatsnew.py"


def test_recent_release_notes_are_in_every_house_language() -> None:
    from custom_components.sentient.whatsnew import NOTES

    english = set(json.loads((DIR / "en.json").read_text(encoding="utf-8")))
    recent = [note for version, notes in NOTES.items()
              if tuple(map(int, version.split("."))) >= (1, 19, 0) for note in notes]
    assert not [note for note in recent if note not in english], "add the note to frontend/i18n/house/en.json"
    for path in sorted(DIR.glob("*.json")):
        if path.name == "en.json":
            continue
        house = json.loads(path.read_text(encoding="utf-8"))
        missing = [note for note in recent if not house.get(note)]
        assert not missing, f"{path.name}: {missing[:1]}"


def test_settings_translations_have_every_key() -> None:
    def keys(node, prefix=""):
        if not isinstance(node, dict):
            return {prefix}
        return {k for key, value in node.items() for k in keys(value, f"{prefix}/{key}")}

    folder = DIR.parents[2] / "translations"
    english = keys(json.loads((folder / "en.json").read_text(encoding="utf-8")))
    for path in sorted(folder.glob("*.json")):
        missing = english - keys(json.loads(path.read_text(encoding="utf-8")))
        assert not missing, f"{path.name} is missing {sorted(missing)[:3]}"


# ---- what the timeline says is in the house's language (#282) ----
import ast  # noqa: E402

SRC = Path(phrases.__file__).parent
# one-word labels and lines put together from parts at run time, which the catalogue covers piece by piece
TIMELINE_NOT_SENTENCES = {"schedule", "learning", "privacy"}


def _sample(node):
    """The text an f-string or string writes, with each {…} standing in as a made-up word."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out = []
        for i, v in enumerate(node.values):
            out.append(v.value if isinstance(v, ast.Constant) else f"Qzv{i}")
        return "".join(out)
    return None  # built from parts: covered piece by piece


def test_every_timeline_line_is_in_the_catalogue() -> None:
    """A new timeline line in English only fails here: add it to i18n/house/en.json and every language."""
    d = phrases.compile_dictionary({k: "⁣" + k for k in EN})
    missing = []
    for path in sorted(SRC.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add"
                    and "timeline" in ast.unparse(node.func.value) and len(node.args) >= 2):
                continue
            text = _sample(node.args[1])
            if text and text.strip() not in TIMELINE_NOT_SENTENCES and re.search(r"[A-Za-z]{2}", text.replace("Qzv", "")) \
                    and phrases._one(text.strip(), d) is None:
                missing.append(f"{path.name}:{node.lineno}: {text}")
    assert missing == []


@pytest.mark.parametrize(("text", "has"), [
    ("Reminder: Kitchen still needs a tidy: toys on the floor.", "Przypomnienie"),
    ("That's the end of the book. Say 'start it again' to begin from the start.", "koniec książki"),
    ("The house usually goes to bed around 22:30 and is up around 07:00.", "Dom zwykle"),
    ("I couldn't verify the date on the calendar.", "kalendarzu"),
    ("Is there anything else you'd like to know?", "Czy chcesz"),
    ("Heating schedule: Weekdays", "Harmonogram ogrzewania"),
    ("Dishwasher finished", "skończone"),
    ("Frigate review: Qzv1", "Analiza Frigate"),
    ("Saved review for the matched event, not a new clip look · after: Qzv1", "Zapisana analiza"),
])
def test_spoken_and_written_lines_in_polish(text: str, has: str) -> None:
    out = phrases.translate(text, "pl") if phrases.load("pl") else text
    assert out != text and has in out, out


def test_memory_summary_translates_each_kind() -> None:
    phrases.load("pl")
    assert phrases.translate("3 memories · 2 facts · 1 routines", "pl") == "Wspomnienia (3) · fakty: 2 · procedury: 1"


@pytest.mark.parametrize(("lang", "days", "weeks", "tomorrow"), [
    ("it", "Hall Sensor: rimane circa 5 giorni (12%)", "Hall Sensor: rimane circa 3 settimane (12%)", "Hall Sensor: rimane circa un giorno (9%)"),
    ("pl", "Hall Sensor: zostało około 5 dni (12%)", "Hall Sensor: zostało około 3 tygodni (12%)", "Hall Sensor: zostało około jednego dnia (9%)"),
])
def test_battery_forecast_translates_its_time_left(lang, days, weeks, tomorrow) -> None:
    phrases.load(lang)
    assert phrases.translate("Hall Sensor: about 5 days left (12%)", lang) == days
    assert phrases.translate("Hall Sensor: about 3 weeks left (12%)", lang) == weeks
    assert phrases.translate("Hall Sensor: about a day left (9%)", lang) == tomorrow


@pytest.mark.parametrize(("lang", "has"), [
    ("pl", "starsze odczyty nie mają zweryfikowanego źródła"),
    ("it", "le letture precedenti non hanno una fonte verificata"),
])
def test_legacy_battery_depletion_source_caveat_translates(lang, has):
    phrases.load(lang)
    text = "Hall Sensor: about 5 days left (12%) · older readings lack a verified source"
    result = phrases.translate(text, lang)
    assert has in result and "about 5 days" not in result, result


@pytest.mark.parametrize(("lang", "has"), [
    ("pl", "zapisy lub bieżący odczyt połączenia są niekompletne"),
    ("it", "i registri o la lettura attuale della connessione sono incompleti"),
])
def test_neutral_repair_outcome_is_translated(lang, has):
    phrases.load(lang)
    text = "I couldn't verify whether the repair to Porch held. The records or the current connection reading are incomplete."
    result = phrases.translate(text, lang)
    assert has in result.lower() and "couldn't verify" not in result, result
