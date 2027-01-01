"""What the two trial weeks of the three-month clinic showed in our own code and data.

Runs 53140853544 and 53145101387. FakeModel scripts the answers, so these tests prove what the backend
gives and accepts. How the real model uses it is not measured here.
"""

import json

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.models.branch import Branch
from app.models.service import Service
from app.services.clinic_knowledge_base import replace_knowledge_text
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import clinic_rows, with_args
from tools.agent_v3_eval.integrated.test_text03_authority import integrate
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import (
    QUOTE_DEFAULTS,
    _two_devices,
    availability,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import OK, _package_on


def quote(h, *slugs, branch=None, **changes):
    items = [
        {"service_ref": ref("service", clinic_rows(h, Service, slug=slug)[0]), "device_ref": None, "doctor_ref": None}
        for slug in slugs or ["laser-hair-removal"]
    ]
    return Call("quote_services", {"branch_ref": branch and ref("branch", branch), "items": items, **QUOTE_DEFAULTS, **changes})


def told(result):
    """What a quote says, without the moment it was made."""
    return result["outcome"], (result["data"] or {}).get("quotes"), result["customer_visible"]


# ------------------------------------------------------- a price does not wait for the branch


def test_a_laser_price_without_a_branch_is_the_price_of_every_branch(booking_chat):
    h = booking_chat
    _two_devices(h)
    branches = clinic_rows(h, Branch)
    assert len(branches) > 1
    anywhere = told(gate(h).execute(quote(h)))
    assert anywhere[0] == "ok" and {row["price_minor"] for row in anywhere[1]} == {100000, 125000}
    for branch in branches:
        assert told(gate(h).execute(quote(h, branch=branch))) == anywhere


def test_the_customer_reads_the_prices_before_any_branch(booking_chat):
    h = booking_chat
    _two_devices(h)
    options = Reply("{{device_options}}", (Claim("device_options", 0, "{{device_options}}"),))
    assert h.send("الليزر بكام؟", quote(h), options) == "ok"
    assert "١٠٠٠" in h.sink.messages[-1] and "١٢٥٠" in h.sink.messages[-1]


def test_a_laser_service_beside_another_one_is_priced_without_a_branch(booking_chat):
    h = booking_chat
    _two_devices(h)
    outcome, quotes, _said = told(gate(h).execute(quote(h, "hydrafacial", "laser-hair-removal")))
    assert outcome == "ok" and [row["price_minor"] for row in quotes] == [180000, 100000, 125000]


def test_the_package_device_still_comes_first_without_a_branch(booking_chat):
    """BL-A13. Only the other device is priced after the customer declines it."""
    h = booking_chat
    candela, soprano = _two_devices(h)
    _package_on(h, soprano)
    h.db.commit()
    _outcome, quotes, _said = told(gate(h).execute(quote(h)))
    assert [(row["device_ref"], row["customer_has_package"]) for row in quotes] == [(ref("device", soprano), True)]
    _outcome, quotes, _said = told(gate(h).execute(quote(h, package_device_declined=True)))
    assert [row["device_ref"] for row in quotes] == [ref("device", candela)]


def test_a_free_time_still_needs_the_branch(booking_chat):
    h = booking_chat
    _two_devices(h)
    result = gate(h).execute(with_args(availability(h, "20:00"), branch_ref=None))
    assert (result["outcome"], result["error"]["code"]) == ("needs_clarification", "branch_required")


def test_a_clinic_without_an_active_branch_prices_no_laser(booking_chat):
    h = booking_chat
    _two_devices(h)
    for branch in clinic_rows(h, Branch):
        branch.is_active = False
    h.db.commit()
    result = gate(h).execute(quote(h))
    assert (result["outcome"], result["error"]["code"]) == ("needs_clarification", "branch_required")


# ------------------------------------------- the model sees which services the clinic wrote about


@pytest.fixture
def written(booking_chat):
    """Set the clinic's text, and read the catalog that the model gets."""
    h = booking_chat

    def write(text):
        replace_knowledge_text(h.db, workspace_id=h.c.workspace_id, content=text)
        h.db.commit()
        seen = {}

        def look(ctx, results):
            seen.update(ctx["catalog"])
            return OK

        assert h.send("عندي سؤال", look) == "ok"
        return seen

    return h, write


def test_the_catalog_names_the_services_that_have_a_text(written):
    h, write = written
    catalog = write("بوتوكس:\nبلاش مسكنات قبلها.\n\nقبل هيدرافيشل:\nبلاش مقشرات.\n\nسياسة التأخير:\nكلمي الاستقبال.")
    assert catalog["services_with_clinic_text"] == ["بوتوكس", "هيدرافيشل"]
    # Each name is one that the search finds its text by.
    for name in catalog["services_with_clinic_text"]:
        assert name in catalog["services"].values()
        found = gate(h).execute(Call("search_clinic_knowledge", {"query": name, "topic": "services", "limit": 5}))
        assert [row for row in found["data"]["items"] if row["kind"] == "clinic_info"]


def test_an_inactive_service_is_not_named(written):
    h, write = written
    clinic_rows(h, Service, slug="botox")[0].is_active = False
    assert write("بوتوكس:\nبلاش مسكنات قبلها.\n\nهيدرافيشل:\nبلاش مقشرات.")["services_with_clinic_text"] == ["هيدرافيشل"]


@pytest.mark.parametrize("text", ["سياسة التأخير:\nكلمي الاستقبال.", ""])
def test_without_a_text_of_a_service_nothing_is_said(written, text):
    """An empty list would read as "the clinic wrote nothing", and a general text may still answer."""
    _h, write = written
    assert "services_with_clinic_text" not in write(text)


def test_names_that_do_not_fit_are_left_out_whole(written):
    h, write = written
    write("بوتوكس:\nبلاش مسكنات قبلها.")
    full = gate(h).catalog_names()
    marked = full.pop("services_with_clinic_text")
    names = {key: value for key, value in full.items() if key != "search_only"}
    size = sum(len(json.dumps(names[key], ensure_ascii=False).encode()) for key in names)
    room = len(json.dumps(marked, ensure_ascii=False).encode())
    assert gate(h).catalog_names(size + room)["services_with_clinic_text"] == marked
    assert gate(h).catalog_names(size + room - 1) == full
    # When the services themselves are not listed, neither is this.
    assert "services_with_clinic_text" not in gate(h).catalog_names(200)


def test_the_text_of_an_external_catalog_is_not_named(written):
    h, write = written
    write("بوتوكس:\nبلاش مسكنات قبلها.")
    integrate(h, mode="external_api", adapter="prototype_external", config={"prototype_dataset": {}})
    assert gate(h).catalog_names() == {"search_only": ["services", "devices", "doctors", "branches"]}


def test_another_clinics_text_is_never_named(written):
    h, write = written
    other = h.db.scalars(select(Service).where(Service.workspace_id != h.c.workspace_id)).first()
    replace_knowledge_text(h.db, workspace_id=other.workspace_id, content=f"{other.name}:\nتعليمات.")
    assert "services_with_clinic_text" not in write("")
