"""Typed, current-turn evidence renderer for Agent V3 replies."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, date, timedelta
from decimal import Decimal
from itertools import islice
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.agent_v3.context import ref
from app.agent_v3.model_gateway import CLAIM_KINDS, Claim, holds_no_claim, only_source, sources_of
from app.agent_v3.reply import numbers
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposal, V3BookingProposalDisplay
from app.services.booking import resolve_timezone
from app.services.requested_time import resolve_requested_date

_PLACEHOLDER = re.compile(r"\{\{([a-z_]+)\}\}")
_UNGROUNDED_VALUE = re.compile(
    r"[0-9٠-٩۰-۹۰-۹]|\b(?:EGP|USD|EUR|GBP|جنيه|دولار)\b|ج\.م|[$€£]",
    re.IGNORECASE,
)
_ASCII_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PLACEHOLDERS = {kind: f"{{{{{kind}}}}}" for kind in CLAIM_KINDS}
# Names that these two kinds had before. Both still mean the same fact.
_FORMER_NAMES = {"availability_window": "window", "time_clarification": "clarification"}
# A word of a system, such as service_name. WhatsApp also marks a word _like this_.
_EMPHASIS = re.compile(r"(?<!\w)_([^\s_](?:[^_\n]*[^\s_])?)_(?!\w)")
_SYSTEM_WORD = re.compile(r"_\w|\w_")
# From Monday, as date.weekday() and BranchWorkingHour count.
WEEKDAYS = {
    "ar": ("الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الأحد"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
# Customers write Sunday like this. Only the model reads it, beside the first name.
SUNDAY_TOO = " (الحد)"
# A longer list is refused, never cut: a partial list would read as complete.
MAX_LISTED_FACTS = 10
# A window ends when its last session ends. It is not the last start.
_SESSION_END = {
    "ar": "نهاية كل فترة هي آخر وقت تخلص فيه الجلسة.",
    "en": "The session must finish by the end of the window.",
}
_VISIT_STATUS = {
    "pending": None,
    "confirmed": None,
    "completed": ("تمت", "completed"),
    "cancelled": ("ملغي", "cancelled"),
    "no_show": ("لم يتم الحضور", "missed"),
    "rescheduled": ("اتنقل لموعد تاني", "moved to another time"),
}
# Shown only beside a confirmation of the same turn.
_COMING_STATUS = {
    "pending": ("لسه ما اتأكدش", "not confirmed yet"),
    "confirmed": ("مؤكد", "confirmed"),
}
# "exhausted" also covers sessions that are only reserved for a coming visit.
_PACKAGE_STATUS = {
    "exhausted": ("مفيش جلسات متاحة للحجز", "no sessions left to book"),
    "expired": ("انتهت", "ended"),
    "cancelled": ("ملغية", "cancelled"),
}

HANDOFF_AR = "هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."
HANDOFF_EN = "A member of our team will follow up with you shortly."
# HF-01, HF-02: says what was done. No advice and no promised time.
MEDICAL_HANDOFF = (
    "ده موضوع مهم ومحتاج رد من فريق العيادة نفسه. بلّغناهم دلوقتي، وهيتواصل مع حضرتك أحد أفراد الفريق.",
    "This is important and needs an answer from the clinic team itself. We have told them now, "
    "and a member of the team will contact you.",
)
# BL-A07: only reception moves or cancels a visit. "Any", because the request can also be
# about a new booking.
BOOKING_STANDS = (
    "أي موعد محجوز لحضرتك زي ما هو.",
    "Any appointment you already have stays as booked.",
)
# Added when details with a button were shown and nothing was booked. The Agent answers no
# press after a handoff, so the customer must know now.
NOT_BOOKED_YET = (
    "وما اتسجّلش حجز بالتفاصيل اللي فاتت.",
    "Nothing was booked from the details above.",
)
# RD-09: what the customer may read above the handoff line, by the name reception reads for it.
# Free times are left out, because the Agent answers nobody after a handoff.
_ANSWERS_BESIDE_A_HANDOFF = {
    "price": "السعر",
    "duration": "مدة الجلسة",
    "packages": "باقات العميل",
    "package_offers": "عروض الباقات",
    "pulse_balances": "رصيد النبضات",
    "appointments": "مواعيد العميل",
    "clinic_info": "تعليمات العيادة",
    "branch_info": "عنوان الفرع",
    "branch_hours": "مواعيد عمل الفرع",
}
# Sent when a turn ends at reception on its own. The handoff exists by then, so it says so (HF-02).
HOLD = "محتاجين نراجع طلب حضرتك، وهيتواصل مع حضرتك أحد أفراد فريقنا."
HOLD_EN = "We need to review your request. A member of our team will follow up with you shortly."
# Stands above the holding line when the backend itself knows why (BL-A12). It offers no other
# way to book, because reception gets the whole request.
CANNOT_SHARE_A_VISIT = {
    "no_common_doctor": (
        "مفيش في الفرع ده دكتور واحد بيعمل الخدمات دي كلها في زيارة واحدة.",
        "No single doctor at this branch does all of these services in one visit.",
    ),
    "multi_service_cross_category": (
        "الخدمات دي ما بتتحجزش مع بعض في ميعاد واحد.",
        "These services cannot be booked together in one appointment.",
    ),
}


@dataclass(frozen=True)
class ConfirmationButton:
    display_id: UUID
    message_id: UUID
    proposal_ref: str
    title: str


@dataclass(frozen=True)
class TrustedConfirmation:
    """Isolated adapter evidence, never parsed from text, metadata or tool arguments."""

    inbound_id: UUID
    button: ConfirmationButton


@dataclass
class TestSink:
    __test__ = False
    messages: list[str] = field(default_factory=list)
    buttons: list[ConfirmationButton] = field(default_factory=list)


@dataclass(frozen=True)
class RenderedReply:
    text: str
    proposal_to_display: V3BookingProposal | None = None
    confirmation_proposal: V3BookingProposal | None = None
    suppress: bool = False


def handoff_text(language, category, has_upcoming_appointment, *, unconfirmed_booking=False, facts=()):
    """What the customer reads when the Agent hands over. The category is the validated argument.

    Verified facts that they also asked for stand above it (RD-09). The line itself never changes.
    """
    line = _handoff_line(language, category, has_upcoming_appointment, unconfirmed_booking=unconfirmed_booking)
    return "\n\n".join([*facts, line])


def _handoff_line(language, category, has_upcoming_appointment, *, unconfirmed_booking):
    english = language == "en"
    if category == "medical":
        return MEDICAL_HANDOFF[english]
    text = HANDOFF_EN if english else HANDOFF_AR
    if category == "booking_exception" and has_upcoming_appointment():
        text = f"{text} {BOOKING_STANDS[english]}"
    if unconfirmed_booking:
        text = f"{text} {NOT_BOOKED_YET[english]}"
    return text


def hold_text(language, *, unconfirmed_booking=False, code=None):
    english = language == "en"
    text = HOLD_EN if english else HOLD
    if code in CANNOT_SHARE_A_VISIT:
        text = f"{CANNOT_SHARE_A_VISIT[code][english]} {text}"
    return f"{text} {NOT_BOOKED_YET[english]}" if unconfirmed_booking else text


def epoch_key(epoch):
    return epoch.astimezone(UTC).isoformat(timespec="microseconds")


def eligible(c, epoch, inbound, now):
    return (
        c.owner_type == "ai"
        and c.ownership_changed_at == epoch
        and c.status == "open"
        and inbound is not None
        and inbound.created_at >= epoch
        and inbound.channel_connection_id is None
        and inbound.workspace_id == c.workspace_id
        and inbound.conversation_id == c.id
        and (inbound.metadata_json or {}).get("v3_origin") == {
            "message": str(inbound.id),
            "patient": str(c.patient_id),
            "epoch": epoch_key(epoch),
        }
        and timedelta(0) <= now - inbound.created_at < timedelta(hours=24)
    )


def _arabic_digits(value: str) -> str:
    return value.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def _clarification_prompt(candidate_times):
    if len(candidate_times) == 2:
        rendered = []
        for clock in candidate_times:
            hour, minute = (int(part) for part in clock.split(":"))
            twelve_hour = hour % 12 or 12
            period = "الصبح" if hour < 12 else ("بعد الظهر" if hour < 18 else "بالليل")
            clock_text = _arabic_digits(str(twelve_hour))
            if minute:
                clock_text += ":" + _arabic_digits(f"{minute:02d}")
            rendered.append(f"{clock_text} {period}")
        return f"حضرتك قصدك الساعة {rendered[0]} ولا {rendered[1]}؟"
    return "حضرتك قصدك أنهي وقت بالضبط؟"


def _money(minor: int) -> str:
    amount = Decimal(int(minor)) / Decimal(100)
    rendered = format(amount.normalize(), "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _local_date(value: str, language: str) -> str:
    parsed = date.fromisoformat(value)
    rendered = parsed.strftime("%d/%m/%Y")
    return _arabic_digits(rendered) if language != "en" else rendered


def _local_day(value: str, language: str) -> str:
    """The weekday and the date. The customer speaks in weekdays and may mean another week."""
    weekday = WEEKDAYS["en" if language == "en" else "ar"][date.fromisoformat(value).weekday()]
    return f"{weekday} {_local_date(value, language)}"


def _local_time(value: str, language: str) -> str:
    return _arabic_digits(value) if language != "en" else value


def _device_options_text(options, language: str) -> str | None:
    if not isinstance(options, list) or len(options) < 2:
        return None
    lines = ["الأجهزة المتوافقة:" if language != "en" else "Compatible devices:"]
    for index, option in enumerate(options, start=1):
        if not isinstance(option, dict) or not isinstance(option.get("name"), str):
            return None
        price_minor = option.get("price_minor")
        currency = option.get("currency")
        if type(price_minor) is int and isinstance(currency, str):
            price = _money(price_minor)
            if language != "en":
                number = _arabic_digits(str(index))
                price = _arabic_digits(price)
                rendered_currency = "جنيه" if currency == "EGP" else currency
                lines.append(f"{number}. {option['name']} — {price} {rendered_currency}")
            else:
                lines.append(f"{index}. {option['name']} — {price} {currency}")
        elif language != "en":
            lines.append(f"{_arabic_digits(str(index))}. {option['name']}")
        else:
            lines.append(f"{index}. {option['name']}")
    lines.append(
        "أنهي جهاز يناسب حضرتك؟"
        if language != "en"
        else "Which device would you prefer?"
    )
    return "\n".join(lines)


def _quote_device_options(db, workspace, quotes, language: str) -> str | None:
    if not isinstance(quotes, list) or len(quotes) < 2:
        return None
    if len({quote.get("service_ref") for quote in quotes}) != 1:
        return None  # device choices for one service only, never a multi-service quote
    names = _device_names(db, workspace)
    options = []
    for quote in quotes:
        name = names.get(quote.get("device_ref"))
        if name is None or quote.get("package_coverage") == "covered":
            return None
        options.append(dict(name=name, price_minor=quote.get("price_minor"), currency=quote.get("currency")))
    return _device_options_text(options, language)


def _counted(number: int, language: str, english: str, one: str, two: str, few: str) -> str:
    """A count with its unit. Arabic uses the plural only from 3 to 10."""
    if language == "en":
        return f"{number} {english}{'' if number == 1 else 's'}"
    if number == 2:
        return two
    return f"{_arabic_digits(str(number))} {few if 3 <= number <= 10 else one}"


def _listed(lines: list[str]) -> str:
    return lines[0] if len(lines) == 1 else "\n".join(f"- {line}" for line in lines)


def _package_offers_text(db, workspace, offers, language: str) -> str | None:
    """Active package offers with the clinic's own sessions and price."""
    if not 1 <= len(offers) <= MAX_LISTED_FACTS:
        return None
    devices = _device_names(db, workspace)
    rows = []
    for offer in offers:
        device = devices.get(offer["device_ref"]) if offer["device_ref"] is not None else ""
        if device is None:
            return None
        rows.append((offer["service_name"], device, offer["sessions_count"], offer["price_minor"], offer["currency"]))
    lines = []
    for service, device, count, price_minor, currency in sorted(rows):
        name = f"{service} ({device})" if device else service
        sessions = _counted(count, language, "session", "جلسة", "جلستين", "جلسات")
        price = _money(price_minor)
        if language == "en":
            lines.append(f"{name}: {sessions} for {price} {currency}")
        else:
            unit = "جنيه" if currency == "EGP" else currency
            lines.append(f"{name}: {sessions} بسعر {_arabic_digits(price)} {unit}")
    return _listed(lines)


def _balances_are_local(db, workspace) -> bool:
    """Whether Linka itself records the use of packages and Pulse."""
    from app.integrations.clinic.authority import domain_authority_owner
    from app.models.clinic_integration import ClinicIntegration

    integration = db.get(ClinicIntegration, workspace.id)
    return integration is None or domain_authority_owner(integration, "payments") == "tia"


def _packages_text(db, workspace, packages, language: str) -> str | None:
    """BL-A17: sessions left and the last day of the customer's packages. Never a payment."""
    if not _balances_are_local(db, workspace):
        return None
    english = language == "en"
    shown = [row for row in packages if row["status"] == "active"] or packages
    if not 1 <= len(shown) <= MAX_LISTED_FACTS:
        return None
    lines = []
    for row in shown:
        name = f"{row['name']} ({row['service_name']})"
        day = _local_date(row["expires_on"], language) if row["expires_on"] else None
        if row["status"] == "active":
            left = _counted(row["sessions_remaining"], language, "session", "جلسة", "جلستين", "جلسات")
            if english:
                line = f"{name}: {left} left" + (f", valid until {day}" if day else ", with no end date")
            else:
                line = f"{name}: فاضل {left}" + (f"، وصالحة لحد {day}" if day else "، ومن غير تاريخ انتهاء")
        elif row["status"] == "expired" and day:
            line = f"{name}: " + (f"ended on {day}" if english else f"انتهت يوم {day}")
        elif row["status"] in _PACKAGE_STATUS:
            line = f"{name}: {_PACKAGE_STATUS[row['status']][english]}"
        else:
            return None
        lines.append(line)
    return _listed(lines)


def _durations_text(db, workspace, quotes, language: str) -> str | None:
    """The session length, one line for each service or device when there are several."""
    lengths = [_counted(quote["duration_minutes"], language, "minute", "دقيقة", "دقيقتين", "دقايق") for quote in quotes]
    if len(quotes) == 1:
        return lengths[0]
    devices = _device_names(db, workspace)
    lines = []
    for quote, length in zip(quotes, lengths, strict=True):
        device = devices.get(quote["device_ref"])
        lines.append(f"- {quote['service_name']}{f' ({device})' if device else ''}: {length}")
    return "\n".join(lines) or None


def _pulse_balances_text(db, workspace, balances, language: str) -> str | None:
    """Pulses left per device, only while Linka itself records their use."""
    if not _balances_are_local(db, workspace):
        return None
    if not 1 <= len(balances) <= MAX_LISTED_FACTS:
        return None
    return _listed([
        f"{row['device_name']}: "
        + _counted(row["remaining_pulses"], language, "pulse", "نبضة", "نبضتين", "نبضات")
        for row in balances
    ])


def _appointments_text(appointments, limit, language: str, just_confirmed=frozenset(), now_local="") -> str | None:
    """The customer's own appointments. A visit that will not happen says so.

    Beside a confirmation of this turn every coming visit shows its state, or the
    customer would read the whole list as confirmed.
    """
    if not 1 <= len(appointments) <= MAX_LISTED_FACTS:
        return None
    english = language == "en"
    lines = []
    for visit in appointments:
        if visit["status"] not in _VISIT_STATUS:
            return None
        services = " + ".join(item["service_name"] for item in visit["services"])
        day = _local_day(visit["local_date"], language)
        clock = _local_time(visit["local_start"], language)
        line = (
            f"{services}: {day} at {clock}, {visit['branch_name']}"
            if english
            else f"{services}: {day} الساعة {clock}، {visit['branch_name']}"
        )
        if visit["doctor_name"]:
            line += f", with {visit['doctor_name']}" if english else f"، مع {visit['doctor_name']}"
        status = "confirmed" if visit["appointment_ref"] in just_confirmed else visit["status"]
        coming = f"{visit['local_date']}T{visit['local_start']}" >= now_local
        if label := _VISIT_STATUS[status] or (_COMING_STATUS[status] if just_confirmed and coming else None):
            line += f" ({label[english]})"
        lines.append(line)
    text = _listed(lines)
    if len(appointments) >= limit:
        # The tool stops at the limit without saying whether more exist.
        text += "\n" + ("There may be other appointments." if english else "ممكن يكون فيه مواعيد تانية.")
    return text


def _coverage_label(terms: dict, language: str) -> str:
    coverage = terms.get("coverage")
    if coverage == "covered":
        return (
            "مغطاة بباقة سارية، والريسبشن هيخصم الجلسة من الباقة عند الزيارة"
            if language != "en"
            else "Covered by your package; reception will deduct the session at your visit"
        )
    if coverage == "unknown":
        return (
            "تغطية الباقة تحتاج تأكيد الريسبشن"
            if language != "en"
            else "Reception needs to verify package eligibility"
        )
    return "غير مغطاة بباقة سارية" if language != "en" else "Not covered by an active package"


def _multi_item_line(item: dict, language: str) -> str:
    english = language == "en"
    covered = item.get("coverage") == "covered"
    # BL-A16: a quote says if the customer has a package. A proposal line does not carry it.
    unverified = item.get("coverage") == "unknown" and item.get("customer_has_package", True)
    price = "" if covered else _money(item["price_minor"])  # A covered quote has no price.
    if covered:
        value = (
            "Covered by your package; reception will deduct the session at your visit"
            if english
            else "مغطاة بالباقة، والريسبشن هيخصم الجلسة عند الزيارة"
        )
    elif english:
        value = f"{price} {item.get('currency', 'EGP')}"
        if unverified:
            value += " (reception needs to verify package eligibility)"
    else:
        value = f"{_arabic_digits(price)} جنيه"
        if unverified:
            value += " (تغطية الباقة تحتاج تأكيد الريسبشن)"
    device = f" ({item['device_name']})" if item.get("device_name") else ""
    return f"- {item['service_name']}{device}: {value}"


def _total_text(quotes: list, language: str) -> str | None:
    """What several services of one quote cost together, counted as the proposal counts it.

    Only when each service stands there once: a service on two devices is a choice, not a sum.
    """
    if len(quotes) < 2 or len({quote.get("service_ref") for quote in quotes}) != len(quotes):
        return None
    priced = [quote for quote in quotes if quote.get("package_coverage") != "covered"]
    if not priced or any(quote.get("currency") != "EGP" or quote.get("price_minor") is None for quote in priced):
        return None
    english = language == "en"
    amount = _money(sum(quote["price_minor"] for quote in priced))
    text = f"{amount} EGP" if english else f"{_arabic_digits(amount)} جنيه"
    if len(priced) < len(quotes):
        text += " for the services not covered by a package" if english else " للخدمات غير المغطاة بباقة"
    if any(quote["package_coverage"] == "unknown" and quote.get("customer_has_package", True) for quote in priced):
        text += " (reception needs to verify package eligibility)" if english else " (تغطية الباقة تحتاج تأكيد الريسبشن)"
    return text


def _device_names(db, workspace) -> dict:
    from app.models.clinic_inventory import ClinicLaserDevice

    devices = db.scalars(select(ClinicLaserDevice).where(ClinicLaserDevice.workspace_id == workspace.id))
    return {ref("device", device): device.name for device in devices}


def _service_names(db, workspace) -> dict:
    from app.models.service import Service

    return {ref("service", row): row.name for row in db.scalars(select(Service).where(Service.workspace_id == workspace.id))}


def _branch_names(db, workspace) -> dict:
    from app.models.branch import Branch

    return {ref("branch", row): row.name for row in db.scalars(select(Branch).where(Branch.workspace_id == workspace.id))}


def _services_asked(requests) -> set:
    """The services that this turn priced or planned."""
    return {
        item.get("service_ref")
        for name, args, _result in requests
        if name in {"quote_services", "plan_booking"}
        for item in args.get("items") or args.get("service_items") or []
    }


def _doctor_names(db, workspace) -> dict:
    from app.models.doctor import Doctor
    from app.models.staff import Staff

    rows = db.execute(
        select(Doctor, Staff).join(Staff, Doctor.staff_id == Staff.id).where(Doctor.workspace_id == workspace.id)
    )
    return {ref("doctor", doctor): f"{staff.first_name} {staff.last_name}" for doctor, staff in rows}


def _names_that_tell_apart(db, workspace, lookups) -> list[str]:
    """For each lookup of free times, the names of the service, doctor or branch that the others do not share."""
    asked = [[args.get(key) for key in ("service_ref", "doctor_ref", "branch_ref")] for args in lookups]
    if all(one == asked[0] for one in asked):
        return [""] * len(asked)
    names = _service_names(db, workspace) | _branch_names(db, workspace) | _doctor_names(db, workspace)
    differ = [len(set(column)) > 1 for column in zip(*asked, strict=True)]
    return [
        " ".join(names.get(key, "") for key, tells in zip(one, differ, strict=True) if key and tells) or "*" for one in asked
    ]


def _with_proposal_terms(requests, terms):
    """A service in the shown proposal has the price and coverage of that proposal.

    An earlier quote may differ: the clinic may have changed the price since, and coverage
    depends on the date that the plan has chosen.
    A quote for another service, or for another device or doctor, keeps its own price.
    """
    agreed = {line["service_ref"]: line for line in terms.get("items") or [terms]}

    def settle(quote):
        line = agreed.get(quote["service_ref"])
        if (
            line is None
            or quote["device_ref"] not in (None, line["device_ref"])
            or quote["doctor_ref"] not in (None, terms["doctor_ref"])
        ):
            return quote
        price = None if line["coverage"] == "covered" else line["price_minor"]
        settled = {**quote, "price_minor": price, "package_coverage": line["coverage"], "in_proposal": True}
        if not terms.get("items"):
            settled["duration_minutes"] = terms["duration_minutes"]
        return settled

    settled = []
    for name, args, result in requests:
        quotes = (result.get("data") or {}).get("quotes") or []
        # The same service twice is a choice of devices, each with its own price.
        if name == "quote_services" and len({quote["service_ref"] for quote in quotes}) == len(quotes):
            result = {**result, "data": {**(result.get("data") or {}), "quotes": [settle(quote) for quote in quotes]}}
        settled.append((name, args, result))
    return settled


def _quoted_services_text(db, workspace, quotes: list, language: str) -> str | None:
    """One line per service, or per device of it. One service alone on several devices is a choice."""
    if len(quotes) > 1 and len({quote.get("service_ref") for quote in quotes}) == 1:
        return None
    return _prices_text(db, workspace, quotes, language)


def _prices_text(db, workspace, quotes: list, language: str) -> str | None:
    if not quotes or any(
        quote.get("currency") != "EGP"
        or (quote.get("price_minor") is None) != (quote.get("package_coverage") == "covered")
        for quote in quotes
    ):
        return None
    devices = _device_names(db, workspace)
    return "\n".join(
        _multi_item_line(
            {**quote, "coverage": quote["package_coverage"], "device_name": devices.get(quote["device_ref"])}, language
        )
        for quote in quotes
    )


# BL-A26: a fixed sentence cannot know who reads it, so it fits a woman and a man.
_HOW_TO_CONFIRM = "الحجز بيتأكد بس بالضغط على زر «تأكيد الحجز»."


# The booking details must fit in one WhatsApp message with a button. The whole note is saved.
_NOTE_LENGTH = 200


def _note_line(terms: dict, language: str) -> list[str]:
    """BL-A28: the customer sees the note that reception will read, such as whose visit it is.

    The model wrote it, so it passes the test of the model's other words or is not shown.
    """
    note = " ".join((terms.get("customer_note") or "").split())
    names = {
        line.get(named) or ""
        for line in [terms, *(terms.get("items") or [])]
        for named in ("service_name", "branch_name", "doctor_name", "device_name")
    }
    words = note
    for name in sorted(names - {""}, key=len, reverse=True):
        words = words.replace(name, "")  # The clinic's own names may hold a digit, and one can be inside another.
    if not note or _UNGROUNDED_VALUE.search(words) or _SYSTEM_WORD.search(words) or "{" in words or "}" in words:
        return []
    note = note if len(note) <= _NOTE_LENGTH else f"{note[:_NOTE_LENGTH].rstrip()}…"
    return [f"Note for reception: {note}" if language == "en" else f"ملاحظة للاستقبال: {note}"]


def _multi_proposal_block(terms: dict, language: str) -> str:
    """One appointment, every service listed equally (MS-01), coverage per service."""
    english = language == "en"
    lines = [_multi_item_line(item, language) for item in terms["items"]]
    doctor = terms.get("doctor_name") or ("To be assigned" if english else "غير محدد")
    day = _local_day(terms["local_date"], language)
    clock = _local_time(terms["local_time"], language)
    duration = str(terms["duration_minutes"])
    due = terms["customer_due_minor"]
    has_due = any(item.get("coverage") != "covered" for item in terms["items"])
    if english:
        body = [
            "Proposed booking details (one appointment):",
            "Services:",
            *lines,
            f"Branch: {terms['branch_name']}",
            f"Doctor: {doctor}",
            f"Date and time: {day} at {clock}",
            f"Duration: {duration} minutes",
        ]
        if has_due:
            body.append(f"Total for services not covered by a package: {_money(due)} {terms.get('currency', 'EGP')}")
        body.extend(_note_line(terms, language))
        body.append("Select “Confirm booking” to book this appointment.")
        return "\n".join(body)
    body = [
        "تفاصيل الحجز المقترح (موعد واحد):",
        "الخدمات:",
        *lines,
        f"الفرع: {terms['branch_name']}",
        f"الطبيب: {doctor}",
        f"الموعد: {day} الساعة {clock}",
        f"المدة: {_arabic_digits(duration)} دقيقة",
    ]
    if has_due:
        body.append(f"إجمالي الخدمات غير المغطاة بباقة: {_arabic_digits(_money(due))} جنيه")
    body.extend(_note_line(terms, language))
    body.append(_HOW_TO_CONFIRM)
    return "\n".join(body)


def _proposal_block(terms: dict, language: str) -> str:
    if terms.get("items"):
        return _multi_proposal_block(terms, language)
    english = language == "en"
    service = terms["service_name"]
    branch = terms["branch_name"]
    doctor = terms.get("doctor_name") or ("غير محدد" if not english else "To be assigned")
    # Only a chosen device is named. "Not required" beside a laser session reads as laser without a device.
    device = terms.get("device_name")
    day = _local_day(terms["local_date"], language)
    clock = _local_time(terms["local_time"], language)
    duration = str(terms["duration_minutes"])
    price = _money(terms["customer_due_minor"])
    if not english:
        duration = _arabic_digits(duration)
        price = _arabic_digits(price)
        price_text = (
            "مغطاة بالباقة"
            if terms.get("coverage") == "covered"
            else f"{price} جنيه"
        )
        return "\n".join(
            [
                "تفاصيل الحجز المقترح:",
                f"الخدمة: {service}",
                f"الفرع: {branch}",
                f"الطبيب: {doctor}",
                *([f"الجهاز: {device}"] if device else []),
                f"الموعد: {day} الساعة {clock}",
                f"المدة: {duration} دقيقة",
                f"السعر: {price_text}",
                f"التغطية: {_coverage_label(terms, language)}",
                *_note_line(terms, language),
                _HOW_TO_CONFIRM,
            ]
        )
    price_text = (
        "Covered by package"
        if terms.get("coverage") == "covered"
        else f"{price} {terms.get('currency', 'EGP')}"
    )
    return "\n".join(
        [
            "Proposed booking details:",
            f"Service: {service}",
            f"Branch: {branch}",
            f"Doctor: {doctor}",
            *([f"Device: {device}"] if device else []),
            f"Date and time: {day} at {clock}",
            f"Duration: {duration} minutes",
            f"Price: {price_text}",
            f"Coverage: {_coverage_label(terms, language)}",
            *_note_line(terms, language),
            "Select “Confirm booking” to book this appointment.",
        ]
    )


def _proposal_for_ref(db, workspace_id, conversation_id, patient_id, proposal_ref):
    rows = db.scalars(
        select(V3BookingProposal).where(
            V3BookingProposal.workspace_id == workspace_id,
            V3BookingProposal.conversation_id == conversation_id,
            V3BookingProposal.patient_id == patient_id,
        )
    ).all()
    return next((row for row in rows if ref("proposal", row) == proposal_ref), None)


def _proposal_for_plan_result(db, workspace, conversation, patient, result):
    if result["outcome"] != "ok" or not result.get("data"):
        return None
    data = result["data"].get("proposal") or {}
    proposal_ref = data.get("proposal_ref")
    if not proposal_ref:
        return None
    proposal = _proposal_for_ref(
        db, workspace.id, conversation.id, patient.id, proposal_ref
    )
    if proposal is None or proposal.status != "ready_for_approval":
        return None
    return proposal


def _found_nothing_free(result):
    """A full or closed day. Any other refusal, such as a doctor who never does it, is another answer."""
    code = (result.get("error") or {}).get("code")
    return result["outcome"] == "not_available" and code in {"no_availability", "outside_hours"}


def _days_checked(args, result, now):
    """The first and the last day that a lookup covered, resolved as the lookup resolved them."""
    asked, time, zone = args.get("date_range"), args.get("requested_time"), result["data"]["timezone"]
    # An exact time outside the working hours of its day ends the lookup before the other days.
    ended = (result.get("error") or {}).get("code") == "outside_hours" and not (
        isinstance(time, dict) and time.get("kind") in {"before", "after", "between"}
    )
    if asked is None or (ended and args.get("requested_date") is not None):
        day = resolve_requested_date(args["requested_date"], now=now, timezone_name=zone)
        return day, day
    if asked.get("kind") == "from_today":
        today = now.astimezone(ZoneInfo(zone)).date()
        return today, today + timedelta(days=asked["days"] - 1)
    return date.fromisoformat(asked["start_date"]), date.fromisoformat(asked["end_date"])


def _span(first, last, language):
    first, last = (_local_day(day.isoformat(), language) for day in (first, last))
    return f"{first} to {last}" if language == "en" else f"من {first} لحد {last}"


def _windows_text(claims, requests, language, now) -> tuple[str | None, Claim]:
    """OD-25: every free window that was found, by day. Each claim is one lookup.

    Two lookups let one reply show today and the same weekday of next week. They must differ
    only in their days here, because the list names no branch, service, doctor or device. A lookup
    that found nothing says so for its days, and a list that leaves out some of the checked days
    says which days were checked. Without a text, the second value is the claim that could not
    be shown.
    """
    english = language == "en"
    days = {}
    empty = {}
    looked = set()
    more = False
    asked = set()
    for claim in claims:
        if type(claim.source) is not int or not 0 <= claim.source < len(requests):
            return None, claim
        name, args, result = requests[claim.source]
        asked.add(tuple(args.get(key) for key in ("service_ref", "branch_ref", "doctor_ref", "device_ref")))
        if name != "find_availability" or len(asked) != 1:
            return None, claim
        if _found_nothing_free(result):
            checked = _days_checked(args, result, now)
            text = "nothing free" if english else "مفيش مواعيد فاضية"
            if args.get("requested_time") is not None:
                text += " at the requested time" if english else " في الوقت المطلوب"
            empty[checked] = text
            more = more or checked[0] != checked[1]
            continue
        windows = (result.get("data") or {}).get("dynamic_windows") or []
        if result["outcome"] != "ok" or not windows:
            return None, claim
        for window in windows:
            start = _local_time(window["start_local"], language)
            end = _local_time(window["end_local"], language)
            days.setdefault(window["local_date"], {})[f"{start}–{end}"] = None
        if result["data"].get("next_cursor"):
            more = True  # A page ends after three dates, and the later ones are not shown.
        elif not (args.get("date_range") or {}).get("cursor"):
            # A later page lists only its own dates, and those of the page before it are free too.
            first, last = _days_checked(args, result, now)
            if len({window["local_date"] for window in windows}) <= (last - first).days:
                looked.add((first, last))
                more = True
    comma = ", " if english else "، "
    shown = {day: f"{_local_day(day, language)}: {comma.join(spans)}" for day, spans in days.items()}
    for (first, last), text in empty.items():
        day = first.isoformat()
        if first != last:
            shown[f"{day} {last}"] = f"{_span(first, last, language)}: {text}"
        elif day not in days:
            shown[day] = f"{_local_day(day, language)}: {text}"
    lines = [line for _day, line in sorted(shown.items())]
    if days:
        lines.append(_SESSION_END["en" if english else "ar"])
    for first, last in sorted(looked):
        lines.append(f"We looked at {_span(first, last, language)}." if english else f"شفنا {_span(first, last, language)}.")
    if more:
        lines.append(_LATER_DAYS["en" if english else "ar"])
    return "\n".join(lines), claims[0]


_LATER_DAYS = {"ar": "ونقدر نشوف كمان الأيام اللي بعدها.", "en": "We can check the later days too."}


def _asked_again_for_more_days(claims, requests):
    """The claims, and beside a lookup that found nothing the later one that found times for the same question.

    When the first day is full, the model looks up more days and may still name the first lookup. The
    customer then reads that nothing is free under words that say when it is. Only the days may differ:
    another hour, branch or doctor is another question, and its answer is not this one's.
    """
    questions = ("service_ref", "branch_ref", "doctor_ref", "device_ref", "requested_time")
    shown = {claim.source for claim in claims}
    more = []
    for claim in claims:
        if type(claim.source) is not int or not 0 <= claim.source < len(requests):
            return claims
        name, args, result = requests[claim.source]
        if name != "find_availability" or not _found_nothing_free(result):
            continue
        later = [
            index for index, (other, asked, found) in enumerate(requests)
            if index > claim.source and other == name and (found.get("data") or {}).get("dynamic_windows")
            and all(asked.get(key) == args.get(key) for key in questions)
            # After a decline the search is about the other devices.
            and bool(asked.get("package_device_declined")) == bool(args.get("package_device_declined"))
        ]
        if later and not shown.intersection(later):
            shown.add(later[-1])
            more.append(replace(claim, source=later[-1]))
    return [*claims, *more]


def _windows_shown(claims, requests, db, workspace, language, now, text) -> tuple[list[str] | None, str | None]:
    """The free times of these lookups for each {{window}} of the text, or None and what is wrong.

    One {{window}} shows them all, and one for each lookup shows each its own. Lookups may also
    differ in their branch. Then code writes the name of the branch over its times, unless the text
    did it. So a time never stands without its branch, or under the name of another branch or day.
    """

    def asked(claim, *keys):
        return tuple(requests[claim.source][1].get(key) for key in keys)

    def listed(some):
        value, wrong = _windows_text(some, requests, language, now)
        return value, None if value else _claim_problem(wrong, requests)

    placeholder = _PLACEHOLDERS["window"]
    pieces = text.split(placeholder)
    if len(pieces) == 2:
        claims = _asked_again_for_more_days(claims, requests)
    placed = len(pieces) - 1 == len(claims) > 1 and len({claim.source for claim in claims}) == len(claims)
    groups = {}
    if all(
        type(claim.source) is int and 0 <= claim.source < len(requests) and requests[claim.source][0] == "find_availability"
        for claim in claims
    ) and len({asked(claim, "service_ref", "doctor_ref", "device_ref") for claim in claims}) == 1:
        for claim in claims:
            groups.setdefault(*asked(claim, "branch_ref"), []).append(claim)
    branches = _branch_names(db, workspace) if len(pieces) > 1 or len(groups) > 1 else {}
    today = now.astimezone(resolve_timezone(workspace, None)).date()

    def headings():
        looked = [_days_shown(*requests[claim.source][1:], now) for claim in claims]
        return numbers.headings(pieces, branches.values(), today, set().union(*looked))

    def without_the_free_day(heading, some):
        """Whether the text calls a day free right over these lookups, and they have no time on it."""
        free = {
            date.fromisoformat(window["local_date"])
            for claim in some for window in (requests[claim.source][2].get("data") or {}).get("dynamic_windows") or []
        }
        return any(free.isdisjoint(dates) for dates in heading.free)

    if len(groups) < 2 or not groups.keys() <= branches.keys():
        value, wrong = listed(claims)
        if value is None:  # Lookups that no list can hold.
            return None, wrong
        if not placed:
            # Over one list only the full name of another branch counts. One word of it can be any word.
            (heading,) = headings() if len(pieces) == 2 else [None]
            name = branches.get(*asked(claims[0], "branch_ref"))
            if heading and (
                name and heading.written - heading.without and name not in heading.written or without_the_free_day(heading, claims)
            ):
                return None, (
                    f"The free times of result {claims[0].source} would stand under another branch, or under a day that has"
                    " none in them. Name in the claim the result that holds the times of that day and branch."
                )
            return [value], None

    texts = []
    for some in [[claim] for claim in claims] if placed else groups.values():
        value, wrong = listed(some)
        if value is None:
            return None, wrong
        texts.append(value)
    if placed:
        for index, (claim, heading) in enumerate(zip(claims, headings(), strict=True)):
            name = branches.get(*asked(claim, "branch_ref"))
            days = _days_shown(*requests[claim.source][1:], now)
            if (
                any(name and said and name not in said for said in heading.names)
                or any(dates and not dates & days for dates in heading.dates)
                or without_the_free_day(heading, [claim])
            ):
                return None, (
                    f"The free times of result {claim.source} would stand under another branch or day."
                    f" Write each {placeholder} under its own, and the claims in the same order."
                )
            if len(groups) > 1 and heading.written != {name}:
                texts[index] = f"{name}:\n{texts[index]}"
    else:
        (heading,) = headings() if len(pieces) == 2 else [None]
        if heading and without_the_free_day(heading, claims):
            return None, "The text calls a day free over {{window}}, and no result in its claims has a time on that day."
        texts = [f"{branches[branch]}:\n{value}" for branch, value in zip(groups, texts, strict=True)]
    for sentence in (_SESSION_END, _LATER_DAYS):
        sentence = sentence["en" if language == "en" else "ar"]
        last = max((index for index, value in enumerate(texts) if sentence in value), default=0)
        for index in range(last):
            texts[index] = "\n".join(line for line in texts[index].split("\n") if line != sentence)
    return texts if placed else ["\n\n".join(texts)], None


def _days_shown(args, result, now):
    """Every day that a lookup speaks of: those it checked, and those it found free."""
    first, last = _days_checked(args, result, now)
    windows = (result.get("data") or {}).get("dynamic_windows") or []
    return {first + timedelta(days=ahead) for ahead in range((last - first).days + 1)} | {
        date.fromisoformat(window["local_date"]) for window in windows
    }


# Facts that one reply may take from several results of the turn, such as the prices of two
# services that were quoted one after the other.
_TOGETHER = {"price", "duration", "clinic_info"}


def _together_texts(kind, claims, requests, db, workspace, language) -> list[str] | None:
    """One text for each of several claims, or None when the results do not belong together.

    Every text names its service, so it stays right wherever the reply puts it.
    """
    sources = [claim.source for claim in claims]
    if len(set(sources)) != len(sources) or not all(
        type(source) is int and 0 <= source < len(requests) and requests[source][2]["outcome"] == "ok"
        for source in sources
    ):
        return None
    results = [requests[source] for source in sources]
    tool = "search_clinic_knowledge" if kind == "clinic_info" else "quote_services"
    if any(name != tool for name, _args, _result in results):
        return None
    if kind == "clinic_info":
        found = [
            [item for item in result["data"].get("items") or [] if item.get("kind") == "clinic_info"]
            for _name, _args, result in results
        ]
        if any(len(items) != 1 for items in found) or len({items[0]["ref"] for items in found}) != len(found):
            return None
        # Each text keeps its words. The name says which service it is about.
        return [f"{items[0]['name']}:\n{items[0]['summary']}" for items in found]
    listed = [result["data"].get("quotes") or [] for _name, _args, result in results]
    quotes = [quote for of_one in listed for quote in of_one]
    if len({(quote["service_ref"], quote["device_ref"]) for quote in quotes}) != len(quotes):
        return None
    text = (_quoted_services_text if kind == "price" else _durations_text)(db, workspace, quotes, language)
    lines = iter(text.split("\n") if text else ())  # One line for each quote, in the same order.
    return ["\n".join(islice(lines, len(of_one))) for of_one in listed] if text else None


def _claim_value(claim, requests, db, workspace, conversation, patient, language, now):
    if type(claim.source) is not int or not 0 <= claim.source < len(requests):
        return None, None, None, False
    name, _args, result = requests[claim.source]
    data = result.get("data") or {}
    if claim.kind == "price":
        if name == "quote_services" and result["outcome"] == "ok":
            quotes = data.get("quotes") or []
            if len(quotes) == 1 and quotes[0].get("in_proposal") and quotes[0]["package_coverage"] == "covered":
                return "Covered by package" if language == "en" else "مغطاة بالباقة", None, None, False
            if len(quotes) > 1:
                return _quoted_services_text(db, workspace, quotes, language), None, None, False
            if (
                len(quotes) != 1
                or quotes[0].get("currency") != "EGP"
                or quotes[0].get("package_coverage") == "covered"
                or quotes[0].get("price_minor") is None
            ):
                return None, None, None, False
            price = _money(quotes[0]["price_minor"])
            return f"{price} EGP" if language == "en" else f"{_arabic_digits(price)} جنيه", None, None, False
        if name == "plan_booking":
            proposal = _proposal_for_plan_result(db, workspace, conversation, patient, result)
            if proposal is None:
                return None, None, None, False
            terms = proposal.terms
            if terms.get("items"):
                lines = [_multi_item_line(item, language) for item in terms["items"]]
                return "\n".join(lines), proposal, None, False
            value = (
                "مغطاة بالباقة"
                if terms.get("coverage") == "covered" and language != "en"
                else "Covered by package"
                if terms.get("coverage") == "covered"
                else f"{_arabic_digits(_money(terms['customer_due_minor']))} جنيه"
                if language != "en"
                else f"{_money(terms['customer_due_minor'])} {terms.get('currency', 'EGP')}"
            )
            return value, proposal, None, False
        return None, None, None, False

    if claim.kind == "total":
        priced = name == "quote_services" and result["outcome"] == "ok"
        return (_total_text(data.get("quotes") or [], language) if priced else None), None, None, False

    if claim.kind == "coverage" and name == "quote_services" and result["outcome"] == "ok":
        quotes = data.get("quotes") or []
        if len(quotes) != 1:
            return None, None, None, False
        coverage = quotes[0].get("package_coverage")
        if coverage == "covered":
            return (
                "مغطاة بباقة، والريسبشن هيخصم الجلسة من الباقة عند الزيارة"
                if language != "en"
                else "Covered by your package; reception will deduct the session at your visit",
                None,
                None,
                False,
            )
        if coverage == "unknown":
            return (
                "تغطية الباقة تحتاج تأكيد الريسبشن"
                if language != "en"
                else "Reception needs to verify package eligibility",
                None,
                None,
                False,
            )
        if coverage == "not_covered":
            return (
                "غير مغطاة بباقة سارية"
                if language != "en"
                else "Not covered by an active package",
                None,
                None,
                False,
            )
        return None, None, None, False

    if claim.kind == "clinic_info":
        # Approved clinic text, word for word. One claim stands for one text.
        if name != "search_clinic_knowledge" or result["outcome"] != "ok":
            return None, None, None, False
        found = [item for item in data.get("items") or [] if item.get("kind") == "clinic_info"]
        return (found[0]["summary"] if len(found) == 1 else None), None, None, False

    # Lists of verified facts. A price here is an offer's own price, never what is
    # left to pay on a package the customer owns.
    if claim.kind in {"branch_info", "branch_hours"}:
        if name != "search_clinic_knowledge" or result["outcome"] != "ok":
            return None, None, None, False
        wanted = "branch" if claim.kind == "branch_info" else "hours"
        texts = [item["summary"] for item in data.get("items") or [] if item.get("kind") == wanted]
        # Only a name means that nothing is saved. That answers nothing alone, and is said beside other branches.
        if not any("\n" in text for text in texts):
            return None, None, None, False
        missing = "not saved" if language == "en" else "مش متسجل عندنا"
        texts = [text if "\n" in text else f"{text}: {missing}" for text in texts]
        return "\n\n".join(texts), None, None, False

    if claim.kind == "duration":
        value = None
        if name == "quote_services" and result["outcome"] == "ok":
            value = _durations_text(db, workspace, data.get("quotes") or [], language)
        return value, None, None, False

    if claim.kind in {"packages", "package_offers", "pulse_balances", "appointments"}:
        value = None
        if result["outcome"] == "ok" and name == "get_package_status":
            if claim.kind == "packages":
                value = _packages_text(db, workspace, data.get("packages") or [], language)
            elif claim.kind == "package_offers":
                value = _package_offers_text(db, workspace, data.get("offers") or [], language)
            elif claim.kind == "pulse_balances":
                value = _pulse_balances_text(db, workspace, data.get("pulse_balances") or [], language)
        elif result["outcome"] == "ok" and name == "list_appointments" and claim.kind == "appointments":
            just_confirmed = {
                done["data"]["appointment_ref"]
                for call, _, done in requests
                if call == "confirm_attendance" and done["outcome"] == "ok"
            }
            now_local = now.astimezone(ZoneInfo(data["timezone"])).strftime("%Y-%m-%dT%H:%M")
            value = _appointments_text(
                data.get("appointments") or [], _args["max_results"], language, just_confirmed, now_local
            )
        return value, None, None, False

    if claim.kind == "clarification":
        if (
            name == "find_availability"
            and result["outcome"] == "needs_clarification"
            and data.get("resolution", {}).get("status") == "clarify_period"
        ):
            return _clarification_prompt(data["resolution"].get("candidate_times", [])), None, None, False
        return None, None, None, False

    if claim.kind == "device_options":
        if name == "find_availability" and result["outcome"] == "needs_choice":
            return _device_options_text(data.get("device_options"), language), None, None, False
        if name == "quote_services" and result["outcome"] == "ok":
            # OD-08a / BL-A13: compatible devices with their verified prices,
            # e.g. the remaining devices after the customer declined the package one.
            return _quote_device_options(db, workspace, data.get("quotes"), language), None, None, False
        return None, None, None, False

    if claim.kind in {"date", "time"} and name == "find_availability" and result["outcome"] == "ok":
        exact = data.get("exact_slot") or {}
        if exact:
            value = exact.get("local_date") if claim.kind == "date" else exact.get("local_start")
            if value:
                return (
                    _local_day(value, language)
                    if claim.kind == "date"
                    else _local_time(value, language),
                    None,
                    None,
                    False,
                )
        windows = data.get("dynamic_windows") or []
        if windows:
            window = windows[0]
            value = window.get("local_date") if claim.kind == "date" else window.get("start_local")
            if value:
                return (
                    _local_day(value, language)
                    if claim.kind == "date"
                    else _local_time(value, language),
                    None,
                    None,
                    False,
                )
        return None, None, None, False

    if name == "plan_booking" and claim.kind in {
        "date",
        "time",
        "branch",
        "doctor",
        "device",
        "coverage",
    }:
        proposal = _proposal_for_plan_result(db, workspace, conversation, patient, result)
        if proposal is None:
            return None, None, None, False
        terms = proposal.terms
        if claim.kind == "date":
            return _local_day(terms["local_date"], language), proposal, None, False
        if claim.kind == "time":
            return _local_time(terms["local_time"], language), proposal, None, False
        if claim.kind == "branch":
            return terms["branch_name"], proposal, None, False
        if claim.kind == "doctor":
            return terms.get("doctor_name") or ("غير محدد" if language != "en" else "To be assigned"), proposal, None, False
        if claim.kind == "device":
            return terms.get("device_name") or ("غير مطلوب" if language != "en" else "Not required"), proposal, None, False
        if terms.get("items"):
            return None, None, None, False  # coverage is per service in the proposal block
        return _coverage_label(terms, language), proposal, None, False

    if claim.kind == "booking_confirmed" and name == "execute_proposal":
        if (
            result["outcome"] != "ok"
            or (data.get("execution_status") not in {"executed", "already_executed"})
        ):
            return None, None, None, False
        proposal_ref = _args.get("proposal_ref")
        proposal = _proposal_for_ref(
            db, workspace.id, conversation.id, patient.id, proposal_ref
        )
        if proposal is None or proposal.status != "executed" or proposal.appointment_id is None:
            return None, None, None, False
        text = "تم تأكيد الحجز" if language != "en" else "Your booking is confirmed"
        return text, None, proposal, proposal.confirmation_message_id is not None

    return None, None, None, False


def _claim_problem(claim, requests) -> str:
    """Why a claim has no value, in words that name the claim and what its result holds."""
    if type(claim.source) is not int or not 0 <= claim.source < len(requests):
        return f"Claim {claim.kind} points at no tool result of this turn."
    name, _args, result = requests[claim.source]
    held = f"{name}, outcome {result['outcome']}"
    if claim.kind == "window" and _found_nothing_free(result):
        held += ". Lookups shown together may differ only in their days or their branch: say this one in words, without the claim"
    elif claim.kind == "window" and name == "find_availability" and result["outcome"] != "ok":
        held += ". It holds no free times: follow its own summary"
    elif claim.kind == "window" and name == "find_availability" and (result.get("data") or {}).get("exact_slot"):
        held += ". It holds one exact time: "
        held += "write its day and hour yourself" if settings.agent_v3_model_writes_numbers else "use {{date}} and {{time}}"
    elif claim.kind == "window" and name == "find_availability":
        held += ". Lookups shown together may differ only in their days or their branch"
    elif claim.kind in {"price", "total"} and name == "quote_services" and result["outcome"] == "ok":
        quotes = (result.get("data") or {}).get("quotes") or []
        services = [quote["service_ref"] for quote in quotes]
        if len(services) > 1 and len(set(services)) == 1:
            held += ". It holds one service on several devices: "
            held += (
                "a package covers one of them, so quote each device in a call of its own"
                if any(quote["package_coverage"] == "covered" for quote in quotes)
                else "use {{device_options}}"
            )
        elif claim.kind == "total":
            held += ". A total needs one quote with every service once, and at least one that no package covers"
    if name == "search_clinic_knowledge":
        kinds = sorted({item["kind"] for item in (result.get("data") or {}).get("items") or []})
        held += f", items: {', '.join(kinds) or 'none'}"
        if "doctor" in kinds:
            held += ". Facts about a doctor need no claim: say them in words"
    problem = f"Claim {claim.kind} has no value in result {claim.source} ({held})."
    if len(requests) > 1:
        listed = ", ".join(f"{index} {request[0]}" for index, request in enumerate(requests))
        problem += f" The results of this turn: {listed}."
    return problem


def _one_name(reply):
    """The reply with one name for each fact, so that a former name is not an error, and one name for Sunday."""

    def named(match):
        return "{{" + _FORMER_NAMES.get(match[1], match[1]) + "}}"

    return replace(
        reply,
        text=_PLACEHOLDER.sub(named, reply.text).replace(SUNDAY_TOO, ""),
        claims=tuple(
            replace(
                claim,
                kind=_FORMER_NAMES.get(claim.kind, claim.kind),
                placeholder=_PLACEHOLDER.sub(named, claim.placeholder),
            )
            if isinstance(claim, Claim)
            else claim
            for claim in reply.claims
        ),
    )


def _at_their_results(reply, requests):
    """The reply with each claim at the result that can hold its fact.

    The model counts the results, and may count wrong. A claim that names a result from which no claim
    can come, such as get_customer_context, moves to the one result of the turn that can hold its fact.
    Claims of one kind that are as many as the results that can hold it stand for all of these, so when
    one of them names another result they move there in their order. When the turn leaves a doubt, or
    another claim names that result already, nothing moves and the claim is refused as before.
    """
    ran = [name for name, _args, _result in requests]
    results = [result for _name, _args, result in requests]
    claims = list(reply.claims)
    for kind in (*_TOGETHER, "window"):
        same = [index for index, claim in enumerate(claims) if isinstance(claim, Claim) and claim.kind == kind]
        named = [claims[index].source for index in same]
        holding = sources_of(kind, ran, results)
        if 1 < len(same) == len(holding) == len(set(named)) and all(type(source) is int for source in named) and (
            not set(named) <= set(holding)
        ):
            # Each value says its service, branch or day itself, so none can stand for another one.
            at = dict(zip(sorted(named), holding, strict=True))
            for index in same:
                claims[index] = replace(claims[index], source=at[claims[index].source])
    for index, claim in enumerate(claims):
        if not isinstance(claim, Claim) or type(claim.source) is not int or not 0 <= claim.source < len(requests):
            continue
        source = only_source(claim.kind, ran, results) if holds_no_claim(ran[claim.source]) else None
        if source is None or any(
            isinstance(other, Claim) and (other.kind, other.source) == (claim.kind, source) for other in claims
        ):
            continue
        claims[index] = replace(claim, source=source)
    return replace(reply, claims=tuple(claims))


def _has_system_word(db, workspace, text):
    """Whether text for a customer holds a word that only a system writes, such as service_name.

    This looks at the form and never at the meaning. A name that the clinic itself wrote with an
    underscore is not one.
    """
    text = _EMPHASIS.sub(r"\1", _PLACEHOLDER.sub("x", text).replace(workspace.name, ""))
    if not _SYSTEM_WORD.search(text):
        return False
    from app.models.patient_package import PatientPackage
    from app.models.staff import Staff

    for name in _saved_names(db, workspace, "_", PatientPackage.name, Staff.first_name, Staff.last_name):
        text = text.replace(name, "")
    return bool(_SYSTEM_WORD.search(text))


def _saved_names(db, workspace, holding="", *more):
    """What this clinic calls its services, branches and devices, and the names in these columns too."""
    from app.models.branch import Branch
    from app.models.clinic_inventory import ClinicLaserDevice
    from app.models.service import Service

    for named in (Service.name, Branch.name, ClinicLaserDevice.name, *more):
        yield from db.scalars(
            select(named).where(named.class_.workspace_id == workspace.id, named.contains(holding, autoescape=True))
        )


def _without_names(db, workspace, text):
    """The text with a blank for every name of the clinic that may hold a digit, at the same length.

    A name that the clinic saved may hold a digit. Its Latin word with a digit («CO2», «4D») is a
    name wherever it stands, because a customer hears the short form. A number with a unit
    («30min») is not, and a bare number is a value except inside the whole name. A name that
    begins or ends with a number never excuses it: «6 جلسات» can be a count and «6 أكتوبر» a date.
    A package of a patient is no name here, because it often says how many sessions it has.
    """
    text = text.translate(_ASCII_DIGITS)
    names = set()
    for name in _saved_names(db, workspace):
        name = name.translate(_ASCII_DIGITS).casefold()
        words = re.findall(r"[^\W_]+", name)
        names.update(word for word in words if re.fullmatch(r"[a-z]+[0-9][a-z0-9]*|[0-9]+[a-z]", word))
        if words and not words[0][0].isdecimal() and not words[-1].isdecimal():
            names.add(name)
    for name in sorted(names, key=len, reverse=True):
        # An Arabic article or preposition may stand right before a name, and nothing right after it.
        text = re.sub(
            rf"(?<![0-9a-z]){re.escape(name)}(?!\w)", lambda match: " " * len(match[0]), text, flags=re.IGNORECASE
        )
    return text


def _holds_a_value(db, workspace, text):
    """Whether text for a customer holds a number or a currency that no claim put there."""
    return bool(_UNGROUNDED_VALUE.search(text) and _UNGROUNDED_VALUE.search(_without_names(db, workspace, text)))


def _evidence(requests, db, *, workspace, conversation, patient, now):
    """Every number that the results of this turn hold, for the check of what the model wrote itself.

    What code writes as a block (free times, addresses, opening hours, the clinic's own text) is
    left to its claim, except the hours inside a free window.
    """
    devices = _device_names(db, workspace)
    services = _service_names(db, workspace)
    balances = _balances_are_local(db, workspace)
    local = now.astimezone(resolve_timezone(workspace, None))
    doctors = _doctor_names(db, workspace)
    lookups = [args for name, args, _result in requests if name == "find_availability"]
    whose = iter(_names_that_tell_apart(db, workspace, lookups))
    known = numbers.Evidence(
        today=local.date(),
        services=tuple(services.values()),
        doctors=tuple(doctors.values()),
    )

    def label(service, device):
        return f"{service} ({device})" if device else service

    def says_enough(coverage, line, lines):
        """BL-A16: a covered service has no price, and in a list the price of a package owner has the note of {{price}}."""
        return coverage != "covered" and (
            coverage != "unknown" or len(lines) == 1 or not line.get("customer_has_package", True)
        )

    def visit(appointment):
        """A visit that is cancelled, moved or over is left to {{appointments}}, which says so."""
        day, start = date.fromisoformat(appointment["local_date"]), numbers.minutes_of(appointment["local_start"])
        if appointment["status"] in _COMING_STATUS and (day.isoformat(), start) >= (local.date().isoformat(), local.hour * 60):
            known.visits.append((day, start, " + ".join(item["service_name"] for item in appointment["services"])))

    def packages(rows):
        for row in rows if balances else ():
            known.titles.add(row["name"])
            if row["status"] == "active":
                known.sessions.append(numbers.Fact(f"{row['name']} {row['service_name']}", row["sessions_remaining"]))
            if row["expires_on"]:
                known.dates.add(date.fromisoformat(row["expires_on"]))

    for name, args, result in requests:
        data = result.get("data") or {}
        if name == "find_availability":
            who = next(whose)
            known.lookups.add(who)
            if data.get("timezone") and (result["outcome"] == "ok" or _found_nothing_free(result)):
                known.hours |= numbers.asked_hours(args.get("requested_time"))
                first, last = _days_checked(args, result, now)
                known.looked |= {first + timedelta(days=ahead) for ahead in range((last - first).days + 1)}
            if slot := data.get("exact_slot"):
                day, start = date.fromisoformat(slot["local_date"]), numbers.minutes_of(slot["local_start"])
                known.moments.append((day, start, start + slot["duration_minutes"], who))
                known.slots.append((day, start, frozenset(doctors.get(one["doctor_ref"], "") for one in data["available_slots"])))
                of = label(services.get(slot["service_ref"], ""), devices.get(slot["device_ref"]))
                known.minutes.append(numbers.Fact(of, slot["duration_minutes"]))
            for window in data.get("dynamic_windows") or []:
                start, end = (numbers.minutes_of(window[key]) for key in ("start_local", "end_local"))
                known.moments.append((date.fromisoformat(window["local_date"]), start, end, who))
        elif result["outcome"] != "ok":
            continue
        elif name == "quote_services":
            quotes = data.get("quotes") or []
            for quote in quotes:
                of = label(quote["service_name"], devices.get(quote["device_ref"]))
                known.minutes.append(numbers.Fact(of, quote["duration_minutes"]))
                if says_enough(quote["package_coverage"], quote, quotes) and quote["currency"] == "EGP" and quote["price_minor"] is not None:
                    known.prices.append(numbers.Fact(of, quote["price_minor"]))
            if len({quote["service_ref"] for quote in quotes}) == len(quotes) > 1:
                known.summed.append(frozenset(fact.label for fact in known.minutes[-len(quotes) :]))
        elif name == "plan_booking":
            proposal = _proposal_for_plan_result(db, workspace, conversation, patient, result)
            if proposal is None:
                continue
            terms = proposal.terms
            lines = terms.get("items") or [terms]
            day, start = date.fromisoformat(terms["local_date"]), numbers.minutes_of(terms["local_time"])
            known.moments.append((day, start, start + terms["duration_minutes"], ""))
            if terms.get("doctor_name"):
                # The booking has one doctor, whoever else was free then.
                known.slots = [slot for slot in known.slots if slot[:2] != (day, start)]
                known.slots.append((day, start, frozenset({terms["doctor_name"]})))
            known.minutes += [
                numbers.Fact(label(line["service_name"], line.get("device_name")), line["duration_minutes"]) for line in lines
            ]
            if len(lines) > 1:
                known.summed.append(frozenset(fact.label for fact in known.minutes[-len(lines) :]))
            known.prices += [
                numbers.Fact(label(line["service_name"], line.get("device_name")), line["price_minor"])
                for line in lines if says_enough(line["coverage"], line, lines)
            ]
        elif name == "list_appointments":
            for appointment in data.get("appointments") or []:
                visit(appointment)
        elif name == "get_customer_context":
            for appointment in data.get("upcoming_appointments") or []:
                visit(appointment)
            packages(data.get("packages") or [])
        elif name == "get_package_status":
            packages(data.get("packages") or [])
            known.pulses += [
                numbers.Fact(row["device_name"], row["remaining_pulses"])
                for row in (data.get("pulse_balances") or [] if balances else ())
            ]
            for offer in data.get("offers") or []:
                of = label(offer["service_name"], devices.get(offer["device_ref"]))
                if offer["currency"] == "EGP":
                    known.offers.append(numbers.Fact(of, offer["price_minor"], offer["sessions_count"]))
    return known


def _as_shown(quotes, shown):
    """A quote without a date cannot check the package. The booking on the screen already did."""
    if shown is None:
        return quotes
    settled = _with_proposal_terms([("quote_services", {}, {"data": {"quotes": quotes}})], shown)
    covered = settled[0][2]["data"]["quotes"]
    return [
        after if before["package_coverage"] == "unknown" and after["package_coverage"] == "covered" else before
        for before, after in zip(quotes, covered, strict=True)
    ]


def handoff_facts(answers, requests, db, *, workspace, conversation, patient, now, category, shown=None):
    """RD-09: the verified facts that the customer asked for beside what reception must answer.

    A list of (kind, text). The backend writes every word, so no advice can come with it.
    An answer that this turn did not verify is left out: it must never cost the handoff.
    ``shown`` holds the terms of a booking that the customer has seen and not confirmed.
    """
    language = patient.preferred_language
    facts = []
    for answer in answers or []:
        kind, source = answer["kind"], answer["source"]
        if kind not in _ANSWERS_BESIDE_A_HANDOFF or not 0 <= source < len(requests):
            continue
        if kind == "clinic_info" and category == "medical":
            continue  # Beside a medical question the clinic's text would read as its answer.
        name, _args, result = requests[source]
        quotes = (result.get("data") or {}).get("quotes") or [] if name == "quote_services" else []
        if kind == "price" and quotes:
            text = _prices_text(db, workspace, _as_shown(quotes, shown), language)
            text = text and text.removeprefix("- ") if len(quotes) == 1 else text
        else:
            claim = Claim(kind, source, _PLACEHOLDERS[kind])
            text = _claim_value(claim, requests, db, workspace, conversation, patient, language, now)[0]
            if text and kind == "duration":
                label = "Session length" if language == "en" else "مدة الجلسة"
                text = f"{label}:\n{text}" if len(quotes) > 1 else f"{label} ({quotes[0]['service_name']}): {text}"
            elif text and kind == "price":
                label = "Price" if language == "en" else "السعر"
                text = f"{label}:\n{text}" if "\n" in text else f"{label}: {text.removeprefix('- ')}"
        if text and (kind, text) not in facts:
            facts.append((kind, text))
    return facts


def sent_with_handoff(facts):
    """For reception: what the customer has read. The model's own summary cannot know it."""
    if not facts:
        return "اللي وصل للعميل: رسالة التحويل بس."
    names = dict.fromkeys(_ANSWERS_BESIDE_A_HANDOFF[kind] for kind, _text in facts)
    return f"اللي وصل للعميل مع رسالة التحويل: {'، '.join(names)}."


_LABEL = re.compile(r"[^{}:.،,؟?!\n]{1,30}:")


def _bare(line):
    """A line without the marks of a list or of bold text."""
    return line.replace("*", "").strip(" \t-•")


def _once(text, sentence):
    """The model's text without a sentence that the backend writes itself in the same reply."""
    kept = []
    for line in text.split("\n"):
        if sentence in line:
            last = line.rstrip().endswith(sentence)
            line = " ".join(part.strip() for part in line.split(sentence)).strip()
            # Marks around the sentence, or a bare label before it, have nothing left to say.
            if not line.strip(" \t-•*()") or (last and _LABEL.fullmatch(line)):
                continue
        kept.append(line)
    return "\n".join(kept).rstrip()


def _filled(text, replacements, apart):
    """The text with every value in its place. A value is never searched for placeholders."""
    waiting = {kind: iter(texts) for kind, texts in apart.items()}

    def value(match):
        if match[1] not in waiting:
            return replacements[match[0]]
        fact = next(waiting[match[1]])
        # The model may have written the clinic's name for it already, above it or beside it.
        heading, _, rest = fact.partition("\n")
        if rest and _bare(text[: match.start()].rstrip().rsplit("\n", 1)[-1]) == heading:
            return rest
        beside = text[: match.start()].rsplit("\n", 1)[-1]
        if beside.strip() and not rest:
            fact = fact.removeprefix("- ")
            name, _, amount = fact.rpartition(": ")
            return amount if name and _bare(beside) == f"{name}:" else fact
        return fact

    return _PLACEHOLDER.sub(value, text)


def render_reply(reply, requests, db, *, workspace, conversation, patient, inbound, now, problems=None, said=()):
    """Validate typed claims and render every value, and check every number that the model wrote.

    None means that the reply was refused. ``problems`` then gets one line that names the cause.
    ``said`` holds what the customer wrote about the current request, the newest message last.
    """

    def refuse(problem):
        if problems is not None:
            problems.append(problem)

    if not isinstance(reply.text, str) or not isinstance(reply.claims, tuple):
        return refuse("The reply has no text or no list of claims.")
    reply = _at_their_results(_one_name(reply), requests)
    replacements = {}
    apart = {}  # The facts that stand once for each of their claims, in the same order.
    proposal_to_display = None
    confirmation_proposal = None
    suppress = False
    plan = next(
        (
            index
            for index, (name, _args, result) in enumerate(requests)
            if reply.proposal_ref is not None
            and name == "plan_booking"
            and result["outcome"] == "ok"
            and (result.get("data") or {}).get("proposal", {}).get("proposal_ref") == reply.proposal_ref
        ),
        None,
    )
    planned = None if plan is None else _proposal_for_plan_result(db, workspace, conversation, patient, requests[plan][2])
    facts = requests if planned is None else _with_proposal_terms(requests, planned.terms)

    for claim in reply.claims:
        if not isinstance(claim, Claim) or claim.kind not in _PLACEHOLDERS:
            return refuse(
                f"There is no claim kind {getattr(claim, 'kind', None)}. The kinds are: {', '.join(_PLACEHOLDERS)}."
            )
        placeholder = _PLACEHOLDERS[claim.kind]
        if claim.placeholder != placeholder:
            return refuse(f"The placeholder of claim {claim.kind} is {placeholder}.")
        same = [other for other in reply.claims if isinstance(other, Claim) and other.kind == claim.kind]
        if claim.kind == "window":
            if placeholder not in replacements:
                texts, wrong = _windows_shown(same, facts, db, workspace, patient.preferred_language, now, reply.text)
                if texts is None:
                    return refuse(wrong)
                if len(texts) > 1:
                    apart[claim.kind] = texts
                replacements[placeholder] = texts[0]
            continue
        if len(same) > 1 and claim.kind in _TOGETHER:
            if placeholder not in replacements:
                texts = _together_texts(claim.kind, same, facts, db, workspace, patient.preferred_language)
                if texts is None:
                    return refuse(f"Claim {claim.kind} was given twice, and these results cannot be shown together.")
                if reply.text.count(placeholder) == len(texts):
                    apart[claim.kind] = texts
                replacements[placeholder] = ("\n\n" if claim.kind == "clinic_info" else "\n").join(texts)
            continue
        if placeholder in replacements:
            return refuse(f"Claim {claim.kind} was given twice.")
        value, proposal, confirmation, already_confirmed = _claim_value(
            claim, facts, db, workspace, conversation, patient, patient.preferred_language, now
        )
        if value is None:
            return refuse(_claim_problem(claim, facts))
        replacements[placeholder] = value
        if confirmation is not None:
            confirmation_proposal = confirmation
        suppress = suppress or already_confirmed

    for index, (name, _args, result) in enumerate(requests):
        if (
            name == "execute_proposal"
            and result["outcome"] == "ok"
            and (result.get("data") or {}).get("execution_status") in {"executed", "already_executed"}
            and not any(
                claim.kind == "booking_confirmed" and claim.source == index
                for claim in reply.claims
            )
        ):
            return refuse("The booking ran, and the reply has no booking_confirmed claim.")

    proposal_placeholder = "{{proposal}}"
    if reply.proposal_ref is not None:
        if plan is not None and proposal_placeholder not in reply.text:
            # The reply names the plan, so only the place of its details was forgotten. The end of the
            # text is where they stand. The press on their button still decides.
            reply = replace(reply, text=f"{reply.text.rstrip()}\n\n{proposal_placeholder}")
        if plan is None or reply.text.count(proposal_placeholder) != 1:
            return refuse("proposal_ref needs a plan_booking of this turn that succeeded, and {{proposal}} once in the text.")
        proposal = _proposal_for_ref(
            db, workspace.id, conversation.id, patient.id, reply.proposal_ref
        )
        if (
            proposal is None
            or proposal.status != "ready_for_approval"
            or proposal.terms.get("ownership_epoch") != epoch_key(conversation.ownership_changed_at)
            or proposal.expires_at <= now
            or proposal_to_display is not None and proposal_to_display.id != proposal.id
            or db.scalar(
                select(V3BookingProposalDisplay.id).where(
                    V3BookingProposalDisplay.workspace_id == workspace.id,
                    V3BookingProposalDisplay.proposal_id == proposal.id,
                )
            )
            is not None
        ):
            return refuse("This proposal can no longer be shown. Plan the booking again.")
        expected_fingerprint = hashlib.sha256(
            json.dumps(
                proposal.terms, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        ).hexdigest()
        if expected_fingerprint != proposal.fingerprint:
            return refuse("This proposal can no longer be shown. Plan the booking again.")
        replacements[proposal_placeholder] = _proposal_block(
            proposal.terms, patient.preferred_language
        )
        proposal_to_display = proposal
    elif proposal_placeholder in reply.text:
        return refuse("The text has {{proposal}} and proposal_ref is null.")

    if proposal_to_display is not None and confirmation_proposal is not None:
        return refuse("One reply cannot confirm a booking and show another.")

    if settings.agent_v3_model_writes_numbers:
        # The model wrote the price itself and sent its claim as well. The claim is right and has nothing
        # to fill, so it is left out. Each number in the text is still checked below. With prices of
        # two services in the turn, the number could be the other one's.
        price = replacements.get(_PLACEHOLDERS["price"])
        if price and _PLACEHOLDERS["price"] not in reply.text and len(_services_asked(facts)) == 1:
            today = now.astimezone(resolve_timezone(workspace, None)).date()
            if numbers.says_the_price(reply.text, price, today):
                del replacements[_PLACEHOLDERS["price"]]

    found = Counter(_PLACEHOLDER.findall(reply.text))
    expected = Counter(item[2:-2] for item in replacements)
    expected.update({kind: len(texts) - 1 for kind, texts in apart.items()})
    if found != expected:
        wrong = sorted(set((found - expected) + (expected - found)))
        problem = f"Each placeholder stands once in the text and has its claim. Check: {', '.join(wrong)}."
        for kind in sorted({*_TOGETHER, "window"}.intersection(wrong)):
            problem += f" Write {{{{{kind}}}}} once for all of its claims, or once for each in the same order."
        return refuse(problem)
    # BL-A20: the clinic's own name may hold a number, and the Agent says it.
    free_text = _PLACEHOLDER.sub("", reply.text).replace(workspace.name, "")
    if "{" in free_text or "}" in free_text:
        return refuse("The text holds a broken placeholder.")
    if _has_system_word(db, workspace, reply.text):
        return refuse("The text holds a word with an underscore. A customer never reads such a word: write it in plain words.")
    text = reply.text
    if settings.agent_v3_model_writes_numbers:
        # One price says no service, so it is checked in its place like one that the model wrote. A list
        # names each of its services.
        price = _PLACEHOLDERS["price"]
        value = replacements.get(price, "")
        in_place = text.replace(price, value) if "\n" not in value and re.search(r"\d", value) and "price" not in apart else text

        def with_blanks(text):
            text = _PLACEHOLDER.sub(lambda match: " " * len(match[0]), text)
            return _without_names(db, workspace, text.replace(workspace.name, " " * len(workspace.name)))

        written = with_blanks(text)
        if facts or _UNGROUNDED_VALUE.search(written) or numbers.SPELLED_HOUR.search(written):
            known = _evidence(facts, db, workspace=workspace, conversation=conversation, patient=patient, now=now)
            if wrong := numbers.problem(written, known, said, names_from=text):
                return refuse(wrong)
            # The package rule is about a price that the model wrote. The words of {{price}} say what it is.
            wrong = in_place != text and numbers.problem(with_blanks(in_place), known, said, names_from=in_place)
            if wrong and numbers.NOT_OF_A_PACKAGE not in wrong:
                return refuse(
                    "{{price}} is the price of one service, and the text names another one beside it or leaves open which one it is."
                    " Write the name of the service that was quoted right before {{price}}, or quote the one that you name."
                )
            if patient.preferred_language != "en":
                text = numbers.as_written_here(text, written)
    elif _holds_a_value(db, workspace, free_text):
        return refuse("The text holds a digit or a currency outside a placeholder.")

    for sentence in _SESSION_END.values():
        if sentence in replacements.get(_PLACEHOLDERS["window"], ""):
            text = _once(text, sentence)
    return RenderedReply(
        text=_filled(text, replacements, apart),
        proposal_to_display=proposal_to_display,
        confirmation_proposal=confirmation_proposal,
        suppress=suppress,
    )
