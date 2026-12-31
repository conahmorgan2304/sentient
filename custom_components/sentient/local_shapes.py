"""Small, source-bound local inference contracts for diagnostic shadow work.

The ordinary provider and all live actions keep their existing contracts.
A local model can select or annotate evidence, not invent identifiers or
compose an unsupported device action. Decode before the original guard.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class LocalShape:
    instructions: str
    structure: dict
    decode: Callable[[object], dict | str | None]


# Common household search associations. These are search vocabulary, not
# factual assertions or evidence that a device performed any action. Use the
# existing word expansion as well; unknown subjects retain a free-text field.
_ASSOCIATIONS = (
    ({"kettle"}, {"brew", "tea", "cuppa", "boil", "drink", "kitchen"}),
    ({"mug", "mugs", "cup", "cups"}, {"cup", "cups", "coffee", "tea", "drink"}),
    ({"cardboard"}, {"boxes", "paper", "packaging", "waste", "recycling"}),
    ({"bin", "bins", "rubbish", "refuse", "recycling"}, {"collection", "waste", "wheelie", "rubbish", "refuse"}),
    ({"broom"}, {"sweep", "sweeping", "brush", "cleaning", "floor", "tidy"}),
    ({"hoover", "vacuum", "hoovering"}, {"vacuum", "cleaning", "carpet", "floor", "suction", "cleaner"}),
)


def _search_choices(text: str) -> list[str]:
    from .memory import _expand, _words

    words = _words(text)
    # Prefer a specific named object over broad associations from incidental
    # words (cardboard in recycling is not itself the refuse collection).
    candidates = next((related - words for terms, related in _ASSOCIATIONS if terms & words),
                      _expand(words) - words)
    return sorted(candidates - {"none"})[:12]


def tags_shape(texts: dict[str, str]) -> LocalShape | None:
    """A schema field per exact memory, with known vocabulary where possible."""
    if not 1 <= len(texts) <= 8:
        return None
    fields = {f"m_{mid}": mid for mid in texts}
    choices = {key: _search_choices(texts[mid]) for key, mid in fields.items()}
    structure = {
        key: ({"description": f"Select a relevant search word for this memory: {texts[mid]}",
               "required": True, "selector": {"select": {"options": ["none", *choices[key]]}}}
              if choices[key] else
              {"description": f"One to three useful search words for this memory: {texts[mid]}",
               "required": True, "selector": {"text": {}}})
        for key, mid in fields.items()
    }
    instructions = (
        "For each field, choose one relevant search word from its allowed choices, or none if unsure. "
        "For a free-text field give one to three genuinely useful single British English words not present in the memory, "
        "comma-separated; empty if unsure. Use alternative names or words for what the object does, not location words, "
        "prepositions or generic words such as item. Do not invent names or facts.\n" +
        "\n".join(f"{key}: {texts[mid]}" for key, mid in fields.items())
    )

    def decode(value):
        if (not isinstance(value, dict) or set(value) != set(fields)
                or any(not isinstance(v, str) or "\n" in v or "\r" in v for v in value.values())):
            return None
        if any(choices[key] and value[key] not in {"none", *choices[key]} for key in fields):
            return None
        return {"tags": "\n".join(f"{mid}: {'' if choices[key] and value[key] == 'none' else value[key]}"
                                  for key, mid in fields.items())}

    return LocalShape(instructions, structure, decode)
