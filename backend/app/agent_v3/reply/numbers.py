"""Numbers that the model writes itself, checked against the results of the turn.

Only the reply is read here, never what a customer meant. Each number is read with its kind (an
amount, a length, a date, an hour, a count) and must stand in a result of this turn for the
service or the day that is named beside it. What cannot be read or found is refused, so a form
that this file does not know costs a second try and never a wrong number.
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٬٫", "01234567890123456789,.")
_ARABIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
# "le" in small letters is Arabizi for "to", as in «mn 12 le 3».
_CURRENCY = r"(?:جني[هة](?:ات)?|ج\.\s?م\.?|ج(?![\w\u064b-\u0652])|EGP\b|(?-i:L\.?E\b)|pounds?\b)"
# What is left of these has no number beside it, or is a currency that no price of the clinic has.
_ANY_CURRENCY = re.compile(r"جني[هة]|ج\.\s?م|دولار|يورو|ريال|\b(?:EGP|USD|EUR|GBP|SAR)\b|[$€£]", re.IGNORECASE)
_UNITS = (
    ("percent", r"[%٪]|في الم[يئ][ةه]|percent\b"),
    ("minutes", r"دقيق[ةه]|دقايق|دقائق|min(?:ute)?s?\b"),
    ("hours", r"ساع[ةه](?!\w)|ساعات|hours?\b"),
    ("sessions", r"جلس[ةه]|جلسات|sessions?\b"),
    ("pulses", r"نبض[ةه]|نبضات|pulses?\b"),
)
_MONTHS = (
    "يناير|january|jan", "فبراير|february|feb", "مارس|march|mar", "[أا]بريل|april|apr", "مايو|may",
    "يونيو|يونيه|june|jun", "يوليو|يوليه|july|jul", "[أا]غسطس|august|aug", "سبتمبر|september|sept?",
    "[أا]كتوبر|october|oct", "نوفمبر|november|nov", "ديسمبر|december|dec",
)
_MONTH = "|".join(f"(?P<m{index}>{names})" for index, names in enumerate(_MONTHS, 1))
_DATES = (
    re.compile(r"(?<!\d)(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),
    re.compile(r"(?<![\d/])(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?(?![\d/])"),
    re.compile(r"(?<!\d)(?P<d>\d{1,2})-(?P<m>\d{1,2})-(?P<y>\d{4})(?!\d)"),
    re.compile(rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:{_MONTH})(?!\w)(?:\s+(?P<y>\d{{4}}))?", re.IGNORECASE),
)
_PART = r"\s*و\s?نص(?:ف)?|\s*و\s?ربع|\s*و\s?(?:تلت|ثلث)|\s*[إا]لا\s?ربع|\s*[إا]لا\s?(?:تلت|ثلث)|\s+w\s?nos+|\s+w\s?rob3|\s+ella\s?rob3"
_PERIOD = (
    r"\s*(?:(?P<am>الصبح|صباح|الفجر|ص(?!\w)|a\.?m\b|el\s?sob7|sob7)"
    r"|(?P<pm>الضهر|الظهر|ضهر|ظهر|بعد الضهر|بعد الظهر|العصر|عصر|المغرب|العشا|مساء|م(?!\w)|p\.?m\b|el\s?(?:dohr|3asr|maghreb))"
    r"|(?P<night>بالليل|بليل|الليل|bel\s?leil|at night))"
)
_HOUR = re.compile(
    rf"(?<![\d:.,/])(?P<h>\d{{1,2}})(?::(?P<min>\d{{2}}))?(?![\d:/])(?P<part>{_PART})?(?:{_PERIOD})?", re.IGNORECASE
)
_SPELLED = {
    "واحد[ةه]": 1, "[اأإ]?[تث]نين": 2, "[تث]لات[ةه]|ثلاث[ةه]": 3, "[أا]ربع[ةه]": 4, "خمس[ةه]": 5, "ست[ةه]": 6, "سبع[ةه]": 7,
    "[تث]مان[ي]?[ةه]": 8, "تسع[ةه]": 9, "عشر[ةه]": 10, "حداشر": 11, "[اإ]?[تطث]ناشر": 12,
}
SPELLED_HOUR = re.compile(
    r"(?P<before>الساع[ةه]\s+)(?:ال)?(?:" + "|".join(f"(?P<w{hour}>{word})" for word, hour in _SPELLED.items()) + r")(?!\w)"
)
_DAY_WORDS = (
    (r"الاتنين|الإتنين|الاثنين|الإثنين|monday", 0), (r"التلات(?:اء)?|الثلاثاء|tuesday", 1),
    (r"ال[أا]ربع(?:اء)?|wednesday", 2), (r"الخميس|thursday", 3), (r"الجمع[ةه]|friday", 4), (r"السبت|saturday", 5),
    (r"ال[أا]?حد|sunday", 6),
)
# These three also mean "the two", "the three" and "the four".
_ALSO_A_COUNT = re.compile(r"الاتنين|الإتنين|التلات|ال[أا]ربع")
_LOOKS_LIKE_A_DAY = re.compile(r"\s*(?:\d|الساع[ةه]|بعد|قبل|الجاي|اللي جاي|القادم|من\s+\d|الصبح|الضهر|بالليل)")
_RELATIVE = (
    (r"بعد\s+بكر[ةه]|day after tomorrow", 2), (r"بكر[ةه]|tomorrow", 1), (r"النهارد[ةه]|اليوم(?=\s+(?:الساع|\d))|today", 0),
)
_SENTENCE_END = re.compile(r"\n|[؟?!؛;]|\.(?!\d)")
_LIST_MARK = re.compile(r"^[ \t]*(\d{1,2})[.)-](?=\s)", re.MULTILINE)

# A word such as «sa3a» or «3ayza», where the digit is a letter.
_ARABIZI = re.compile(
    r"[a-z]+\d[a-z\d]*|\d+(?!(?:am|pm|min(?:ute)?s?|h(?:ou)?rs?|st|nd|rd|th|egp|le)\b)[a-z][a-z\d]*", re.IGNORECASE
)


@dataclass(frozen=True)
class Fact:
    """A value with the words that say what it belongs to, such as a service and its device."""

    label: str
    value: int
    sessions: int | None = None  # Of a package offer: its price means nothing without them.


@dataclass
class Evidence:
    """What the results of one turn hold. An amount is in minor units and a time in minutes of the day."""

    today: date
    prices: list[Fact] = field(default_factory=list)
    total: int | None = None
    offers: list[Fact] = field(default_factory=list)
    minutes: list[Fact] = field(default_factory=list)
    sessions: list[Fact] = field(default_factory=list)
    pulses: list[Fact] = field(default_factory=list)
    moments: list[tuple[date, int, int]] = field(default_factory=list)  # A free window has a start and an end.
    dates: set[date] = field(default_factory=set)
    hours: set[int] = field(default_factory=set)  # Asked for in a lookup of this turn, so they have no day.
    services: tuple[str, ...] = ()  # Every service of the clinic.


@dataclass(frozen=True)
class _Found:
    kind: str
    value: object
    start: int
    end: int
    text: str


def _hour(match, hour=None):
    """Every minute of the day that a written hour can mean."""
    hour = int(match["h"]) if hour is None else hour
    minute = int(match["min"] or 0) if "min" in match.re.groupindex else 0
    if hour > 24 or minute > 59:
        return frozenset()
    part = re.sub(r"\s", "", match["part"] or "").lower()
    if part:
        less = part.startswith(("إلا", "الا", "ella"))
        size = 15 if "ربع" in part or "rob3" in part else 20 if "تلت" in part or "ثلث" in part else 30
        minute += -size if less else size
    if hour == 0 or hour > 12:
        hours = {hour % 24}
    elif match["am"]:
        hours = {hour % 12}
    elif match["pm"]:
        hours = {hour % 12 + 12}
    elif match["night"]:
        hours = {hour % 12 if hour in {12, 1, 2, 3} else hour % 12 + 12}
    else:
        hours = {hour % 12, hour % 12 + 12}
    return frozenset((value * 60 + minute) % 1440 for value in hours)


def _written_date(match, today):
    groups = match.groupdict()
    month = int(groups["m"]) if groups.get("m") else next(
        (index for index in range(1, 13) if groups.get(f"m{index}")), 0
    )
    year = int(groups["y"]) if groups.get("y") else None
    year = year + 2000 if year is not None and year < 100 else year
    days = []
    for candidate in [year] if year else [today.year - 1, today.year, today.year + 1]:
        try:
            days.append(date(candidate, month, int(groups["d"])))
        except ValueError:
            continue
    return min(days, key=lambda day: abs((day - today).days), default=None)


def _read(text: str, today: date, spelled: str = "") -> list[_Found]:
    """Every number of a text with its kind. ``text`` has ASCII digits."""
    found = []

    def take(kind, value, start, end):
        nonlocal text
        found.append(_Found(kind, value, start, end, text[start:end]))
        text = text[:start] + re.sub(r"\S", "\0", text[start:end]) + text[end:]

    for pattern in _DATES:
        for match in list(pattern.finditer(text)):
            take("date", _written_date(match, today), *match.span())
    for match in list(re.finditer(rf"(?:EGP|(?-i:L\.?E\.?))\s?({_NUMBER})|({_NUMBER})\s?{_CURRENCY}", text, re.IGNORECASE)):
        take("amount", _minor(match[1] or match[2]), *match.span())
    for kind, unit in _UNITS:
        for match in list(re.finditer(rf"({_NUMBER})\s?(?:{unit})(?P<part>{_PART})?", text, re.IGNORECASE)):
            value = float(match[1].replace(",", ""))
            if kind == "hours":
                kind_of, value = "minutes", value * 60 + (30 if "نص" in (match["part"] or "") else 0)
                take(kind_of, value, *match.span())
            else:
                take(kind, value, *match.span())
    # A large number is money unless something says otherwise, and never an hour.
    for match in list(re.finditer(rf"(?<![\d:.,])(?:\d{{3,}}(?:\.\d+)?|{_NUMBER.replace('*', '+', 1)})(?![\d:])", text)):
        take("amount", _minor(match[0]), *match.span())
    for match in list(_HOUR.finditer(text)):
        if re.search(r"يوم\s+$", text[: match.start()]) and not (match["min"] or match["part"]):
            day = int(match["h"])
            take("day", day, *match.span("h"))
        else:
            take("hour", _hour(match), *match.span())
    if spelled:
        for match in list(re.finditer(rf"{spelled}(?P<part>{_PART})?(?:{_PERIOD})?", text)):
            hour = next(value for value in _SPELLED.values() if match[f"w{value}"])
            take("hour", _hour(match, hour), *match.span())
    for match in list(re.finditer(r"\d+(?:[.,:/]\d+)*", text)):
        take("unknown", None, *match.span())
    return sorted(found, key=lambda one: one.start)


def minutes_of(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:5])


def _minor(number):
    return round(float(number.replace(",", "")) * 100)


def _plain(word):
    word = re.sub("[\u064b-\u0652\u0640]", "", word.casefold())
    return word.translate(str.maketrans("أإآىةظ", "اااىهض")).replace("ى", "ي")


def _words(text):
    return [_plain(word) for word in re.findall(r"[^\W_]+(?:[\u064b-\u0652]+[^\W_]*)*", text)]


def _forms(word):
    """The word as written, and without an article or a preposition that Arabic joins to it."""
    forms = {word}
    for prefix in ("ال", "لل", "بال", "وال", "ولل", "وبال", "فال", "كال", "و", "ب", "ل", "ف"):
        if word.startswith(prefix) and len(word) - len(prefix) > 2:
            forms.add(word.removeprefix(prefix))
    return forms


def _named(text: str, labels: Iterable[str], services: Iterable[str] = (), whole=False) -> set[str]:
    """Which of these labels a text names, by the words that tell them apart.

    People shorten a name, so its first telling word is enough, or half of them. ``whole`` asks
    for all of them. A word that many services of the clinic share tells nothing.
    """
    in_names = Counter(word for name in set(services) for word in set(_words(name)))
    bare = {}
    for label in dict.fromkeys(labels):
        if not (words := list(dict.fromkeys(_words(label)))):
            continue
        bare[label] = [word for word in words if in_names[word] < 3] or words
    shared = set.intersection(*map(set, bare.values())) if len(bare) > 1 else set()
    if all(set(words) - shared for words in bare.values()):
        bare = {label: [word for word in words if word not in shared] for label, words in bare.items()}
    said = [_forms(word) for word in _words(text)]
    named = set()
    while True:
        hits = {}
        for label, words in bare.items():
            hit = frozenset(word for word in words if any(_forms(word) & forms for forms in said))
            if label not in named and hit and len(hit) >= len(words) * (1 if whole else 0.5):
                hits[label] = hit
            elif label not in named and words[0] in hit and not whole:
                hits[label] = hit
        if not hits:
            return named
        best = max(hits, key=lambda label: (len(hits[label]), len(hits[label]) / len(bare[label])))
        ties = [label for label in hits if hits[label] == hits[best] and len(bare[label]) == len(bare[best])]
        if len(ties) > 1:
            return named  # These words fit two of them.
        named.add(best)
        said = [forms for forms in said if not any(forms & _forms(word) for word in hits[best])]


def _beside(text, one, others, names):
    """What ``names`` finds beside a number, on the side where this sentence puts its names."""
    ends = [0, *(match.end() for match in _SENTENCE_END.finditer(text) if match.end() <= one.start)]
    start = ends[-1]
    stop = next((match.start() for match in _SENTENCE_END.finditer(text) if match.start() >= one.end), len(text))
    inside = [other for other in others if start <= other.start < stop]
    before = [other.end for other in inside if other.start < one.start]
    after = [other.start for other in inside if other.start > one.start]
    if names(text[start : inside[0].start]):
        # Names stand first. A number without one of its own belongs to the name before it.
        for left in [*reversed(before), start]:
            if found := names(text[left : one.start]):
                return found
    elif found := names(text[one.end : min([stop, *after])]):
        return found
    for left, right in reversed(list(zip(ends, ends[1:], strict=False))):
        if found := names(text[left:right]):
            return found
    return set()


def _belongs(value, facts, beside, together=None) -> bool:
    """Whether a value is the one of what is named beside it."""
    named = beside({fact.label for fact in facts})
    if not named:
        return {fact.value for fact in facts} == {value} or (together is not None and value == together)
    if len(named) > 1 and together is not None and value == together:
        return True
    return all(any(fact.label == label and fact.value == value for fact in facts) for label in named)


def _days(text, found, evidence):
    """The days that a text names, each with the dates it can mean."""
    named = [(one.start, one.end, {one.value}) for one in found if one.kind == "date" and one.value]
    known = {day for day, _start, _end in evidence.moments} | evidence.dates
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    for words, weekday in _DAY_WORDS:
        for match in re.finditer(rf"(?<!\w)(?:و|ل|ب)?(?:{words})(?!\w)", text, re.IGNORECASE):
            count = _ALSO_A_COUNT.search(match[0]) and not match[0].endswith("اء")
            if count and not text[: match.start()].rstrip().endswith("يوم") and not _LOOKS_LIKE_A_DAY.match(text[match.end() :]):
                continue
            dates = {day for day in known if day.weekday() == weekday}
            named.append((*match.span(), dates or {day for day in near if day.weekday() == weekday}))
    taken = []
    for words, ahead in _RELATIVE:
        for match in re.finditer(rf"(?<!\w)(?:{words})(?!\w)", text, re.IGNORECASE):
            if not any(start <= match.start() < end for start, end in taken):
                taken.append(match.span())
                named.append((*match.span(), {evidence.today + timedelta(days=ahead)}))
    return sorted(named)


def _day_beside(text, one, days, hours):
    """The dates that an hour belongs to, or None when no day is named."""

    def names(part):  # The nearest day before the hour, or the first one after it.
        inside = [dates for start, end, dates in days if part[0] <= start and end <= part[1]]
        return inside

    ends = [0, *(match.end() for match in _SENTENCE_END.finditer(text) if match.end() <= one.start)]
    stop = next((match.start() for match in _SENTENCE_END.finditer(text) if match.start() >= one.end), len(text))
    first = min((hour.start for hour in hours if hour.start >= ends[-1]), default=one.start)
    if names((ends[-1], first)):
        return names((ends[-1], one.start))[-1]
    if inside := names((one.end, stop)):
        return inside[0]
    inside = names((0, one.start))
    return inside[-1] if inside else None


def asked_hours(requested_time) -> set[int]:
    """The hours in the ``requested_time`` of a lookup: one, or both ends of a range."""
    if isinstance(requested_time, str) and re.fullmatch(r"\d\d:\d\d", requested_time):
        return {minutes_of(requested_time)}
    if not isinstance(requested_time, dict):
        return set()
    if type(requested_time.get("hour")) is not int:
        return set().union(*map(asked_hours, requested_time.values()))
    hour, minute = requested_time["hour"], requested_time.get("minute") or 0
    halves = {"am": {hour % 12}, "pm": {hour % 12 + 12}}.get(requested_time.get("period"), {hour % 12, hour % 12 + 12})
    return {half * 60 + minute for half in ({hour} if hour > 12 else halves)}


def said_by_customer(texts: Iterable[str], today: date) -> tuple[set[int], set[date]]:
    """The hours and dates that a customer wrote. Never an amount, a length or a number of sessions:
    repeating one of these would confirm it."""
    hours, dates = set(), set()
    spelled = SPELLED_HOUR.pattern.replace(r"الساع[ةه]\s+", r"(?:الساع[ةه]|بعد|قبل|من|لحد|على|حوالي)\s+", 1)
    for text in texts:
        for one in _read(_ARABIZI.sub(" ", text.translate(_DIGITS)), today, spelled):
            if one.kind == "hour":
                hours |= one.value
            elif one.kind == "date" and one.value:
                dates.add(one.value)
    return hours, dates


def problem(text: str, evidence: Evidence, said: Iterable[str] = (), names_from: str | None = None) -> str | None:
    """What is wrong with the first number that does not hold, or None.

    ``said`` holds the customer's messages, the newest last. ``names_from`` is the same text with the
    clinic's names, when ``text`` has blanks for those that hold a digit.
    """
    text = text.translate(_DIGITS)
    named_in = text if names_from is None else names_from
    for expected, mark in enumerate(_LIST_MARK.finditer(text), 1):
        if int(mark[1]) != expected:
            break
        text = text[: mark.start(1)] + " " * len(mark[1]) + text[mark.end(1) :]
    found = _read(text, evidence.today, SPELLED_HOUR.pattern)
    said = list(said)
    said_hours, said_dates = said_by_customer(said, evidence.today)
    if evidence.moments:
        # This turn looked the times up, so an hour of an older message must stand in what it found.
        said_hours, _ = said_by_customer(said[-1:], evidence.today)
    hours = said_hours | evidence.hours
    days = _days(text, found, evidence)
    rest = text
    for one in found:
        rest = rest[: one.start] + " " * (one.end - one.start) + rest[one.end :]
    if match := _ANY_CURRENCY.search(rest):
        return f"«{match[0]}» stands without the amount of a price."

    for one in found:
        same = [other for other in found if other.kind == one.kind]

        def beside(labels, one=one, same=same):
            return _beside(named_in, one, same, lambda part: _named(part, labels, evidence.services))

        wrong = f"«{one.text.strip()}»"
        if one.kind == "amount":
            if _price_holds(text, one, found, evidence, beside):
                foreign = _foreign(named_in, one, same, evidence)
                if foreign is None:
                    continue
                return f"{wrong} stands beside {foreign}, and this turn has no such price for it."
            return (
                f"{wrong} is not the price of what is named beside it in a result of this turn. Name the service "
                "beside its own price, or show several prices with {{price}} and their sum with {{total}}. Never "
                "repeat an amount that the customer named."
            )
        if one.kind == "minutes":
            longest = max((fact.value for fact in evidence.minutes), default=None)
            if evidence.minutes and _belongs(one.value, evidence.minutes, beside, longest):
                continue
            return f"{wrong} is not the length of what is named beside it in a quote_services result of this turn."
        if one.kind in {"sessions", "pulses"}:
            facts = evidence.sessions if one.kind == "sessions" else evidence.pulses
            offered = {fact.sessions for fact in evidence.offers} if one.kind == "sessions" else set()
            if one.value in offered or (facts and _belongs(one.value, facts, beside)):
                continue
            return f"{wrong} is not in a get_package_status result of this turn for what is named beside it."
        if one.kind in {"date", "day"}:
            reason = _date_problem(one, days, evidence, said_dates)
            if reason is None:
                continue
            return f"{wrong} {reason}"
        if one.kind == "hour":
            if one.value & hours:
                continue
            day = _day_beside(text, one, days, same)
            moments = [moment for moment in evidence.moments if day is None or moment[0] in day]
            if any(start <= minute <= end for _day, start, end in moments for minute in one.value):
                continue
            return f"{wrong} is not a time that a result of this turn holds for the day named beside it."
        return f"{wrong} is a number that no result of this turn holds. Say it in another way, or leave it out."
    return None


def _price_holds(text, one, found, evidence, beside) -> bool:
    if evidence.prices and _belongs(one.value, evidence.prices, beside, evidence.total):
        return True
    counts = {other.value for other in found if other.kind == "sessions"}
    offers = [fact for fact in evidence.offers if fact.value == one.value and fact.sessions in counts]
    named = beside({fact.label for fact in evidence.offers})
    return any(not named or fact.label in named for fact in offers)


def _foreign(text, one, same, evidence) -> str | None:
    """A service of the clinic that stands beside this price and was not priced in this turn."""
    priced = {fact.label for fact in [*evidence.prices, *evidence.offers]}
    others = {name for name in evidence.services if not any(label.startswith(name) for label in priced)}
    start = max((match.end() for match in _SENTENCE_END.finditer(text) if match.end() <= one.start), default=0)
    start = max([start, *(other.end for other in same if other.end <= one.start)])
    named = _named(text[start : one.start], [*others, *priced], evidence.services)
    if named & priced:
        return None
    # Only the whole name counts: a shared word such as «ليزر» says nothing.
    return next((name for name in sorted(named & others) if _named(text[start : one.start], [name], whole=True)), None)


def _date_problem(one, days, evidence, said) -> str | None:
    beside = [
        dates for start, end, dates in days
        if (0 <= one.start - end <= 3 or 0 <= start - one.end <= 3) and (start, end) != (one.start, one.end)
    ]
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    known = {day for day, _start, _end in evidence.moments} | evidence.dates | said
    if one.kind == "day":
        fits = {day for day in known | near if day.day == one.value}
        return None if fits and any(day in known or beside for day in fits) else "is not a day of a result of this turn."
    if one.value is None:
        return "is not a date."
    weekdays = {day.weekday() for dates in beside for day in dates}
    if weekdays and one.value.weekday() not in weekdays:
        return f"is a {one.value:%A}, and another day is named beside it."
    # context.now lists the next 14 days with their weekdays, and the backend wrote that list.
    if one.value in known or (one.value in near and weekdays):
        return None
    return "is not a date of a result of this turn."


def as_written_here(text: str, written: str) -> str:
    """The digits that the rest of a reply has. A name keeps its own, and so does a line in English.

    ``written`` is the same text with blanks for the names.
    """
    lines, at = [], 0
    for line in text.split("\n"):
        arabic = re.search("[\u0621-\u064a]", line)
        lines.append("".join(
            char.translate(_ARABIC) if arabic and written[at + index].isdecimal() else char
            for index, char in enumerate(line)
        ))
        at += len(line) + 1
    return "\n".join(lines)
