"""Answer a direct speaker identification question using an optional local match."""

import re

from homeassistant.components.conversation import ConversationInput
from homeassistant.core import HomeAssistant

VOICE_RECOGNITION_DOMAIN = "sentient_voice_recognition"
SPEAKER_FOR_TURN = f"{VOICE_RECOGNITION_DOMAIN}.speaker_for_turn"

# Keep this anchored: questions about a radio, a visitor, a named person or
# a recording are not questions about the present speaker.
_IDENTITY_QUESTION = re.compile(
    r"(?:please |(?:(?:can|could|would) you (?:please )?)?"
    r"(?:tell(?: me)?|say|work out|figure out) |do you know |(?:can|could) you )?"
    r"(?:who am i|who i am|what(?: is|'s) my name|"
    r"who(?: is|'s| you think is| do you think is) (?:speaking|talking)(?: to you)?|"
    r"whose voice is this|(?:recognise|recognize|identify|match) my voice|"
    r"identify me(?= (?:by|from|using|based on|about) ))"
    r"(?: right now| now| at the moment)?"
    r"(?: (?:by|from|using|based on|about) (?:the sound of my voice|my voice|"
    r"the way (?:i am|i'm) speaking|how (?:i am|i'm) speaking|how i sound|the sound of my speaking))?"
    r"(?: right now| now| at the moment)?(?: please)?[?.!]*"
)
_FILLER = re.compile(r"^(?:(?:uh|um|erm|ah|okay|ok)[, ]+)+")


def identity_question(request: ConversationInput) -> bool:
    """Is the current request an English question about speaker identity?"""
    text = _FILLER.sub("", " ".join(request.text.casefold().replace("’", "'").split()))
    return request.language.partition("-")[0].lower() == "en" and bool(_IDENTITY_QUESTION.fullmatch(text))


def speaker_identity_reply(
    hass: HomeAssistant, request: ConversationInput, *, guest: bool
) -> str | None:
    """Use the local result for an English identity check on this Assist turn."""
    lookup = hass.data.get(SPEAKER_FOR_TURN)
    if lookup is None or not identity_question(request) or (speaker := lookup(request)) is None:
        return None
    if guest:
        return "Voice identification is unavailable in guest mode."
    if (getattr(speaker, "reason", None) == "matched"
            and speaker.speaker_id and speaker.display_name):
        return f"Your voice matches {speaker.display_name}'s profile."
    return "I couldn't match your voice to a profile this time."
