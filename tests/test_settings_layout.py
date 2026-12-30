"""The Settings menu, the pages on the tabs and the folding sections stay complete as settings are added."""
import re
from pathlib import Path

from custom_components.sentient.websocket import DEPENDS, DEPENDS_ANY, GROUPS, SECTIONS

PANEL = Path(__file__).parents[1] / "custom_components/sentient/frontend/sentient-panel.js"


def _menus_and_tabs():
    js = PANEL.read_text()
    block = js[js.index("const menus = ["):js.index("const placed = new Set")]
    menus = [re.findall(r'"([a-z_]+)"', ids) for ids in re.findall(r'"[^"]+", \[([^\]]*)\]\]', block)]
    tabs_block = js[js.index("const ON_TABS = {"):js.index("const TAB_OF")]
    on_tabs = re.findall(r'"([a-z_]+)"', "".join(re.findall(r"\[([^\]]*)\]", tabs_block)))
    return [i for m in menus for i in m], on_tabs


def test_every_settings_page_has_exactly_one_home():
    in_menus, on_tabs = _menus_and_tabs()
    for gid, *_ in GROUPS:
        homes = in_menus.count(gid) + on_tabs.count(gid)
        assert homes == 1, f"{gid} appears {homes} times across the Settings menu and the tabs"


def test_folding_sections_hold_every_setting_of_their_page_once():
    from custom_components.sentient.const import FIXED_SETTINGS

    for gid, sections in SECTIONS.items():
        keys = [k for k in next(g[4] for g in GROUPS if g[0] == gid) if k not in FIXED_SETTINGS]
        named = [n for s in sections for n in s["names"] if n not in FIXED_SETTINGS]
        assert sorted(named) == sorted(keys), gid
        assert any(s["open"] for s in sections), f"{gid} opens with every section folded"


def test_a_hidden_setting_and_the_switch_it_waits_for_share_a_page():
    page_of = {k: g[0] for g in GROUPS for k in g[4]}
    for child, parent in DEPENDS.items():
        if child in page_of:
            assert page_of.get(parent) == page_of[child], f"{child} waits for {parent}, which is on another page"


def test_pages_moved_to_the_tabs_never_wait_for_the_settings_tab():
    # a list page opened on House, Mind or Security draws through _editorOpen(); a check for the Settings tab
    # left in one of them leaves its sheet stuck on LOADING (motion lights in 1.4.2)
    js = PANEL.read_text()
    checks = [line.strip() for line in js.splitlines() if re.search(r'_view\s*[!=]==?\s*"settings"', line)]
    allowed = ("_editorOpen() {", 'if (this._view === "settings") {')
    assert all(any(a in c for a in allowed) for c in checks), checks


def test_no_two_elements_on_the_page_share_an_id():
    # two id="mbrain" (the Mind card and the learning card) left the learning card blank in 1.5.0's first draft
    js = PANEL.read_text()
    ids = re.findall(r'\bid="([A-Za-z][\w-]*)"', js)
    one_at_a_time = {"status", "rx"}  # in alternative templates (each sheet's bar, the reply's two endings): only one drawn
    dupes = sorted({i for i in ids if ids.count(i) > 1} - one_at_a_time)
    assert not dupes, dupes


def test_media_player_voice_is_visible_without_expanding_settings():
    voice = next(s for s in SECTIONS["voice"] if "tts_entity" in s["names"])
    assert voice["open"]
    assert "speakers" in voice["names"]


def test_voice_backup_dependencies_are_presentation_only():
    from custom_components.sentient.const import FIXED_SETTINGS
    from custom_components.sentient.websocket import _fine_tune

    expected = {
        "speech_hears_backup": "home_speech",
        "speech_speaks_backup": "home_speech",
        "speech_speaks_backup_voice": "home_speech",
        "instant_command_kinds": "local_commands",
        "voice_slow_seconds": "voice_run_health",
    }
    assert {name: DEPENDS[name] for name in expected} == expected
    assert not set(expected) & FIXED_SETTINGS
    assert not set(expected.values()) & FIXED_SETTINGS
    assert not {"speech_hears", "speech_speaks"} & DEPENDS.keys()
    sections = _fine_tune("voicebackup")["sections"]
    assert {"speech_hears", "speech_speaks", "home_speech"} <= set(sections[0]["names"])
    assert sections[0]["open"] and not sections[1]["open"]
    assert set(sections[1]["names"]) == {key for key in expected if key.startswith("speech_")}


def test_shared_routing_controls_have_two_editable_parents_on_their_own_page():
    from custom_components.sentient.const import FIXED_SETTINGS

    page_of = {k: g[0] for g in GROUPS for k in g[4]}
    shared = {"ai_routing_alternative", "ai_routing_primary_cost", "ai_routing_alternative_cost", "ai_routing_max_p95_ms"}
    assert set(DEPENDS_ANY) == shared and not shared & DEPENDS.keys()
    for child, parents in DEPENDS_ANY.items():
        assert parents == ["ai_routing_enabled", "hybrid_ai_routing"]
        assert not {child, *parents} & FIXED_SETTINGS
        assert {page_of[child], *(page_of[p] for p in parents)} == {"door"}
