"""Possible recurring schedule changes stay review-only, with useful local evidence."""
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.memory import Memory, weekday_alternative
from custom_components.sentient.upkeep import tidy_local_shape, tidy_review_evidence_check, tidy_weekday_pairs
from tests.test_background_fixtures import register_local
from tests.test_background_trial import finish
from tests.test_brain import _setup


@pytest.mark.parametrize("a,b", [
    ("Bins go out on Monday", "Bins go out on Friday"),
    ("The filter is cleaned every Tuesday", "The filter is cleaned every Saturday"),
    ("The rabbit pen is cleaned on Mondays", "The rabbit pen is cleaned on Thursdays"),
])
def test_weekday_review_is_a_possible_alternative_not_a_corrected_fact(a,b):
    assert weekday_alternative(a,b) and weekday_alternative(b,a)


@pytest.mark.parametrize("a,b", [
    ("The appointment is on Monday", "The appointment is on Friday"),
    ("Bins go out this Monday", "Bins go out this Friday"),
    ("Recycling bins go out on Monday", "Refuse bins go out on Friday"),
    ("Bins go out on Monday and Tuesday", "Bins go out on Friday and Tuesday"),
    ("The filter is cleaned every Monday", "The filter is cleaned every Monday"),
    ("The filter is cleaned on Monday", "The filter is cleaned on Friday"),
    ("The filter is cleaned every Monday", "The fan is cleaned every Friday"),
])
def test_different_subjects_dates_and_multi_day_routines_do_not_become_definite_review(a,b):
    assert not weekday_alternative(a,b)


def rows(*,mixed=False):
    a=Memory("Bins go out on Monday",id="a00001",source="service")
    b=Memory("Bins go out on Friday",id="a00002",source="voice")
    rest=[Memory(text,id=f"a0000{i}",source="service") for i,text in enumerate([
        "Rabbits eat hay", "The telescope is blue", "The aquarium holds water", "A screwdriver has a red grip",
        "The shed roof needs painting", "School books are on the shelf"],3)]
    if mixed:
        rest[0]=Memory("The kitchen kettle is a silver electric model",id="a00003",source="service",pinned=True)
        rest[1]=Memory("The kitchen kettle is an electric model with a fixed lid",id="a00004",source="service")
    return [a,b,*rest]


def test_missing_weekday_evidence_is_not_a_pass_and_pinned_private_subjects_are_scoped():
    a,b,*_=rows(mixed=True)
    private=Memory(b.text,id="b00001",level="private")
    different_owner=Memory(b.text,id="b00002",owner="someone")
    assert tidy_weekday_pairs([a,b,private,different_owner])=={(a.id,b.id)}
    check=tidy_review_evidence_check([a,b,private,different_owner])
    assert check({"remove":"", "merge":""}) is None
    assert check({"remove":a.id,"merge":""}) is False
    assert check({"remove":"", "merge":f"{a.id},{b.id} => review"}) is True
    excluded={(a.id,b.id)}
    assert tidy_local_shape([a,b],excluded) is None
    assert tidy_review_evidence_check([a,b],excluded)({"remove":"","merge":""}) is True
    assert tidy_review_evidence_check([a,b],excluded)({"remove":"","merge":f"{a.id},{b.id} => review"}) is False
    assert check({"remove":"", "merge":f"{a.id},{private.id} => review"}) is False
    guarded=tidy_local_shape([a,b,private,different_owner])
    assert guarded is not None and "DIFFERENT weekday" in guarded.instructions
    assert guarded.decode({"review_1":False})=={"remove":"","merge":""}
    assert guarded.decode({"review_1":True})["merge"]==f"{a.id},{b.id} => review"


async def test_real_tidy_service_does_not_need_ai_when_only_possible_weekday_pair(hass):
    rt=(await _setup(hass)).runtime_data
    entries=rows();rt.memory._items.extend(entries)
    before=[m.as_dict() for m in entries];calls=[]
    async def service(call):
        calls.append(call)
        return {"data":{"remove":"","merge":""}}
    hass.services.async_register("ai_task","generate_data",service,supports_response=SupportsResponse.ONLY)
    report=await hass.services.async_call(DOMAIN,"tidy_memories",{},blocking=True,return_response=True)
    assert report["result"]=="merged 0, removed 0, 1 pair to check"
    assert not calls and [m.as_dict() for m in entries]==before
    assert rt.memory.suggested==[rt.memory._pair(*entries[:2])]
    pair=next(p for p in rt.memory.review() if p["pair"]==rt.memory.suggested[0])
    assert pair["kind"]=="possible"
    assert rt.memory.resolve(pair["pair"],None) and len(rt.memory.items)==len(entries)
    await hass.services.async_call(DOMAIN,"tidy_memories",{},blocking=True,return_response=True)
    assert not calls and not rt.memory.review()


async def test_review_does_not_need_model_to_offer_weekday_alternative(hass):
    rt=(await _setup(hass)).runtime_data
    a,b,*_=rows();rt.memory._items.extend([a,b])
    pair=next(p for p in rt.memory.review() if p["pair"]==rt.memory._pair(a,b))
    assert pair["kind"]=="possible"
    assert len(rt.memory.items)==2


@pytest.mark.parametrize("primary_selects",[True,False])
async def test_real_mixed_review_shadow_survives_own_append_only_suggestion(hass,primary_selects):
    rt=(await _setup(hass)).runtime_data
    entries=rows(mixed=True);rt.memory._items.extend(entries)
    before=[m.as_dict() for m in entries]
    register_local(hass,rt,model="granite4.1:3b")
    rt.ai.refresh_provider_identities()
    a,b=entries[:2];calls=[]
    async def service(data):
        calls.append(data)
        if data["entity_id"]=="ai_task.main":
            return {"data":{"remove":"","merge":f"{a.id},{b.id} => review" if primary_selects else ""}}
        assert data["entity_id"]=="ai_task.local"
        assert "DIFFERENT weekday" in data["instructions"]
        # Select only the explicitly identified possible weekday alternative.
        return {"data": {key: "DIFFERENT weekday" in field["description"] for key,field in data["structure"].items()}}
    with patch.object(rt.ai,"_async_service",AsyncMock(side_effect=service)):
        result=await hass.services.async_call(DOMAIN,"tidy_memories",{},blocking=True,return_response=True)
        await finish(rt.ai)
    assert result["result"]=="merged 0, removed 0, 1 pair to check"
    assert [data["entity_id"] for data in calls]==["ai_task.main","ai_task.local"]
    assert rt.memory.suggested==[rt.memory._pair(a,b)]
    assert [m.as_dict() for m in entries]==before
    row=next(r for r in rt.ai.background_trial.readiness() if r["job"]=="tidy memory")
    assert row["samples"]==1 and not row["eligible_to_serve"]
