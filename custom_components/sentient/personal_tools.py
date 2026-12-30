"""Conversation tools for personal assistance and automation review."""

import re
from time import monotonic

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .answers import PLAIN_YES
from .llm_api import (
    SentientAPI, _Tool, _confirmed_automation, _household_private, _owner, _propose_automation, _read_only,
    _runtime, _signed_in_admin,
)


RING_OFFER_SECONDS = 120  # how long a "yes" can answer the offer to ring a phone just found


async def _account(hass, llm_context):
    runtime = _runtime(hass)
    context = llm_context.context
    if runtime is None or _household_private(hass, llm_context):
        raise HomeAssistantError("Personal assistance is unavailable in this conversation.")
    if not context or not context.user_id:
        raise HomeAssistantError("Use Assist while signed in to your Home Assistant account.")
    return runtime, context


class FindPhoneTool(_Tool):
    name = "sentient_find_phone"
    acts = True
    description = (
        "Find the room of the signed-in person's configured Companion phone. "
        "Choose action=ring only if they explicitly ask to ring or sound the phone. "
        "Report a ring request as sent. When the room is unknown, say so and offer to ring the phone."
    )
    parameters = vol.Schema({vol.Optional("action", default="find"): vol.In(("find", "ring")),
                             vol.Optional("phone"): cv.string})

    async def async_call(self, hass, tool_input, llm_context):
        from .focus import current_request

        rt, ctx = await _account(hass, llm_context)
        args = tool_input.tool_args
        ring = args["action"] == "ring"
        requested = current_request.get() or SentientAPI._asked()
        if ring and re.search(r"\btelegram\b", requested, re.I):
            return {"error": "Say 'ring my phone' to ring it through the Companion app, or ask to send a Telegram message."}
        explicit = re.search(r"\b(?:ring|ping|sound|make .{1,30} beep)\b", requested, re.I)
        offers = rt.personal.ring_offers
        offered = offers.get(ctx.user_id)
        if ring and not explicit and not (offered is not None and monotonic() - offered <= RING_OFFER_SECONDS
                                          and PLAIN_YES.fullmatch(requested.strip().strip(".!,"))):
            return {"error": "Ask the person to explicitly request a ring.", "ring_requested": False,
                    "say": "The phone has not been rung. Don't say it was."}
        if ring:
            offers.pop(ctx.user_id, None)
        result = await rt.personal.async_phone(ctx.user_id, args.get("phone"), ring, context=ctx)
        if not ring:
            # a yes to "shall I ring it?" in the next turn is an explicit request for that ring
            offers[ctx.user_id] = monotonic()
        return result


class ZoneReminderTool(_Tool):
    name = "sentient_zone_reminder"
    acts = True
    description = (
        "Set, list or cancel private one-off Home Assistant zone reminders with no expiry. Use action=add with a zone "
        "and trigger: enter for arrival, leave for departure. For 'remind me when I leave work', use zone='work', "
        "trigger='leave' and the requested message. Omit person for the caller's own movements. For 'notify me when "
        "Sam arrives at work', use person='Sam', zone='work', trigger='enter'; the message can be omitted for a simple "
        "arrival or departure alert. A saved reminder goes to the signed-in caller's phone, even when tracking someone "
        "else. For action=cancel use the exact ID returned by action=list."
    )
    parameters = vol.Schema({vol.Required("action"): vol.In(("add", "list", "cancel")),
                             vol.Optional("zone"): cv.string, vol.Optional("message"): cv.string,
                             vol.Optional("trigger", default="enter"): vol.In(("enter", "leave")),
                             vol.Optional("person"): vol.All(cv.string, vol.Length(min=1, max=255)),
                             vol.Optional("phone"): cv.string, vol.Optional("id"): cv.string})

    async def async_call(self, hass, tool_input, llm_context):
        rt, context = await _account(hass, llm_context)
        args = tool_input.tool_args
        if args["action"] == "list":
            return await rt.personal.async_list(context.user_id)
        if args["action"] == "cancel" and args.get("id"):
            return await rt.personal.async_cancel(context.user_id, args["id"])
        if args["action"] == "add" and args.get("zone"):
            return await rt.personal.async_add(
                context.user_id, args["zone"], args.get("message"), args.get("phone"),
                trigger=args["trigger"], subject=args.get("person"),
            )
        return {"error": "An add needs a zone. A cancellation needs the exact reminder ID."}


class PersonalMemoryTool(_Tool):
    name = "sentient_personal_memory"
    annotations = _read_only()
    reads_outside = True
    description = "Search the signed-in person's private notes imported from their other AI apps, when they ask."
    parameters = vol.Schema({vol.Required("query"): vol.All(cv.string, vol.Length(min=1, max=250))})

    async def async_call(self, hass, tool_input, llm_context):
        rt, context = await _account(hass, llm_context)
        user = await hass.auth.async_get_user(context.user_id)
        if not user or not user.is_active or user.system_generated:
            return {"error": "Sign in with a personal Home Assistant account."}
        return await rt.account_memory.async_read(user.id, tool_input.tool_args["query"])


class SharedMemoryTool(_Tool):
    name = "sentient_shared_memory"
    annotations = _read_only()
    reads_outside = True
    description = "Search the Sentient household's shared memories when a signed-in administrator asks."
    parameters = vol.Schema({vol.Required("query"): vol.All(cv.string, vol.Length(min=1, max=250))})

    async def async_call(self, hass, tool_input, llm_context):
        from .account_memory import shared_snapshot

        rt, _ = await _account(hass, llm_context)
        if not await _signed_in_admin(hass, llm_context):
            return {"error": "Shared memory access requires a signed-in administrator."}
        return shared_snapshot(rt, tool_input.tool_args["query"])


async def _automation_account(hass, llm_context):
    rt = _runtime(hass)
    if (rt is None or not rt.options.get("automation_review") or _household_private(hass, llm_context)
            or not await _signed_in_admin(hass, llm_context)):
        raise HomeAssistantError("Automation review requires a signed-in administrator and the setting enabled.")
    return rt


class ReviewAutomationTool(_Tool):
    name = "sentient_review_automation"
    annotations = _read_only()
    reads_outside = True
    description = "Review one Home Assistant automation by name or entity ID, including the latest retained trace."
    parameters = vol.Schema({vol.Required("automation"): cv.string})

    async def async_call(self, hass, tool_input, llm_context):
        from .automation_review import async_review, resolve

        await _automation_account(hass, llm_context)
        return await async_review(hass, resolve(hass, tool_input.tool_args["automation"]))


class EditAutomationTool(_Tool):
    name = "sentient_edit_automation"
    acts = True
    description = (
        "Propose a change to one existing automation in Home Assistant's automation editor. "
        "Provide replacement values only for the fields that change. Ask for confirmation in a separate turn. "
        "After an explicit yes call again with the same automation, same changes and confirm=true."
    )
    parameters = vol.Schema({
        vol.Required("automation"): cv.string,
        vol.Required("changes"): dict,
        vol.Optional("confirm", default=False): cv.boolean,
    })

    async def async_call(self, hass, tool_input, llm_context):
        from .automation_review import async_read, async_replace, candidate, resolve
        from .skills import async_activate, async_check_automation, automation_fingerprint, describe_automation

        from .request_evidence import privacy_stamp

        rt = await _automation_account(hass, llm_context)
        options, stamp = rt.options, privacy_stamp(rt)
        context = llm_context.context
        user_id = context.user_id
        owner = _owner(llm_context)
        prior_pending = rt.automation_pending.get(owner)
        args = tool_input.tool_args
        state = resolve(hass, args["automation"])
        item_id = state.attributes.get("id")
        if not item_id or (old := await async_read(hass, item_id)) is None:
            return {"error": "Only automations managed in Home Assistant's automation editor can be edited."}
        config = candidate(old, args["changes"])
        checked = await async_check_automation(hass, config)
        if not checked["ok"]:
            return {"error": "Couldn't validate the edit.", "problems": checked["problems"]}
        await _automation_account(hass, llm_context)
        before = automation_fingerprint(old)
        request = {"edit": item_id, "original": before, "changes": args["changes"]}
        if not args["confirm"]:
            from homeassistant.auth.permissions.const import POLICY_READ
            from homeassistant.helpers import entity_registry

            from .evidence import visible_for_monitoring
            from .llm_api import _exposed
            from .presence import area_of
            from .room_heating_history import _private_area

            care = getattr(rt, "automation_care", None)
            bindings = {}

            def current_request_allowed():
                return (_runtime(hass) is rt and rt.options is options and context.user_id == user_id
                        and rt.options.get("automation_review") and privacy_stamp(rt) == stamp
                        and rt.automation_pending.get(owner) is prior_pending
                        and not _household_private(hass, llm_context))

            async def permit(entities):
                if not current_request_allowed() or care is None or not care.enabled:
                    return False
                user = await hass.auth.async_get_user(user_id)
                if not current_request_allowed() or not care.enabled or not (user and user.is_active and user.is_admin):
                    return False
                registry = entity_registry.async_get(hass)
                for entity in entities:
                    entry, observed = registry.async_get(entity), hass.states.get(entity)
                    if (not user.permissions.check_entity(entity, POLICY_READ) or not _exposed(hass, entity)
                            or entry is None or entry.disabled_by or entry.hidden_by or observed is None
                            or not visible_for_monitoring(observed, True) or _private_area(rt, area_of(hass, entity))
                            or isinstance(observed.attributes.get("entity_id"), (list, tuple))):
                        return False
                    binding = (entry.id, entry.platform, entry.unique_id, entry.config_entry_id, entry.created_at)
                    if bindings.setdefault(entity, binding) != binding:
                        return False
                return True

            if not current_request_allowed():
                return {"error": "The automation setup changed; read it back again."}
            preview = await care.async_preview(config, item_id, original=old, permit=permit) if care is not None else {}
            if await _automation_account(hass, llm_context) is not rt or not current_request_allowed():
                return {"error": "The automation setup changed; read it back again."}
            # An optional read must never re-establish a proposal after privacy
            # was cleared, or disclose observations from an inaccessible source.
            if (paired := preview.get("paired_rehearsal")) and paired.get("status") == "observed_hypotheticals":
                from .skills import referenced_entities
                try:
                    latest = await async_read(hass, item_id)
                except Exception:  # noqa: BLE001 - optional read, never expose raw file errors
                    latest = None
                if (latest is None or automation_fingerprint(latest) != before
                        or not await permit(sorted(referenced_entities(old) | referenced_entities(config)))):
                    return {"error": "The automation review access or editor revision changed; read it back again."}
            _propose_automation(rt, llm_context, request)
            return {"automation": state.name, "changes": args["changes"],
                    "read_back": describe_automation(config), "next": "Read this back and end by asking 'Shall I save it?'. Save it only after a yes in their next turn.",
                    **preview}
        if why := _confirmed_automation(rt, llm_context, request):
            return {"error": why}
        care = getattr(rt, "automation_care", None)
        baseline = await care.async_before_edit(item_id, before) if care is not None else None
        # The optional read may yield: recheck the original explicit approval and
        # administrator/guest status before the existing fingerprint-guarded write.
        if await _automation_account(hass, llm_context) is not rt:
            return {"error": "The automation setup changed; read it back again."}
        if why := _confirmed_automation(rt, llm_context, request):
            return {"error": why}
        rt.automation_pending.pop(_owner(llm_context), None)
        await async_replace(hass, item_id, before, config)
        receipt = care.changed(item_id, state.name, old, config, baseline) if care is not None else None
        loaded = await async_activate(hass, item_id)
        if care is not None:
            care.activated(receipt, loaded)
        return {"saved": True, "id": item_id, **loaded,
                **({"undo": "It can be put back exactly as it was: say 'put that change back'."} if care is not None and care.enabled else {})}
