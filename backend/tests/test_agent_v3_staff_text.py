"""BL-A22: reception reads names, never the Agent's own references."""

import pytest

from app.agent_v3.tools.schema_validation import load_contracts
from app.agent_v3.tools.staff_text import SUPPORT_LABELS, without_references

SERVICE, BRANCH, TASK = ("service_c19f0a8608fc9586", "branch_9ee2776fc3c3d755", "task_69840901d3a41e55")
NAMES = {SERVICE: "HydraFacial", BRANCH: "مدينة نصر"}


@pytest.mark.parametrize(
    "written,read",
    [
        ("العميل عايز ينقل ميعاده", "العميل عايز ينقل ميعاده"),
        (f"العميل عايز {SERVICE} في {BRANCH}.", "العميل عايز HydraFacial في مدينة نصر."),
        (f"العميل عايز HydraFacial ({SERVICE}).", "العميل عايز HydraFacial."),
        (f"العميل عنده حجز مفتوح ({SERVICE}, {BRANCH}, {TASK}).", "العميل عنده حجز مفتوح (HydraFacial, مدينة نصر)."),
        (f"العميل عنده حجز ({TASK}, {BRANCH})", "العميل عنده حجز (مدينة نصر)"),
        (TASK, ""),
        ("العميل بيسأل عن نبضاته pulse_pack_c19f0a8608fc9586", "العميل بيسأل عن نبضاته"),
        ("كود الخصم offer_2026 مش شغال", "كود الخصم offer_2026 مش شغال"),
    ],
)
def test_a_reference_becomes_a_name_or_goes_away(written, read):
    assert without_references(written, NAMES.get) == read


def test_every_support_topic_has_an_arabic_label():
    (tool,) = [tool for tool in load_contracts()["tools"] if tool["name"] == "create_support_request"]
    assert set(SUPPORT_LABELS) == set(tool["input_schema"]["properties"]["topic"]["enum"])
