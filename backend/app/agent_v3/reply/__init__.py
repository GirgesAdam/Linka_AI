"""W1 permits only fixture phrases with values derived from this turn."""

from dataclasses import dataclass, field
from datetime import timedelta


@dataclass
class TestSink:
    __test__ = False
    messages: list[str] = field(default_factory=list)


def eligible(c, epoch, inbound, now):
    return (
        c.owner_type == "ai"
        and c.ownership_changed_at == epoch
        and c.status != "closed"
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
        return f"حضرتك تقصد الساعة {rendered[0]} ولا {rendered[1]}؟"
    return "حضرتك تقصد أنهي وقت بالضبط؟"


def grounded(reply, requests):
    if not reply.facts or len(set(reply.facts)) != len(reply.facts):
        return False
    phrases = []
    for index in reply.facts:
        if type(index) is not int or not 0 <= index < len(requests):
            return False
        name, _, result = requests[index]
        data = result["data"]
        if name == "quote_services" and result["outcome"] == "ok":
            q = data["quotes"][0]
            if q["currency"] != "EGP" or len(data["quotes"]) != 1:
                return False
            phrases.append(f"الجلسة بـ{q['price_minor'] / 100:g} جنيه")
        elif (
            name == "find_availability"
            and result["outcome"] == "needs_clarification"
            and data["resolution"]["status"] == "clarify_period"
        ):
            phrases.append(_clarification_prompt(data["resolution"]["candidate_times"]))
        elif name == "find_availability" and result["outcome"] == "ok":
            if data["exact_slot_available"]:
                phrases.append("متاح الساعة " + data["exact_slot"]["local_start"])
            elif data["dynamic_windows"]:
                window = data["dynamic_windows"][0]
                phrases.append(f"متاح من {window['start_local']} لـ{window['end_local']}")
            else:
                return False
        else:
            return False
    return reply.text == "، ".join(phrases)
