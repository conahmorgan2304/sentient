"""Learning must preserve meaning, pinned facts and the user's latest changes."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.sentient.memory import MemoryStore
from custom_components.sentient.reflection import Reflection
from custom_components.sentient.curiosity import Curiosity
from custom_components.sentient.upkeep import Upkeep


@pytest.fixture
def memory(hass):
    store = MemoryStore(hass, 'learning-quality')
    store._save = Mock()
    return store


@pytest.mark.parametrize('a,b', [
    ('The kitchen ceiling light should stay on overnight', 'The kitchen ceiling light should not stay on overnight'),
    ('The kitchen ceiling light should stay on overnight', 'The kitchen ceiling light should stay off overnight'),
    ('The bedroom temperature should stay at 20 degrees at night', 'The bedroom temperature should stay at 21 degrees at night'),
    ('Alice always visits Bob at home on Sunday', 'Bob always visits Alice at home on Sunday'),
    ('The kitchen light stays on during the evening', 'The bedroom light stays on during the evening'),
])
def test_similar_but_different_facts_do_not_silently_overwrite(memory, a, b):
    first = memory.add(a, source='service')
    second = memory.add(b, source='reflection')
    assert first.id != second.id and first.text == a
    assert len(memory.items) == 2


def test_equivalent_wording_reuses_id_without_refreshing_age_or_pinned_content(memory, freezer):
    first = memory.add('The rabbits live in the hutch by the shed.', source='service')
    memory.pin(first.id)
    created = first.created
    freezer.tick(timedelta(days=2))
    repeated = memory.add('Rabbits live in a hutch by the shed!', source='reflection')
    assert repeated is first and repeated.text == 'The rabbits live in the hutch by the shed.'
    assert repeated.created == created and repeated.source == 'service' and repeated.pinned


def test_explicit_confirmation_upgrades_inferred_source(memory):
    inferred = memory.add('The bins go out on Thursday', source='reflection')
    assert memory.add('The bins go out on Thursday.', source='service') is inferred
    assert inferred.source == 'service'


def test_corrections_and_facts_keep_separate_categories(memory):
    memory.add('The big light means the ceiling light', category='fact')
    memory.add('The big light means the ceiling light', category='correction')
    assert len(memory.items) == 2
    assert {m.category for m in memory.items} == {'fact', 'correction'}


@pytest.mark.parametrize('text,query', [
    ('A fűtés esténként alacsonyabb', 'fűtés'), ('Спальня должна быть прохладной', 'Спальня'),
    ('المطبخ دافئ في المساء', 'المطبخ'), ('厨房晚上保持温暖', '厨房晚上保持温暖'),
    ('Lämpötila on matala illalla', 'Lämpötila'),
])
def test_memory_recall_handles_unicode_words(memory, text, query):
    item = memory.add(text)
    assert memory.search(query) == [item]


@pytest.mark.parametrize('query', ['', 'the', 'a', 'on', '!!!'])
def test_empty_or_stopword_forget_cannot_delete_an_unrelated_memory(memory, query):
    item = memory.add('The rabbits live by the shed')
    assert memory.forget(query) is None
    assert memory.get(item.id) is item


def test_full_store_evicts_only_unpinned_and_preserves_chronological_order(memory):
    with patch('custom_components.sentient.memory.MEMORY_MAX_ITEMS', 3):
        pinned = memory.add('Pinned fact', category='note')
        memory.pin(pinned.id)
        drop = memory.add('Disposable note', category='note')
        other = memory.add('Another fact')
        newest = memory.add('A newly learned fact')
    assert memory.items == [pinned, other, newest]
    assert memory.get(drop.id) is None


def test_all_pinned_store_refuses_new_fact_without_losing_anything(memory):
    with patch('custom_components.sentient.memory.MEMORY_MAX_ITEMS', 2):
        for text in ('Important one', 'Important two'):
            memory.pin(memory.add(text).id)
        before = memory.items
        with pytest.raises(ValueError, match='pinned'):
            memory.add('New item')
        assert memory.items == before


@pytest.fixture
def reflection(hass, memory):
    options = {}
    rt = SimpleNamespace(options=options, speech=SimpleNamespace(guest_mode=False, _privacy_generation=0, _guest_generation=0),
        memory=memory, watches=SimpleNamespace(spend=Mock(return_value=True)),
        curiosity=SimpleNamespace(wonder=Mock(return_value=True)), followyou=SimpleNamespace(keep=Mock()), timeline=Mock())
    obj = Reflection(hass, 'learning', options, lambda: rt)
    obj._material = Mock(return_value=(['A recorded household event'], []))
    obj._store.async_delay_save = Mock()
    return obj, rt


LEARNED = {'memories': ['The bins go out on Thursday'], 'thoughts': ['The gate needed attention yesterday.'],
           'question': 'Is the kitchen fan meant to run overnight?', 'lessons': ['The big light means the ceiling light.']}


@pytest.mark.parametrize('change', ['forgotten', 'settings', 'disabled', 'guest', 'guest_cycle', 'stopped'])
async def test_late_reflection_cannot_restore_invalidated_learning(reflection, change):
    obj, rt = reflection
    async def generate(*args):
        if change == 'forgotten': rt.speech._privacy_generation += 1
        if change == 'settings': rt.options = dict(rt.options)
        if change == 'disabled': rt.options['reflection'] = False
        if change == 'guest': rt.speech.guest_mode = True
        if change == 'guest_cycle': rt.speech._guest_generation += 1
        if change == 'stopped': obj.async_stop()
        return {'data': LEARNED}
    with patch('custom_components.sentient.reflection.async_generate', side_effect=generate):
        result = await obj.async_reflect()
    assert 'skipped' in result and not rt.memory.items
    assert obj.last is None and not obj._busy
    rt.curiosity.wonder.assert_not_called()
    rt.followyou.keep.assert_not_called()
    rt.timeline.add.assert_not_called()


@pytest.mark.parametrize('blocked', ['off', 'guest', 'stopped'])
async def test_disabled_reflection_does_no_ai_work(reflection, blocked):
    obj, rt = reflection
    if blocked == 'off': rt.options['reflection'] = False
    if blocked == 'guest': rt.speech.guest_mode = True
    if blocked == 'stopped': obj.async_stop()
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock()) as ai:
        assert 'skipped' in await obj.async_reflect()
    ai.assert_not_awaited()
    rt.watches.spend.assert_not_called()


async def test_concurrent_and_repeated_reflection_use_one_call(reflection):
    obj, rt = reflection
    entered, release = asyncio.Event(), asyncio.Event()
    async def generate(*args):
        entered.set()
        await release.wait()
        return {'data': LEARNED}
    with patch('custom_components.sentient.reflection.async_generate', side_effect=generate) as ai:
        task = asyncio.create_task(obj.async_reflect())
        await entered.wait()
        assert 'skipped' in await obj.async_reflect()
        release.set()
        await task
        result = await obj.async_reflect()
    ai.assert_awaited_once()
    rt.watches.spend.assert_called_once()
    assert result['note'] == 'already reflected on this material today'
    result['thoughts'].clear()
    assert obj.last['thoughts']  # callers cannot mutate the stored cached result


async def test_new_material_can_be_reflected_on_without_repeating_old_work(reflection):
    obj, _ = reflection
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': {}})) as ai:
        await obj.async_reflect()
        obj._material.return_value = (['A new recorded event'], [])
        await obj.async_reflect()
    assert ai.await_count == 2


async def test_failed_or_budget_blocked_reflection_can_recover(reflection):
    obj, rt = reflection
    rt.watches.spend.return_value = False
    assert 'skipped' in await obj.async_reflect()
    assert obj.last is None
    rt.watches.spend.return_value = True
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(side_effect=RuntimeError('offline'))):
        with pytest.raises(RuntimeError): await obj.async_reflect()
    assert not obj._busy
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': LEARNED})):
        assert (await obj.async_reflect())['memories']


@pytest.mark.parametrize('out', [None, [], 1, 'unstructured'])
async def test_bad_reflection_envelope_saves_nothing(reflection, out):
    obj, rt = reflection
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': out})):
        assert 'error' in await obj.async_reflect()
    assert not rt.memory.items and obj.last is None


async def test_reflection_rejects_nontext_items_and_private_lessons(reflection):
    obj, rt = reflection
    payload = {'memories': [23, None, {'text': 'invented'}, 'The bins go out Thursday'],
        'lessons': ['The bank account number is 1234', 7, 'The big light means the ceiling light'],
        'thoughts': [False, {}, 'One useful thought'], 'question': {'text': 'Do this'}}
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': payload})):
        result = await obj.async_reflect()
    assert result['memories'] == ['The bins go out Thursday']
    assert result['lessons'] == ['The big light means the ceiling light']
    assert result['thoughts'] == ['One useful thought'] and result['question'] is None
    assert len(rt.memory.items) == 2


@pytest.fixture
def tidy(hass, memory):
    # Keep the first seven unrelated; the last two form a new eligible pair
    # so the provider-await and stale-snapshot tests exercise the real AI path.
    for n in range(7): memory.add(f'Distinct fact number {n} about topic{n}')
    memory.add('The kitchen kettle is a silver electric model')
    memory.add('The kitchen kettle is an electric model with a fixed lid')
    rt = SimpleNamespace(memory=memory, options={}, speech=SimpleNamespace(guest_mode=False, _privacy_generation=0, _guest_generation=0), timeline=Mock())
    return Upkeep(hass, lambda: rt), rt


@pytest.mark.parametrize('change', ['edit', 'pin', 'add', 'delete', 'forget', 'settings', 'guest', 'guest_cycle', 'stopped'])
async def test_tidy_will_not_apply_a_stale_memory_snapshot(tidy, change):
    obj, rt = tidy
    ids = [m.id for m in rt.memory.items]
    after_change = []
    async def answer(*args):
        if change == 'edit': rt.memory.update(ids[0], 'An explicitly corrected fact')
        if change == 'pin': rt.memory.pin(ids[0])
        if change == 'add': rt.memory.add('A new fact from the person')
        if change == 'delete': rt.memory.forget(ids[0])
        if change == 'forget': rt.speech._privacy_generation += 1
        if change == 'settings': rt.options = dict(rt.options)
        if change == 'guest': rt.speech.guest_mode = True
        if change == 'guest_cycle': rt.speech._guest_generation += 1
        if change == 'stopped': obj.async_stop()
        after_change.extend(m.as_dict() for m in rt.memory.items)
        return {'remove': ids[0], 'merge': f'{ids[1]},{ids[2]} => Old model rewrite'}
    with patch.object(obj, '_ai', side_effect=answer):
        assert 'skipped' in await obj.async_tidy()
    assert [m.as_dict() for m in rt.memory.items] == after_change
    assert not obj._tidying
    rt.timeline.add.assert_not_called()


async def test_tidy_does_not_rewrite_pinned_fact_or_merge_an_id_with_itself(tidy):
    obj, rt = tidy
    first, second = rt.memory.items[:2]
    rt.memory.pin(first.id)
    with patch.object(obj, '_ai', new=AsyncMock(return_value={'merge': f'{first.id},{second.id} => Changed pinned content\n{second.id},{second.id} => Self rewrite'})):
        await obj.async_tidy()
    assert rt.memory.get(first.id) is first and first.text.startswith('Distinct fact')
    assert rt.memory.get(second.id) is second and second.text.startswith('Distinct fact')
    assert len(rt.memory.items) == 9


async def test_concurrent_tidy_does_not_double_spend(tidy):
    obj, _ = tidy
    entered, release = asyncio.Event(), asyncio.Event()
    async def answer(*args):
        entered.set()
        await release.wait()
        return {}
    with patch.object(obj, '_ai', side_effect=answer) as ai:
        task = asyncio.create_task(obj.async_tidy())
        await entered.wait()
        assert 'skipped' in await obj.async_tidy()
        release.set()
        await task
    ai.assert_awaited_once()


async def test_forgetting_clears_recent_derived_and_queued_material(hass):
    from tests.test_mind import _setup
    from custom_components.sentient.privacy import forget_recent
    entry = await _setup(hass)
    rt = entry.runtime_data
    old = (dt_util.utcnow() - timedelta(days=4)).isoformat()
    now = dt_util.utcnow().isoformat()
    rt.reflection._keep({'time': now, 'thoughts': ['A private thought'], 'lessons': ['A correction']})
    rt.curiosity.wonder('What is the kitchen fan for?', source='reflection')
    rt.curiosity.queue.append({'key': 'old', 'question': 'An older question', 'added': old})
    rt.curiosity.asked['recent'] = {'question': 'A recent question', 'time': now}
    rt.followyou.keep('A queued observation', source='thought')
    rt.followyou.queue.append({'id': 'old', 'text': 'Older message', 'kept': old})
    gone = forget_recent(rt)
    assert gone['reflection'] == 1 and rt.reflection.last is None
    assert rt.curiosity.listing() == {'wondering': ['An older question'], 'asked': []}
    assert [q['text'] for q in rt.followyou.queue] == ['Older message']
    assert gone['curiosity_records'] == 2 and gone['queued_messages'] == 1


@pytest.mark.parametrize('change', ['forget', 'dismiss', 'settings', 'stopped'])
async def test_late_curiosity_delivery_does_not_restore_forgotten_question(hass, change):
    options = {}
    speech = SimpleNamespace(_privacy_generation=0, _guest_generation=0)
    rt = SimpleNamespace(speech=speech, timeline=Mock())
    obj = Curiosity(hass, 'learning', options, lambda: rt)
    obj._save = Mock()
    obj.wonder('What is the kitchen fan for?')
    async def ask(*args, **kwargs):
        if change == 'forget':
            obj.queue.clear()
            speech._privacy_generation += 1
        if change == 'dismiss': obj.dismiss('kitchen')
        if change == 'settings': obj.options = dict(options)
        if change == 'stopped': obj.async_stop()
        return SimpleNamespace(spoken=True)
    speech.async_ask = ask
    result = await obj.async_ask(force=True)
    assert result['asked'] is None and not obj._busy
    assert all(row.get('dismissed') for row in obj.asked.values())
    rt.timeline.add.assert_not_called()


async def test_tidy_never_rewrites_unproved_pairs_even_when_model_asks_to_delete_the_keeper(tidy):
    obj, rt = tidy
    first, second = rt.memory.items[:2]
    with patch.object(obj, '_ai', new=AsyncMock(return_value={'merge': f'{first.id},{second.id} => Combined fact', 'remove': first.id})):
        await obj.async_tidy()
    assert rt.memory.get(first.id) is first and first.text.startswith("Distinct fact")
    assert rt.memory.get(second.id) is second and second.text.startswith("Distinct fact")
    # Uncorroborated distinct facts must not become a review suggestion either.
    assert rt.memory._pair(first, second) not in rt.memory.suggested


async def test_tidy_keeps_correction_category_separate_from_general_facts(tidy):
    obj, rt = tidy
    first = rt.memory.items[0]
    lesson = rt.memory.add('A learned correction', 'correction')
    with patch.object(obj, '_ai', new=AsyncMock(return_value={'merge': f'{first.id},{lesson.id} => Mixed lesson'})):
        await obj.async_tidy()
    assert rt.memory.get(lesson.id).category == 'correction'
    assert first.text.startswith('Distinct fact')


async def test_reflection_rechecks_material_when_important_settings_change(reflection):
    obj, rt = reflection
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': {}})) as ai:
        await obj.async_reflect()
        rt.options['house_rules'] = 'A newly configured house rule'
        await obj.async_reflect()
    assert ai.await_count == 2


async def test_reflection_does_not_report_known_items_as_new_learning(reflection):
    obj, rt = reflection
    rt.memory.add(LEARNED['memories'][0], source='service')
    rt.memory.add(LEARNED['lessons'][0], 'correction', source='service')
    with patch('custom_components.sentient.reflection.async_generate', new=AsyncMock(return_value={'data': LEARNED})):
        result = await obj.async_reflect()
    assert not result['memories'] and not result['lessons']
    assert len(rt.memory.items) == 2


def test_reflection_material_includes_latest_correction(hass):
    now = dt_util.utcnow().isoformat()
    rt = SimpleNamespace(timeline=SimpleNamespace(since=lambda *args: []),
        conversations=SimpleNamespace(recent=lambda **kwargs: [{'start': now, 'turns': [
            {'who': 'them', 'text': f'Earlier turn {i}'} for i in range(10)] + [
            {'who': 'them', 'text': 'No, I meant the bedroom lamp.'}, {'who': 'me', 'text': 'Understood.'}]}]))
    obj = Reflection(hass, 'last-turns', {}, lambda: rt)
    _, talk = obj._material(rt)
    assert 'No, I meant the bedroom lamp.' in talk[0]
    assert 'Earlier turn 0' not in talk[0]


async def test_tidy_orders_actual_instants_across_daylight_saving_change(tidy):
    obj, rt = tidy
    earlier, later = rt.memory.items[:2]
    earlier.created = '2026-10-25T01:50:00+01:00'
    later.created = '2026-10-25T01:10:00+00:00'
    with patch.object(obj, '_ai', new=AsyncMock(return_value={})) as ai:
        await obj.async_tidy()
    listing = ai.call_args.args[1]
    assert listing.index(earlier.id) < listing.index(later.id)


def test_reflection_folds_up_motion_light_noise(hass):
    now = dt_util.utcnow()
    items = [{'time': (now - timedelta(minutes=m)).isoformat(), 'kind': 'light', 'text': 'Hallway light: on with motion'} for m in range(1, 60)]
    items += [{'time': now.isoformat(), 'kind': 'noticed', 'text': 'Kettle', 'detail': "noticed, decided it wasn't worth saying"},
              {'time': now.isoformat(), 'kind': 'visitor', 'text': 'Someone at the door'}]
    rt = SimpleNamespace(timeline=SimpleNamespace(since=lambda *args: list(reversed(items))),
                         conversations=SimpleNamespace(recent=lambda **kwargs: []))
    log, _ = Reflection(hass, 'fold', {}, lambda: rt)._material(rt)
    assert sum('Hallway light' in line for line in log) == 1 and '59 times' in next(l for l in log if 'Hallway' in l)
    assert not any('Kettle' in line for line in log) and any('door' in line for line in log)


def test_generic_recall_omits_expired_and_ambiguous_forget_is_safe(memory):
    expired = memory.add('The gate work was booked')
    expired.expires = '2020-01-01'
    expired.hits = 20
    kitchen = memory.add('The kitchen lamp is called Little Light')
    lounge = memory.add('The lounge lamp is called Big Light')
    assert expired not in memory.search('what', count_hits=False)
    assert memory.forget('lamp') is None
    assert memory.get(kitchen.id) is kitchen
    assert memory.get(lounge.id) is lounge
    assert memory.forget('The kitchen lamp is called Little Light.') is kitchen


async def test_memory_recall_distinguishes_explicit_wording_inference_and_edits(hass, memory):
    from homeassistant.helpers import llm
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.llm_api import RecallTool, RememberTool

    rt = SimpleNamespace(memory=memory)
    ctx = llm.LLMContext(platform="voice", context=None, language="en", assistant=None, device_id=None)
    memory.add("Garden lights are usually off", source="reflection")
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt):
        token = current_request.set("Remember that the porch light is called Lantern.")
        try:
            added = await RememberTool().async_call(hass, llm.ToolInput(
                tool_name="sentient_remember", tool_args={"text": "The porch light is called Lantern"}), ctx)
        finally:
            current_request.reset(token)
        query = llm.ToolInput(tool_name="sentient_recall", tool_args={"query": "lights"})
        rows = (await RecallTool().async_call(hass, query, ctx))["memories"]
        assert {r["basis"] for r in rows} == {"explicitly asked to remember this wording", "inferred in reflection"}
        assert all(r["first_saved_at"] for r in rows)
        memory.update(added["id"], "The porch light is called Wall Lamp")
        rows = (await RecallTool().async_call(hass, query, ctx))["memories"]
        assert any(r["basis"] == "memory was edited after it was first saved" for r in rows)


async def test_memory_upkeep_puts_right_what_was_said_to_be_out_of_date(reflection, freezer):
    obj, rt = reflection
    rt.options['memory_upkeep'] = True
    said = rt.memory.add('The window cleaner comes on Tuesdays', source='conversation')
    pinned = rt.memory.add('The boiler service is in March', source='conversation')
    pinned.pinned = True
    guess = rt.memory.add('The landing light is left on for the cat at night', source='reflection')
    freezer.tick(timedelta(days=2))
    seen = {}

    async def generate(hass, data):
        seen['data'] = data
        return {'data': {'outdated': [f'[{said.id}]: The window cleaner comes on Wednesdays now',
                                      f'[{pinned.id}]: The boiler service is in April', '[zzzzzzzz]: nonsense']}}
    with patch('custom_components.sentient.reflection.async_generate', side_effect=generate):
        result = await obj.async_reflect()
    assert f'[{said.id}] The window cleaner comes on Tuesdays' in seen['data']['instructions']
    assert f'[{pinned.id}]' not in seen['data']['instructions']  # confirmed: never offered for fixing
    assert 'outdated' in seen['data']['structure']
    assert rt.memory.get(said.id).text == 'The window cleaner comes on Wednesdays now'
    assert rt.memory.get(said.id).basis == 'guess'  # a fix is worked out, not told
    assert rt.memory.get(pinned.id).text == 'The boiler service is in March'
    assert result['fixed'] == ['The window cleaner comes on Tuesdays → The window cleaner comes on Wednesdays now']
    question = rt.curiosity.wonder.call_args.args[0]
    assert question == 'I worked out that the window cleaner comes on Wednesdays now — is that right?'  # the fix is checked first
    assert result['checking'] == question


async def test_without_upkeep_nothing_is_corrected(reflection):
    obj, rt = reflection
    said = rt.memory.add('The window cleaner comes on Tuesdays', source='conversation')
    seen = {}

    async def generate(hass, data):
        seen['data'] = data
        return {'data': {'outdated': [f'[{said.id}]: changed']}}
    with patch('custom_components.sentient.reflection.async_generate', side_effect=generate):
        await obj.async_reflect()
    assert 'outdated' not in seen['data']['structure'] and f'[{said.id}]' not in seen['data']['instructions']
    assert rt.memory.get(said.id).text == 'The window cleaner comes on Tuesdays'


async def test_overdue_reflection_after_real_reload_runs_once_and_records_before_dispatch(hass, freezer):
    from tests.test_brain import _setup
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-30T04:24:00+00:00")
    entry = await _setup(hass, reflection=True, reflection_time="04:30:00",
                         quiet_start="21:00:00", quiet_end="08:00:00")
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.move_to("2026-12-30T04:31:05+00:00")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    obj = entry.runtime_data.reflection

    async def service(*args):
        # Read from the real atomic store before any provider dispatch.
        assert await obj._schedule_store.async_load() == {"day": "2026-12-30"}
        return {"data": {}}

    with patch.object(obj, "_material", return_value=(["Yesterday's recorded event"], [])), \
            patch("custom_components.sentient.reflection.async_generate", AsyncMock(side_effect=service)) as ai:
        obj._tick(dt_util.now())
        obj._tick(dt_util.now())
        await obj._scheduled_task
        assert obj.last is not None
        ai.assert_awaited_once()
        assert await hass.config_entries.async_unload(entry.entry_id)
        freezer.move_to("2026-12-30T04:32:05+00:00")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        restored = entry.runtime_data.reflection
        # Even if the successful result was not persisted (or was forgotten),
        # the actual scheduled attempt is already committed.
        restored.last = None
        restored._tick(dt_util.now())
        assert restored._scheduled_task is None
        ai.assert_awaited_once()


@pytest.mark.parametrize("failure", ["provider_error", "interrupted", "privacy_during_marker"])
async def test_reflection_schedule_does_not_replay_failed_or_interrupted_attempt_after_reload(hass, freezer, failure):
    from tests.test_brain import _setup
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-30T04:30:05+00:00")
    entry = await _setup(hass, reflection=True, reflection_time="04:30:00",
                         quiet_start="21:00:00", quiet_end="08:00:00")
    rt = entry.runtime_data
    obj = rt.reflection
    dispatched = asyncio.Event()

    async def service(*args):
        assert await obj._schedule_store.async_load() == {"day": "2026-12-30"}
        dispatched.set()
        if failure == "provider_error":
            raise RuntimeError("provider down")
        await asyncio.Future()

    actual_save = obj._schedule_store.async_save

    async def save(data):
        await actual_save(data)
        if failure == "privacy_during_marker":
            rt.speech._privacy_generation += 1

    with patch.object(obj, "_material", return_value=(["Yesterday's recorded event"], [])), \
            patch.object(obj._schedule_store, "async_save", side_effect=save), \
            patch("custom_components.sentient.reflection.async_generate", AsyncMock(side_effect=service)) as ai:
        obj._tick(dt_util.now())
        task = obj._scheduled_task
        if failure == "interrupted":
            await asyncio.wait_for(dispatched.wait(), 3)
            obj.async_stop()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await task
        assert obj.last is None
        expected = int(failure != "privacy_during_marker")
        assert ai.await_count == expected
        assert await hass.config_entries.async_unload(entry.entry_id)
        freezer.move_to("2026-12-30T04:32:05+00:00")
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        restored = entry.runtime_data.reflection
        restored._tick(dt_util.now())
        assert restored._scheduled_task is None
        assert ai.await_count == expected


@pytest.mark.parametrize("when,setting,quiet_start,quiet_end,eligible", [
    ("2026-12-30T04:29:59+00:00", True, "21:00:00", "08:00:00", False),
    ("2026-12-30T04:30:05+00:00", True, "21:00:00", "08:00:00", True),
    ("2026-12-30T04:45:05+00:00", True, "21:00:00", "08:00:00", True),
    ("2026-12-30T05:00:00+00:00", True, "21:00:00", "08:00:00", True),
    ("2026-12-30T05:00:05+00:00", True, "21:00:00", "08:00:00", False),
    ("2026-12-30T04:45:05+00:00", False, "21:00:00", "08:00:00", False),
    ("2026-12-30T04:45:05+00:00", None, "21:00:00", "08:00:00", False),
    ("2026-12-30T04:45:05+00:00", True, "21:00:00", "04:40:00", False),
    ("2026-12-30T04:45:05+00:00", True, "04:40:00", "08:00:00", False),
    ("2026-12-30T04:45:05+00:00", True, "00:00:00", "00:00:00", False),
    # Keep the original minute for an explicitly configured non-quiet time.
    ("2026-12-30T04:30:05+00:00", True, "05:00:00", "06:00:00", True),
])
async def test_reflection_catchup_uses_same_day_explicit_quiet_window(hass, reflection, freezer,
                                                              when, setting, quiet_start, quiet_end, eligible):
    await hass.config.async_set_time_zone("Europe/London")
    obj, rt = reflection
    if setting is not None:
        rt.options["reflection"] = setting
    rt.options.update(reflection_time="04:30:00", quiet_start=quiet_start, quiet_end=quiet_end)
    obj._schedule_ready = True
    freezer.move_to(when)
    assert (obj._due(dt_util.now()) is not None) is eligible


async def test_reflection_marker_blocks_repeated_dst_hour_and_backward_clock(hass, reflection, freezer):
    from datetime import date
    await hass.config.async_set_time_zone("Europe/London")
    obj, rt = reflection
    rt.options.update(reflection=True, reflection_time="01:30:00", quiet_start="21:00:00", quiet_end="08:00:00")
    obj._schedule_ready = True
    freezer.move_to("2026-10-25T00:30:05+00:00")  # first 01:30 BST
    assert obj._due(dt_util.now()) == date(2026, 10, 25)
    obj._scheduled_day = date(2026, 10, 25)
    freezer.move_to("2026-10-25T01:30:05+00:00")  # second 01:30 GMT
    assert obj._due(dt_util.now()) is None
    freezer.move_to("2026-10-24T00:30:05+00:00")  # wall clock moved back a day
    assert obj._due(dt_util.now()) is None
    freezer.move_to("2026-10-26T01:30:05+00:00")
    assert obj._due(dt_util.now()) == date(2026, 10, 26)


async def test_scheduled_reflection_defers_for_voice_guest_and_resource_headroom(hass, freezer):
    from tests.test_brain import _setup
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-30T04:31:05+00:00")
    entry = await _setup(hass, reflection=True, reflection_time="04:30:00",
                         quiet_start="21:00:00", quiet_end="08:00:00")
    rt = entry.runtime_data
    obj = rt.reflection
    with patch.object(obj, "_material", return_value=(["Yesterday's recorded event"], [])), \
            patch("custom_components.sentient.reflection.async_generate", AsyncMock(return_value={"data": {}})) as ai, \
            patch("custom_components.sentient.background_trial.resources_ready", return_value=False) as resources:
        obj._tick(dt_util.now())
        assert obj._scheduled_task is None
        resources.return_value = True
        with rt.ai.foreground_turn():
            obj._tick(dt_util.now())
            assert obj._scheduled_task is None
        rt.speech.guest_mode = True
        obj._tick(dt_util.now())
        assert obj._scheduled_task is None
        rt.speech.guest_mode = False
        ai.assert_not_awaited()
        assert await obj._schedule_store.async_load() is None
        obj._tick(dt_util.now())
        await obj._scheduled_task
        ai.assert_awaited_once()


@pytest.mark.parametrize("failure", ["load", "write"])
async def test_uncertain_reflection_marker_blocks_schedule_not_manual_work(hass, freezer, failure):
    from tests.test_brain import _setup
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-30T04:31:05+00:00")
    entry = await _setup(hass, reflection=True, reflection_time="04:30:00",
                         quiet_start="21:00:00", quiet_end="08:00:00")
    obj = entry.runtime_data.reflection
    with patch.object(obj, "_material", return_value=(["Yesterday's recorded event"], [])), \
            patch("custom_components.sentient.reflection.async_generate", AsyncMock(return_value={"data": {}})) as ai:
        if failure == "load":
            with patch.object(obj._schedule_store, "async_load", side_effect=OSError("unreadable")):
                await obj._load_schedule()
            obj._tick(dt_util.now())
            assert obj._scheduled_task is None
        else:
            with patch.object(obj._schedule_store, "async_save", side_effect=OSError("disk full")):
                obj._tick(dt_util.now())
                await obj._scheduled_task
        assert not obj._schedule_ready
        ai.assert_not_awaited()
        freezer.move_to("2026-12-30T04:32:05+00:00")
        obj._tick(dt_util.now())
        ai.assert_not_awaited()
        assert obj.last is None
        await obj.async_reflect()
        ai.assert_awaited_once()


async def test_catchup_quiet_end_during_marker_write_prevents_dispatch(hass, freezer):
    from tests.test_brain import _setup
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-30T04:31:05+00:00")
    entry = await _setup(hass, reflection=True, reflection_time="04:30:00",
                         quiet_start="21:00:00", quiet_end="04:32:00")
    obj = entry.runtime_data.reflection
    actual_save = obj._schedule_store.async_save

    async def save(data):
        await actual_save(data)
        freezer.move_to("2026-12-30T04:32:05+00:00")

    with patch.object(obj._schedule_store, "async_save", side_effect=save), \
            patch.object(obj, "_material", return_value=(["Yesterday's recorded event"], [])), \
            patch("custom_components.sentient.reflection.async_generate", AsyncMock(return_value={"data": {}})) as ai:
        obj._tick(dt_util.now())
        await obj._scheduled_task
        ai.assert_not_awaited()
    assert obj.last is None
    assert await obj._schedule_store.async_load() == {"day": "2026-12-30"}


async def test_reflection_does_not_catch_up_yesterday_after_midnight(hass, reflection, freezer):
    await hass.config.async_set_time_zone("Europe/London")
    obj, rt = reflection
    rt.options.update(reflection=True, reflection_time="23:55:00", quiet_start="21:00:00", quiet_end="08:00:00")
    obj._schedule_ready = True
    freezer.move_to("2026-12-30T00:05:00+00:00")
    assert obj._due(dt_util.now()) is None


@pytest.mark.parametrize("smart", ["ai_task.local", "ai_task.smart"])
async def test_reflection_trial_never_compares_an_explicit_provider_to_itself(hass, freezer, smart):
    from tests.test_background_trial import options
    from tests.test_brain import _setup
    from homeassistant.core import SupportsResponse

    entry = await _setup(hass, **options(smart_ai_task=smart))
    rt = entry.runtime_data
    for provider in ("ai_task.main", "ai_task.local", "ai_task.smart"):
        hass.states.async_set(provider, "idle")
    calls = []

    async def generate(call):
        calls.append((call.data["task_name"], call.data["entity_id"]))
        return {"data": {}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    with patch.object(rt.reflection, "_material", return_value=(["Yesterday a light turned on"], [])):
        result = await rt.reflection.async_reflect()
        await hass.async_block_till_done(wait_background_tasks=True)
    trial = rt.ai.background_trial
    assert calls[0] == ("Sentient: overnight reflection", smart)
    assert "skipped" not in result and "error" not in result
    assert rt.ai.counts["overnight"] == 1
    status = trial.report()
    row = next(row for row in status["readiness"] if row["job"] == "overnight reflection")
    if smart == "ai_task.local":
        assert len(calls) == rt.ai.service_attempts == 1
        assert trial.skips["same_provider"] == 1
        assert not status["jobs"] and status["attempts_today"] == 0 and row["reason"] == "same_provider"
    else:
        assert calls[1:] == [("Sentient: background trial overnight reflection", "ai_task.local")]
        assert rt.ai.service_attempts == 2 and status["attempts_today"] == 1 and row["samples"] == 1
    assert not row["eligible_to_serve"] and not status["serving"]


async def test_tidy_rechecks_scope_after_local_preflight(tidy):
    from custom_components.sentient.upkeep import tidy_needs_model

    obj, rt = tidy
    original = obj.hass.async_add_executor_job
    async def work(function, *args):
        result = await original(function, *args)
        if function is tidy_needs_model:
            rt.speech._privacy_generation += 1
        return result

    with patch.object(obj.hass, "async_add_executor_job", side_effect=work), patch.object(obj, "_ai", new=AsyncMock()) as ai:
        result = await obj.async_tidy()
    assert "skipped" in result
    ai.assert_not_awaited()
    assert not rt.memory.suggested
    rt.timeline.add.assert_not_called()
