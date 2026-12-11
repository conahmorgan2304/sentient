"""Synthetic native Google-style power receipt through the registered Assist intent stage."""
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.components.assist_pipeline.pipeline import (
    Pipeline, PipelineEventType, PipelineInput, PipelineRun, PipelineStage,
)
from homeassistant.components.conversation.chat_log import (
    AssistantContent, ToolResultContent, current_chat_log,
)
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session, entity_registry, intent, llm

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.conversation import BackedUpAgent
from tests.test_guarded_command_reply import LAMP, SWITCH, assist, power  # noqa: F401

NAME = "Testowy sufit"
TYPO = "wlacz testowy fufit"
EXACT = "wlacz testowy sufit"
UNCERTAIN = "Nie mogę potwierdzić wykonania całego polecenia."
REPORTED = "Home Assistant zgłasza, że urządzenie Testowy sufit jest włączone."


@pytest.fixture
async def native_light(hass, assist, hass_admin_user):
    """Actual HA intent, service and chat log; only Google output is scripted."""
    _, _, calls, behaviour, expose, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=False)
    hass.states.async_remove(LAMP)
    registry = entity_registry.async_get(hass)
    entry_light = registry.async_get_or_create("light", "test", "receipt-lamp", suggested_object_id="desk_lamp")
    assert entry_light.entity_id == LAMP
    expose(LAMP, NAME)

    # Native intent dispatch goes via homeassistant.turn_on with a list of
    # entity IDs. Unlike the guarded-control fixture, accept that real shape.
    async def change(call):
        calls.append(call)
        targets = call.data["entity_id"]
        for eid in [targets] if isinstance(targets, str) else targets:
            report = behaviour.get(eid, behaviour["default"])
            if report == "failed":
                raise HomeAssistantError("Synthetic dispatch failure")
            if report == "report":
                state = hass.states.get(eid)
                hass.states.async_set(eid, "on" if call.service == "turn_on" else "off",
                                      state.attributes, context=call.context)

    hass.services.async_register("light", "turn_on", change)
    hass.services.async_register("light", "turn_off", change)
    entry, = hass.config_entries.async_loaded_entries(DOMAIN)
    aid = entity_registry.async_get(hass).async_get_entity_id("conversation", DOMAIN, f"{entry.entry_id}_voice")
    language = "pl"

    async def run(asked=TYPO, *, alter=None, after_tool=None, context=None,
                  args=None, twice=False, missing_receipt=False, lookalike=False,
                  failure="error", satellite=None, device=None, power="on"):
        intent_name = "HassTurnOn" if power == "on" else "HassTurnOff"
        name = f"intent__{intent_name}"
        receipts = []
        after_tool_completed = False
        original = ToolResultContent.as_dict

        def serialise(result):
            content = original(result)
            # HA 2026.2's pinned harness predates the documented 2026.12
            # result envelope. Keep the executed intent's real payload.
            if "result" not in content:
                payload = content["tool_result"]
                data = payload.get("data", {})
                if data.get("targets") == []:
                    payload = {**payload, "data": {k: v for k, v in data.items() if k != "targets"}}
                content.update(tool_result=payload, result={"data": payload, "error": bool(payload.get("error"))})
            if alter:
                content = alter(content)
            receipts.append(content)
            return content

        async def provider(agent, request):
            nonlocal after_tool_completed
            log = current_chat_log.get()
            ctx = request.as_llm_context("google_generative_ai_conversation")
            api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, ctx)
            handler = next(h for h in intent.async_get(hass) if h.intent_type == intent_name)
            tool = llm.NamespacedTool("intent", llm.IntentTool(intent_name, handler))
            assert tool.name == name
            if lookalike:
                from unittest.mock import Mock
                tool = Mock(spec=llm.Tool, async_call=AsyncMock(side_effect=tool.async_call))
                tool.name = name
            api.tools = [tool]
            log.llm_api = api
            tool_args = {"name": NAME} if args is None else args
            if missing_receipt:
                # This is genuinely repairable, but the action must not replay.
                log.async_add_assistant_content_without_tools(AssistantContent(agent_id=agent))
                # A real service call without a matching tool completion.
                await hass.services.async_call("light", "turn_on", {"entity_id": LAMP},
                                               blocking=True, context=request.context)
            else:
                inputs = [llm.ToolInput(name, tool_args) for _ in range(2 if twice else 1)]
                async for _ in log.async_add_assistant_content(AssistantContent(agent_id=agent, tool_calls=inputs)):
                    pass
            await hass.async_block_till_done()
            if after_tool:
                await after_tool(request)
            after_tool_completed = True
            if failure == "exception":
                raise HomeAssistantError("Synthetic Google failure after tool execution")
            reply = intent.IntentResponse(language=language)
            if failure == "empty_parts":
                raise ValueError("content parts are required")
            reply.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, "Synthetic Google reply error")
            return conversation.ConversationResult(response=reply)

        events = []
        pipeline = Pipeline(conversation_engine=aid, conversation_language=language, language=language,
                            name="Synthetic typed Assist", stt_engine=None, stt_language=None,
                            tts_engine=None, tts_language=None, tts_voice=None, wake_word_entity=None, wake_word_id=None)
        run_ctx = context or Context(user_id=hass_admin_user.id)
        run = PipelineRun(hass, run_ctx, pipeline, PipelineStage.INTENT, PipelineStage.INTENT, events.append)
        with (patch.object(ToolResultContent, "as_dict", serialise),
              patch.object(BackedUpAgent, "_converse", side_effect=provider) as converse):
            with chat_session.async_get_chat_session(hass, None) as session:
                incoming = PipelineInput(run=run, session=session, intent_input=asked,
                                         device_id=device, satellite_id=satellite)
                await incoming.validate()
                await incoming.execute()
        assert not [event.data for event in events if event.type == PipelineEventType.ERROR]
        result, = [event.data["intent_output"] for event in events if event.type == PipelineEventType.INTENT_END]
        converse.assert_awaited_once()
        assert after_tool_completed  # the scripted error, not a fixture exception
        return result, receipts

    return run, calls, behaviour, rt, expose


@pytest.mark.parametrize(("asked", "expected", "status"), [
    (EXACT, f"Zrobione: {NAME}.", "action_done"),
    (TYPO, REPORTED, "error"),
])
async def test_polish_native_receipt_with_verified_report(hass, native_light, asked, expected, status):
    run, calls, _, _, _ = native_light
    result, receipts = await run(asked)
    assert len(calls) == 1 and calls[0].data["entity_id"] == [LAMP]
    assert receipts[0]["tool_name"] == "intent__HassTurnOn"
    assert receipts[0]["result"] == {"error": False, "data": {
        "speech": {}, "response_type": "action_done",
        "data": {"success": [{"name": NAME, "type": "entity", "id": LAMP}], "failed": []},
    }}
    assert hass.states.get(LAMP).state == "on"
    assert result["response"]["speech"]["plain"]["speech"] == expected
    assert result["response"]["response_type"] == status and not result["continue_conversation"]


def assert_uncertain(result):
    assert result["response"]["speech"]["plain"]["speech"] == UNCERTAIN
    assert result["response"]["response_type"] == "error"
    assert not result["continue_conversation"]


@pytest.mark.parametrize("problem", [
    "partial", "multiple", "error", "missing", "other_target", "area",
    "wrong_call", "missing_error", "contradictory", "targets",
])
async def test_native_receipt_must_be_exactly_one_matching_success(native_light, problem):
    run, calls, _, _, _ = native_light

    def alter(content):
        modified = deepcopy(content)
        envelope = modified["result"]
        data = envelope["data"]["data"]
        if problem == "partial":
            data["failed"].append({"name": "Other", "id": "light.other", "type": "entity"})
        elif problem == "multiple":
            data["success"].append({"name": "Other", "id": "light.other", "type": "entity"})
        elif problem == "error":
            envelope["error"] = True
        elif problem == "missing":
            data.pop("success")
        elif problem == "other_target":
            data["success"][0]["id"] = "light.other"
        elif problem == "area":
            data["success"][0]["type"] = "area"
        elif problem == "wrong_call":
            modified["tool_call_id"] = "unmatched"
        elif problem == "missing_error":
            envelope.pop("error")
        elif problem == "targets":
            data["targets"] = [{"name": "Other", "id": "light.other", "type": "entity"}]
        if problem != "contradictory":
            modified["tool_result"] = envelope["data"]
        else:
            modified["tool_result"] = {"error": "Synthetic error"}
        return modified

    result, _ = await run(alter=alter)
    assert len(calls) == 1
    assert_uncertain(result)


@pytest.mark.parametrize("problem", ["missing_receipt", "lookalike", "two_tools", "extra_dispatch", "mixed_service"])
async def test_native_light_does_not_replay_or_confuse_other_actions(hass, native_light, problem):
    run, calls, behaviour, _, _ = native_light

    async def repeat(request):
        if problem == "extra_dispatch":
            await hass.services.async_call("light", "turn_on", {"entity_id": LAMP}, blocking=True, context=request.context)
        elif problem == "mixed_service":
            await hass.services.async_call("switch", "turn_on", {"entity_id": SWITCH}, blocking=True, context=request.context)

    if problem == "missing_receipt":
        behaviour["default"] = "silent"
    result, _ = await run(after_tool=repeat, missing_receipt=problem == "missing_receipt",
                          lookalike=problem == "lookalike", twice=problem == "two_tools",
                          failure="empty_parts")
    assert len(calls) == (2 if problem in ("two_tools", "extra_dispatch", "mixed_service") else 1)
    assert_uncertain(result)


@pytest.mark.parametrize("problem", ["silent", "unchanged", "missing", "unlinked", "overwritten", "group", "assumed", "unavailable", "unknown"])
async def test_native_light_requires_current_linked_state(hass, native_light, problem):
    run, calls, behaviour, _, _ = native_light
    if problem in ("silent", "unlinked"):
        behaviour["default"] = "silent"
    if problem == "unchanged":
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    elif problem in ("unavailable", "unknown"):
        hass.states.async_set(LAMP, problem, {"friendly_name": NAME})

    async def after(_request):
        if problem == "missing":
            hass.states.async_remove(LAMP)
        elif problem == "unlinked":
            hass.states.async_set(LAMP, "on", {"friendly_name": NAME}, context=Context())
        elif problem == "overwritten":
            hass.states.async_set(LAMP, "off", {"friendly_name": NAME})
            hass.states.async_set(LAMP, "on", {"friendly_name": NAME})

    if problem in ("group", "assumed"):
        hass.states.async_set(LAMP, "off", {"friendly_name": NAME,
                              **({"entity_id": ["light.other"]} if problem == "group" else {"assumed_state": True})})
    result, _ = await run(after_tool=after)
    assert len(calls) == 1
    assert_uncertain(result)


@pytest.mark.parametrize("restriction", ["unexposed", "never_touch", "guest", "privacy_epoch",
                                        "read_only", "signed_out", "revoked_control", "revoked_read",
                                        "private_area"])
async def test_native_light_permission_and_privacy_are_rechecked(
    hass, native_light, hass_read_only_user, monkeypatch, restriction,
):
    from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
    from homeassistant.helpers import area_registry
    from unittest.mock import Mock

    run, calls, _, rt, _ = native_light
    context = (Context(user_id=hass_read_only_user.id) if restriction == "read_only"
               else Context() if restriction == "signed_out" else None)

    async def restrict(request):
        if restriction == "unexposed":
            async_expose_entity(hass, "conversation", LAMP, False)
        elif restriction == "never_touch":
            rt.options["never_entities"] = [LAMP]
        elif restriction == "guest":
            rt.speech.guest_mode = True
        elif restriction == "privacy_epoch":
            rt.speech._privacy_generation += 1
        elif restriction in ("revoked_control", "revoked_read"):
            # Permission changes after dispatch, before the local report.
            user = await hass.auth.async_get_user(request.context.user_id)
            policy = POLICY_CONTROL if restriction == "revoked_control" else POLICY_READ
            monkeypatch.setattr(type(user.permissions), "check_entity", lambda self, eid, pol: pol != policy)
        elif restriction == "private_area":
            area = area_registry.async_get(hass).async_create("Private room")
            registry = entity_registry.async_get(hass)
            registry.async_update_entity(LAMP, area_id=area.id)
            monkeypatch.setattr(rt.profiles, "for_area", Mock(return_value={"private": True}))

    result, _ = await run(after_tool=restrict, context=context)
    assert len(calls) <= 1
    assert_uncertain(result)


@pytest.mark.parametrize("problem", ["unrelated", "near_collision", "hidden_exact", "exposed_exact", "area", "multiple", "future"])
async def test_native_light_does_not_guess_the_intended_target(hass, native_light, problem):
    from homeassistant.helpers import area_registry

    run, calls, _, _, expose = native_light
    asked = {
        "unrelated": "wlacz ogrodowa lampa",
        "multiple": TYPO + " i druga lampa",
        "future": TYPO + " jutro",
    }.get(problem, TYPO)
    if problem == "near_collision":
        hass.states.async_set("light.other", "off", {"friendly_name": "Testowy kufit"})
    elif problem == "hidden_exact":
        hass.states.async_set("light.other", "off", {"friendly_name": "Testowy fufit"})
    elif problem == "exposed_exact":
        expose("light.other", "Testowy fufit")
    elif problem == "area":
        area_registry.async_get(hass).async_create("Testowy fufit")
    result, _ = await run(asked)
    assert len(calls) == 1
    assert_uncertain(result)


@pytest.mark.parametrize("error", ["exception", "empty_parts"])
async def test_provider_failure_after_native_light_does_not_retry(native_light, error):
    run, calls, _, _, _ = native_light
    result, _ = await run(failure=error)
    assert len(calls) == 1 and result["response"]["response_type"] == "error"
    assert result["response"]["speech"]["plain"]["speech"] == REPORTED
    assert not result["continue_conversation"]


async def test_legacy_receipt_can_report_verified_light_off(hass, native_light):
    run, calls, _, _, _ = native_light
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})

    def legacy(content):
        return {k: v for k, v in content.items() if k != "result"}

    result, receipts = await run("wylacz testowy fufit", power="off", alter=legacy)
    assert len(calls) == 1 and calls[0].service == "turn_off"
    assert "result" not in receipts[0]
    assert hass.states.get(LAMP).state == "off"
    assert result["response"]["response_type"] == "error"
    assert not result["continue_conversation"]
    assert result["response"]["speech"]["plain"]["speech"] == (
        "Home Assistant zgłasza, że urządzenie Testowy sufit jest wyłączone."
    )


async def test_quiet_option_never_hides_uncertain_target(native_light):
    run, calls, _, rt, _ = native_light
    rt.options["quiet_verified_power"] = True
    result, _ = await run()
    assert len(calls) == 1
    assert result["response"]["response_type"] == "error"
    assert result["response"]["speech"]["plain"]["speech"] == REPORTED
    assert not result["continue_conversation"]


async def test_typo_does_not_confirm_an_existing_guarded_switch_proposal(hass, assist):
    # The normal guarded Assist path, with no mocked native execution.
    turn, _, calls, _, _, rt = assist
    assert rt.options["guarded_control"]
    speech, listen, cid = await turn("Turn on the Test Switch", [power(SWITCH)], "Done.")
    assert speech.startswith("Shall I turn on Test Switch") and listen and not calls
    # A new unrelated command is never a confirmation of the switch action.
    await turn(TYPO, "Nie wiem, które światło.", cid=cid, language="pl")
    assert not calls and hass.states.get(SWITCH).state == "off"


async def test_computed_registry_alias_can_make_typo_ambiguous(hass, native_light, monkeypatch):
    # HA 2026.12 exposes computed-name aliases through this resolver; the
    # pinned harness has only plain alias strings. A hidden registry entry
    # without a current state still counts as a competing name.
    run, calls, _, _, _ = native_light
    registry = entity_registry.async_get(hass)
    other = registry.async_get_or_create("light", "test", "other-lamp", suggested_object_id="other_lamp")
    monkeypatch.setattr(entity_registry, "async_get_entity_aliases",
                        lambda hass, entry: ["Testowy kufit"] if entry is other else entry.aliases,
                        raising=False)
    result, _ = await run()
    assert len(calls) == 1
    assert_uncertain(result)


async def test_native_light_does_not_confirm_a_name_resolved_only_after_dispatch(hass, native_light):
    run, calls, _, _, _ = native_light

    async def rename(_request):
        entity_registry.async_get(hass).async_update_entity(LAMP, aliases={"Testowy fufit"})

    result, _ = await run(after_tool=rename)
    assert len(calls) == 1
    assert_uncertain(result)


async def test_native_light_withholds_report_if_account_changes_at_permission_check(hass, native_light, monkeypatch):
    run, calls, _, _, _ = native_light
    original = hass.auth.async_get_user

    async def change_account(request):
        async def lookup(user_id):
            user = await original(user_id)
            request.context.user_id = None
            return user
        monkeypatch.setattr(hass.auth, "async_get_user", lookup)

    result, _ = await run(after_tool=change_account)
    assert len(calls) == 1
    assert_uncertain(result)
