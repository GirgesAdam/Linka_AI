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
    ("percent", r"[%٪]|(?:في ال|بال)م(?:[يئ]|ائ|اي)[ةه]|percent\b"),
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
# What stands before a number that is an hour: "after", "from", "to". «الساعة» is enough alone.
_HOUR_CUE = re.compile(
    r"(?:(?<!\w)(?:و|ف|ب|ل)?(?:الساع[ةه]|بعد|قبل|من|لـ?|لحد|لغاي[ةه]|[إا]لى|حوالي|على|at|from|to|till|until|after|before)|[-–])\s*$",
    re.IGNORECASE,
)
# Before the end of a range, or the hour when a session is over.
_RANGE_CUE = re.compile(
    r"(?:(?<!\w)(?:و|ل)?(?:لـ?|لحد|لغاي[ةه]|[إا]لى|to|till|until|\w{0,3}خلص\w*(?:\s+على)?)|[-–])\s*(?:الساع[ةه]\s*)?$", re.IGNORECASE
)
_NEXT_HOUR = re.compile(r"\s*(?:و|[أا]و|ولا|or|and|[-–])\s*(?:الساع[ةه]\s*)?$", re.IGNORECASE)
# "after 3 weeks" and "from 4 branches" are no hours.
_COUNTED = re.compile(
    r"\s*(?:[أا]س[ا]?بو?ع|[أا]سابيع|شه[ور]|[أا]يام|يوم(?!\s+ال)|سن[ةهي]|فر[وع]|خدم|مر[ةها]|دكاتر|مناطق|منطق|[أا]جهز|[أا]لف|[آا]لاف|مي[ةهت]"
    r"|week|month|day|year|branch|time|k\b)", re.IGNORECASE
)
# Words with which our own reply says that a number covers several services at once.
_TOGETHER = re.compile(
    r"[إا]جمالي|مجموع|مع بعض|على بعض|الاتنين|التلات[ةه]|كلهم|الزيار[ةه]|total|together|both|the visit", re.IGNORECASE
)
_FREE = re.compile(r"فاضي|متاح|\bfree\b|available", re.IGNORECASE)
_COMMA = re.compile(r"[،,](?!\d)")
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
    summed: list[frozenset[str]] = field(default_factory=list)  # The labels of one quote, when they have a sum.
    offers: list[Fact] = field(default_factory=list)
    minutes: list[Fact] = field(default_factory=list)
    sessions: list[Fact] = field(default_factory=list)
    pulses: list[Fact] = field(default_factory=list)
    moments: list[tuple[date, int, int]] = field(default_factory=list)  # Free: a start, and an end that is no start.
    visits: list[tuple[date, int]] = field(default_factory=list)  # Booked already, so no proof of a free time.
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


def _read(text: str, today: date, spelled: str, *, any_hour=False) -> list[_Found]:
    """Every number of a text with its kind. ``text`` has ASCII digits.

    ``any_hour`` reads a small number with nothing beside it as an hour, as in a customer's «ينفع 3؟».
    """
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
    hours = list(_HOUR.finditer(text))
    clear = [
        bool(match["min"] or match["part"] or match["am"] or match["pm"] or match["night"])
        or any_hour
        or bool(
            (cue := _HOUR_CUE.search(text[: match.start()]) or _RANGE_CUE.search(text[: match.start()]))
            and ("الساع" in cue[0] or not _COUNTED.match(text[match.end() :]))
        )
        for match in hours
    ]
    for index in range(len(hours) - 2, -1, -1):  # «8 و9 بالليل»: the hour after it makes the first one clear.
        clear[index] |= clear[index + 1] and bool(_NEXT_HOUR.fullmatch(text[hours[index].end() : hours[index + 1].start()]))
    for match, sure in zip(hours, clear, strict=True):
        if re.search(r"يوم\s+$", text[: match.start()]) and not (match["min"] or match["part"]):
            take("day", int(match["h"]), *match.span("h"))
        elif sure:
            take("hour", _hour(match), *match.span())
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


def _named(text: str, labels: Iterable[str], services: Iterable[str] = (), strangers: Iterable[str] = ()) -> set[str]:
    """Which of these labels a text names, by the words that tell them apart.

    People shorten a name, so its first telling word is enough, or half of them. A word that many
    services of the clinic share tells nothing, and a name of such words alone counts only whole.
    When the words fit two names equally, one of ``strangers`` gives way and any others are all named.
    """
    in_names = Counter(form for name in set(services) for form in set().union(*map(_forms, _words(name))))
    strangers = set(strangers)
    every, telling = {}, {}
    for label in {*labels, *strangers}:
        if words := list(dict.fromkeys(_words(label))):
            every[label] = words
            telling[label] = [word for word in words if all(in_names[form] < 3 for form in _forms(word))]
            if not telling[label] and label in strangers:
                del every[label], telling[label]
    said = [_forms(word) for word in _words(text)]

    def hit(words):
        return {word for word in words if any(_forms(word) & forms for forms in said)}

    named = set()
    while True:
        ranks = {}
        for label, words in telling.items():
            if label in named:
                continue
            if words:
                found = hit(words)
                if words[0] in found or len(found) >= len(words) / 2:
                    ranks[label] = (1, len(found), len(found) / len(words), len(hit(every[label])), label not in strangers)
            elif not named and len(hit(every[label])) == len(every[label]):
                ranks[label] = (0, len(every[label]), 1, 0, True)
        if not ranks:
            return named
        best = max(ranks.values())
        chosen = {label for label, rank in ranks.items() if rank == best}
        used = set().union(*(hit(telling[label] or every[label]) for label in chosen))
        named |= chosen
        said = [forms for forms in said if not any(forms & _forms(word) for word in used)]


def _sentence(text, one):
    """Where the sentence of a number starts and stops, and where the ones before it start."""
    starts = [0, *(match.end() for match in _SENTENCE_END.finditer(text) if match.end() <= one.start)]
    stop = next((match.start() for match in _SENTENCE_END.finditer(text) if match.start() >= one.end), len(text))
    return starts, stop


def _scopes(text, one, others, says):
    """The pieces of a text whose words can belong to a number, the nearest first.

    ``others`` are the numbers of its kind, and ``says`` tells whether a piece names something. A
    sentence puts its names before its numbers or after them, and the first number shows which.
    """
    starts, stop = _sentence(text, one)
    start = starts[-1]
    inside = [other for other in others if start <= other.start < stop]
    if says(text[start : inside[0].start]):
        right = one.start
        for left in [*(other.end for other in reversed(inside) if other.start < one.start), start]:
            yield from reversed(_COMMA.split(text[left:right]))  # A number without a name has the one before it.
            right = left
    else:
        after = min([stop, *(other.start for other in inside if other.start > one.start)])
        yield from _COMMA.split(text[one.end : after])
    for left, right in reversed(list(zip(starts, starts[1:], strict=False))):
        yield text[left:right]


def _own_words(text, one, others):
    """The words between the number before this one and this one, in its own sentence."""
    starts, _stop = _sentence(text, one)
    left = max([starts[-1], *(other.end for other in others if other.start < one.start)])
    return text[starts[-1] : one.start], text[left : one.start]


def _belongs(text, one, others, facts, evidence, together=None) -> str | None:
    """None when a value is the one of what is named beside it, and else what is wrong.

    ``together`` counts what several named services have in common: their sum, or their longest.
    """
    if not facts:
        return "no result of this turn holds it"
    labels = {fact.label for fact in facts}
    strangers = {name for name in evidence.services if not any(name in label for label in labels)}

    def names(part):
        return _named(part, labels, evidence.services, strangers)

    if together is not None:
        sentence, own = _own_words(text, one, others)
        said_so = _TOGETHER.search(own)
        named = names(own) or (names(sentence) if said_so else set())
        for of in evidence.summed:
            if (len(named) > 1 and named <= of) or (said_so and not named):
                if one.value == together([fact.value for fact in facts if fact.label in (named or of)]):
                    return None
    named = next(filter(None, map(names, _scopes(text, one, others, names))), set())
    if stranger := next(iter(sorted(named & strangers)), None):
        return f"no result of this turn holds it for {stranger}"
    if not named:
        return None if {fact.value for fact in facts} == {one.value} else "it is not clear what it belongs to"
    if all(any(fact.label == label and fact.value == one.value for fact in facts) for label in named):
        return None
    return f"a result of this turn holds another value for {', '.join(sorted(named))}"


def _is_offer(text, price, sessions, found, evidence) -> bool:
    """Whether an amount and a number of sessions are one package offer, said in one breath."""
    left, right = sorted((price, sessions), key=lambda one: one.start)
    between = text[left.end : right.start]
    if _COMMA.search(between) or _SENTENCE_END.search(between):
        return False
    if any(left.end <= other.start < right.start for other in found):
        return False
    offers = [fact for fact in evidence.offers if (fact.value, fact.sessions) == (price.value, sessions.value)]
    if not offers:
        return False
    labels = {fact.label for fact in evidence.offers}
    named = _named(_COMMA.split(text[: right.end])[-1], labels, evidence.services)
    return not named or any(fact.label in named for fact in offers)


def _known_days(evidence):
    return {day for day, *_times in [*evidence.moments, *evidence.visits]} | evidence.dates


def _days(text, found, evidence):
    """The days that a text names, each with the dates it can mean."""
    named = [(one.start, one.end, {one.value}) for one in found if one.kind == "date" and one.value]
    known = _known_days(evidence)
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    for one in found:
        if one.kind == "day" and (dates := {day for day in known | near if day.day == one.value}):
            named.append((one.start, one.end, dates))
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

    def named(left, right):
        return [dates for start, end, dates in days if left <= start and end <= right]

    starts, stop = _sentence(text, one)
    first = min(hour.start for hour in hours if hour.start >= starts[-1])
    if named(starts[-1], first):
        return named(starts[-1], one.start)[-1]  # The nearest day before the hour.
    after, before = named(one.end, stop), named(0, one.start)
    return after[0] if after else before[-1] if before else None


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
        for one in _read(_ARABIZI.sub(" ", text.translate(_DIGITS)), today, spelled, any_hour=True):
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
        wrong = None
        if one.kind == "amount":
            offered = any(_is_offer(text, one, other, found, evidence) for other in found if other.kind == "sessions")
            wrong = None if offered else _belongs(named_in, one, same, evidence.prices, evidence, sum)
            if wrong:
                wrong += (
                    ". Name the service beside its own price, or show several prices with {{price}} and their sum with "
                    "{{total}}. Say the price of a package offer together with its sessions. Never repeat an amount "
                    "that the customer named"
                )
        elif one.kind == "minutes":
            wrong = _belongs(named_in, one, same, evidence.minutes, evidence, max)
        elif one.kind == "sessions":
            offered = any(_is_offer(text, other, one, found, evidence) for other in found if other.kind == "amount")
            wrong = None if offered else _belongs(named_in, one, same, evidence.sessions, evidence)
        elif one.kind == "pulses":
            wrong = _belongs(named_in, one, same, evidence.pulses, evidence)
        elif one.kind in {"date", "day"}:
            wrong = _date_problem(one, days, evidence, said_dates)
        elif one.kind == "hour":
            if not one.value & hours and not _hour_holds(text, one, _day_beside(text, one, days, same), evidence):
                wrong = "no result of this turn holds this hour for the day named beside it"
        else:
            wrong = "no result of this turn holds it. Say it in another way, or leave it out"
        if wrong:
            return f"«{one.text.strip()}»: {wrong}."
    return None


def _hour_holds(text, one, day, evidence) -> bool:
    ends_a_range = _RANGE_CUE.search(text[: one.start])
    for of, start, end in evidence.moments:
        # An hour inside a window is a start only when it was looked up, and its end is no start at all.
        if (day is None or of in day) and (start in one.value or (ends_a_range and end in one.value)):
            return True
    starts, stop = _sentence(text, one)
    if _FREE.search(text[starts[-1] : stop]):
        return False
    return any(of in day if day is not None else True for of, at in evidence.visits if at in one.value)


def _date_problem(one, days, evidence, said) -> str | None:
    beside = [
        dates for start, end, dates in days
        if (0 <= one.start - end <= 3 or 0 <= start - one.end <= 3) and not (start <= one.start < end)
    ]
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    known = _known_days(evidence) | said
    if one.kind == "day":
        fits = {day for day in known | near if day.day == one.value}
        return None if fits and any(day in known or beside for day in fits) else "it is not a day of a result of this turn"
    if one.value is None:
        return "it is not a date"
    weekdays = {day.weekday() for dates in beside for day in dates}
    if weekdays and one.value.weekday() not in weekdays:
        return f"it is a {one.value:%A}, and another day is named beside it"
    # context.now lists the next 14 days with their weekdays, and the backend wrote that list.
    if one.value in known or (one.value in near and weekdays):
        return None
    return "it is not a date of a result of this turn"


def as_written_here(text: str, written: str) -> str:
    """The digits that the rest of an Arabic reply has. A name keeps its own, and so does a line in English.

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
