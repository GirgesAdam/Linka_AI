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
_ANY_CURRENCY = re.compile(r"جني[هة]|ج\.\s?م|(?<!\w)(?:ال|ب|و|ل)?(?:دولار|يورو|ريال)(?!\w)|\b(?:EGP|USD|EUR|GBP|SAR)\b|[$€£]", re.IGNORECASE)
_UNITS = (
    ("percent", r"[%٪]|(?:في ال|بال)م(?:[يئ]|ائ|اي)[ةه]|percent\b"),
    ("minutes", r"دقيق[ةه]|دقايق|دقائق|د(?!\w)|min(?:ute)?s?\b"),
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
    re.compile(rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH})(?!\w)(?:\s+(?P<y>\d{{4}}))?", re.IGNORECASE),
    re.compile(rf"(?<!\w)(?:{_MONTH})\s+(?P<d>\d{{1,2}})(?!\d)(?:st|nd|rd|th)?(?:,?\s+(?P<y>\d{{4}}))?", re.IGNORECASE),
)
# A length as people say it.
_SPELLED_LENGTHS = tuple(
    (re.compile(rf"(?<!\w)ب?(?:{words})(?!\w)"), minutes)
    for words, minutes in (
        (r"ساع[ةه]\s+و\s?نص", 90), (r"ساع[ةه]\s+و\s?ربع", 75), (r"ساع[ةه]\s+[إا]لا\s?ربع", 45), ("ساعتين", 120),
        (r"تلات\s?[تأا]?ربا?ع\s+ساع[ةه]", 45), (r"نصف?\s+ساع[ةه]", 30), (r"ربع\s+ساع[ةه]", 15), (r"(?:تلت|ثلث)\s+ساع[ةه]", 20), (r"ساع[ةه]\s+(?:كامل[ةه]|واحد[ةه])", 60),
        (r"ساع[ةه]", 60),
    )
)
# «فاضل لك جلستين»: a balance in words. Elsewhere «جلسة واحدة» says nothing of a balance.
_SPELLED_COUNTS = tuple(
    (re.compile(rf"(?:{words})(?!\w)"), count)
    for words, count in (
        (r"جلس[ةه]\s+واحد[ةه]|one session", 1), ("جلستين|two sessions", 2), (r"[تث]لا?[تث]\s+جلسات", 3), (r"[أا]ربع\s+جلسات", 4),
        (r"خمس\s+جلسات", 5), (r"ست\s+جلسات", 6), (r"سبع\s+جلسات", 7), (r"[تث]ماني?\s+جلسات", 8), (r"تسع\s+جلسات", 9),
        (r"عشر\s+جلسات", 10),
    )
)
_LEFT = re.compile(r"فاضل|متبق|باقي|\bleft\b|remain", re.IGNORECASE)
# «قبل الميعاد بنص ساعة» and «كل ساعة» say when, and not how long a session takes.
_NO_LENGTH = re.compile(
    r"(?:[\d\0]|(?<!\w)(?:كل|أي|اي|أنهي|انهي|كام|آخر|اخر))\s*$|(?<!\w)(?:قبل|بعد|خلال|كمان|استن|before|after)\w*(?:\s+[^\s\d.،,؟!]+){0,2}\s*$"
)
_PART = r"\s*و\s?نص(?:ف)?|\s*و\s?ربع|\s*و\s?(?:تلت|ثلث)|\s*[إا]لا\s?ربع|\s*[إا]لا\s?(?:تلت|ثلث)|\s+w\s?nos+|\s+w\s?rob3|\s+ella\s?rob3"
_PERIOD = (
    r"\s*(?:(?P<am>الصبح|صباح|الفجر|ص(?!\w)|a\.?m\b|el\s?sob7|sob7)"
    r"|(?P<pm>الضهر|الظهر|ضهر|ظهر|بعد الضهر|بعد الظهر|العصر|عصر|المغرب|العشا|مساء|م(?!\w)|p\.?m\b|el\s?(?:dohr|3asr|maghreb))"
    r"|(?P<night>بالليل|بليل|الليل|bel\s?leil|at night))"
)
_HOUR = re.compile(
    rf"(?<![\d:.,/])(?P<h>\d{{1,2}})(?::(?P<min>\d{{2}}))?(?![\d/]|:\d)(?P<part>{_PART})?(?:{_PERIOD})?", re.IGNORECASE
)
_HALF = re.compile(
    r"(?<!\w)(?:(?P<am>الصبح|صباحا?)|الضهر|الظهر|العصر|المغرب|بالليل|مساء)\s+(?:(?:من|بعد|الساع[ةه]|على)\s+)*$"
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
# «للسبت»: «لـ» and the article are one word. The unsure ones are also "for both" and "to the limit", and
# «للاتنين يوم 3/1» is said of both.
_FOR_THE_DAY = re.compile(
    r"(?<!\w)و?(?P<article>ل)ل(?:(?P<sure>سبت|خميس|جمع[ةه]|[أا]حد|[اإ]?ثنين|[تث]لاثاء|تلاتاء|[أا]ربعاء)|[اإ]تنين|تلات|[أا]ربع|حد)(?!\w)"
)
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
    r"(?:(?<!\w)(?:و|ل)?(?:لـ?|لحد|لغاي[ةه]|[إا]لى|to|till|until|by|\w{0,3}خلص\w*(?:\s+على)?)|[-–])\s*(?:الساع[ةه]\s*)?$", re.IGNORECASE
)
_NEXT_HOUR = re.compile(r"\s*(?:و|[أا]و|ولا|or|and|[-–])\s*(?:الساع[ةه]\s*)?$", re.IGNORECASE)
# "after 3 weeks" and "from 4 branches" are no hours.
_COUNTED = re.compile(
    r"\s*(?:[أا]س[ا]?بو?ع|[أا]سابيع|شه[ور]|[أا]يام|يوم(?!\s+(?:ال|[\d\0]))|سن[ةهي]|فروع|خدم|مر[ةها]|دكاتر|مناطق|منطق|[أا]جهز|[أا]لف|[آا]لاف|مي[ةهت]"
    r"|week|month|day|year|branch|time|k\b)", re.IGNORECASE
)
# Words with which our own reply says that a number covers several services at once.
_TOGETHER = re.compile(
    r"[إا]جمالي|مجموع|مع بعض|على بعض|(?:ال|لل)(?:اتنين|تلات[ةه]|خدمتين|منطقتين|جلستين)|كله|زيار[ةه]"
    r"|total|together|both|the visit",
    re.IGNORECASE,
)
_NOON = re.compile(r"(?:بعد|قبل)\s+ال[ضظ]هر")
# An hour of a booked visit is said about that visit, and never as a free time.
_VISIT = re.compile(
    r"(?:ميعاد|معاد|مواعيد|حجوزات|حجز|جلست|زيارت|جلسات)(?:ك|كم|ه)(?!\w)|(?:عندك|ليكي?|لك)\s+(?:ميعاد|معاد|حجز|جلس[ةه])|محجوز|متسجل|متأكد"
    r"|your (?:appointment|booking|visit|session)|booked",
    re.IGNORECASE,
)
_OFFERED = re.compile(r"[نأا]حجز|ينفع|ممكن|ننقل|في[ةه]?\s+(?:ميعاد|معاد)|فاضي|متاح|available|\bfree\b", re.IGNORECASE)
# What says after a number whose it is, as in «550 جنيه للإبط».
_FOR = re.compile(r"\s*\(?\s*(?:لل|ل|على|في|for\b|with\b|on\b)", re.IGNORECASE)
# Between the sessions and the price of one offer. Without a comma a few other words may stand there too.
_OFFER_LINK = re.compile(r"[\s،,:()=–-]*(?:و?(?:بـ?|ب?سعر(?:ها|هم)?|السعر|لـ?|لباق[ةه](?:\s+الـ?)?|for|at|is)[\s:]*)?")
_PACKAGE_PRICE = re.compile(r"(?<!غير )(?<!بدون )(?<!\w)(?:و|ب)?(?:ال|لل)?(?:باق[ةه]|باكدج|package)(?!\w)(?!.*جلس)", re.IGNORECASE)
_USED = re.compile(r"استخدم|استعمل|خلصت|اتعمل|عملت|\bused\b", re.IGNORECASE)
_ANOTHER = re.compile(r"باق|جديد|ال?جلس[ةه]|package|session", re.IGNORECASE)
# «ألف و500»: the digits are only the end of the amount.
_PART_OF_AN_AMOUNT = re.compile(
    r"(?<!\w)و?[بل]?ـ*(?:ال)?(?:(?:[أا]لف(?:ين)?|\w*(?:[آا]لاف|تلاف)|thousand)\s+(?:و|and)?"
    r"|(?:تلا?ت|ربع|خمس|ست|سبع|تمن|تسع)?(?:م[يئا]+(?:ت?[ةه]|تين)|متين)\s+و)\s*$",
    re.IGNORECASE,
)
# What a reply calls any visit or any place, so it never tells one name from another.
_ANY_NAME = frozenset(
    "جلسه جلسات باقه باقات خدمه خدمات زياره ميعاد معاد موعد حجز سعر عرض جهاز فرع عياده دكتور دكتوره"
    " session sessions package service visit appointment booking price offer device branch clinic doctor dr".split()
)
_BESIDE = re.compile(r"[ \t]*[،,(]?[ \t]*(?:يوم|الموافق|بتاريخ|اللي هو|,|on)?\s*")
_FREE = re.compile(
    r"فاضي|فاضى|متاح|ينفع|عندنا|(?<!\w)في[ةه]\s+(?:ميعاد|معاد|مكان)|(?:نقدر|ممكن)\s+[نأا]حجز|available|\bfree\b", re.IGNORECASE
)
# «الأحد 3/1 فاضي» or «لسه فاضي»: right after a date, these say that the day is free. Further away they may be about times
# that are still to be looked up.
_IS_FREE = re.compile(
    r"[ \t،,:*)]*(?:(?:لس\u0651?[ةها]|still)[ \t]+)?(?:(?:فاضي|فاضى|متاح|free|available)(?!\w)|في[ةه]\s+(?:ميعاد|معاد|مواعيد|مكان|[أا]ماكن))",
    re.IGNORECASE,
)
_IF = re.compile(r"(?<!\w)(?:لو|هل|[إا]ذا|if)(?!\w)", re.IGNORECASE)
_NOT = re.compile(r"(?<!\w)(?:مش|مفيش|مافيش|للأسف|لا|ما\w+ش)(?!\w)|محجوز|مشغول|\bnot?\b|n't|unfortunately|taken", re.IGNORECASE)
_AFTER = re.compile(r"(?<!\w)و?(?:(?P<after>بعد|after)|قبل|before)\s+(?:الساع[ةه]\s+)?$", re.IGNORECASE)
_LOOKING = re.compile(r"شوف|راجع|دور|تحب|look|check|would you", re.IGNORECASE)
_COMMA = re.compile(r"[،,](?!\d)")
_SENTENCE_END = re.compile(r"\n|[؟?!؛;]|(?<!\sد)(?<!\sود)(?<!\s[dD]r)\.(?!\d)")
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
    summed: list[frozenset[str]] = field(default_factory=list)  # The labels of several services in one visit.
    offers: list[Fact] = field(default_factory=list)
    minutes: list[Fact] = field(default_factory=list)
    sessions: list[Fact] = field(default_factory=list)
    pulses: list[Fact] = field(default_factory=list)
    # Free: a start, an end that is no start, and what tells this lookup from the others of the turn, or "".
    moments: list[tuple[date, int, int, str]] = field(default_factory=list)
    lookups: set[str] = field(default_factory=set)  # Those names for every lookup, also one that found nothing.
    visits: list[tuple[date, int, str]] = field(default_factory=list)  # Booked: a day, a start and the services.
    dates: set[date] = field(default_factory=set)
    looked: set[date] = field(default_factory=set)  # The days that a lookup of this turn covered.
    titles: set[str] = field(default_factory=set)  # The packages of this turn. Such a name often holds a number.
    hours: set[int] = field(default_factory=set)  # Asked for in a lookup of this turn, so they have no day.
    services: tuple[str, ...] = ()  # Every service of the clinic.
    doctors: tuple[str, ...] = ()  # And every doctor.
    slots: list[tuple[date, int, frozenset[str]]] = field(default_factory=list)  # An exact time, and who is free then.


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
    for match in list(re.finditer(r"جلسات[^\d\n.،]{0,20}:\s*(\d+)(?![\d/:]|\s?(?:جني|EGP))", text)):
        take("sessions", float(match[1]), *match.span())
    for match in list(re.finditer(rf"(?<!\w)(?P<h>\d+\s+ساعات|(?:\d+\s+)?ساع[ةه]|ساعتين)\s+و\s?(?P<min>\d+)\s?(?:{_UNITS[1][1]})", text)):
        whole = 2 if match["h"] == "ساعتين" else int((re.match(r"\d+", match["h"]) or [1])[0])
        take("minutes", whole * 60 + int(match["min"]), *match.span())
    for pattern, minutes in _SPELLED_LENGTHS:
        for match in list(pattern.finditer(text)):
            before, after = _COMMA.split(_SENTENCE_END.split(text[: match.start()])[-1])[-1], text[match.end() :]
            if not (
                _NO_LENGTH.search(before)
                or (re.search(r"(?<!\w)(?:في|من)\s*$", before) and not re.search(r"خد|خلص|مد[ةت]", before))
                or re.match(r"\s*كام", after)
            ):
                take("minutes", minutes, *match.span())
    for pattern, count in _SPELLED_COUNTS:
        for match in list(pattern.finditer(text)):
            before, after = _SENTENCE_END.split(text[: match.start()])[-1], _SENTENCE_END.split(text[match.end() :])[0]
            if _LEFT.search(before[-25:]) or _LEFT.search(after[:15]):
                take("sessions", count, *match.span())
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
    for match in list(re.finditer(rf"(?<![\d:.,])(?:\d{{3,}}(?:\.\d+)?|{_NUMBER.replace('*', '+', 1)})(?!\d|:\d)", text)):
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
        half = _HALF.search(text[: match.start()])
        if re.search(r"يوم\s+$", text[: match.start()]) and not (match["min"] or match["part"]):
            take("day", int(match["h"]), *match.span("h"))
        elif sure:
            value = _hour(match)
            if half and len(value) == 2:  # «الصبح من 6:30»
                value = frozenset(minute for minute in value if (minute < 720) == bool(half["am"]))
            take("hour", value, *match.span())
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
    services of the clinic share tells nothing, nor does a word for any visit, such as «جلسة», and a
    name of such words alone counts only whole. One of ``strangers`` gives way when a name of ours has
    the same words, unless the text says the whole name of the stranger or ours only adds to it. Other
    equals are all named.
    """
    in_names = Counter(form for name in set(services) for form in set().union(*map(_forms, _words(name))))
    strangers = set(strangers)
    packages = set(labels) - strangers - set(services)  # Few, so «باقة الليزر» tells one, whatever the services share.
    every, telling = {}, {}
    for label in {*labels, *strangers}:
        if words := list(dict.fromkeys(_words(label))):
            every[label] = words
            telling[label] = [
                word for word in words
                if not _forms(word) & _ANY_NAME and (label in packages or all(in_names[form] < 3 for form in _forms(word)))
            ]
            if not telling[label] and label in strangers:
                rest = {word for word in words if not _forms(word) & _ANY_NAME}
                if not rest or any(rest <= set(_words(ours)) for ours in set(labels) - strangers):
                    del every[label], telling[label]
    said = [_forms(word) for word in _words(text)]

    def hit(words):
        return {word for word in words if any(_forms(word) & forms for forms in said)}

    ours = [(found, set(telling[label])) for label in telling.keys() - strangers if (found := hit(telling[label]))]
    for label in strangers & telling.keys():
        found, whole = hit(telling[label]), set(telling[label])
        # «التنظيف» is the shorter of «تنظيف بشرة» and «تنظيف بشرة عميق», also when we priced the longer.
        if found and found < whole and any(found <= words and not whole <= name for words, name in ours):
            del telling[label]
    named = set()
    while True:
        ranks = {}
        for label, words in telling.items():
            if label in named:
                continue
            if words:
                found = hit(words)
                if words[0] in found or len(found) >= len(words) / 2:
                    ranks[label] = (1, len(found), words[0] in found, len(found) / len(words), len(hit(every[label])), label not in strangers)
            elif (label in strangers or not named) and len(hit(every[label])) == len(every[label]):
                ranks[label] = (0, len(every[label]), True, 1, 0, True)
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


def _strangers(labels, evidence):
    """The services of the clinic that these labels are not about. «إبط» is not «إبط وبكيني»."""
    about = {part for label in labels for part in (label, label.rpartition(" (")[0], *label.split(" + "))}
    return {name for name in evidence.services if name not in about and not any(label.endswith(f" {name}") for label in labels)}


def _service(label, evidence):
    """The service of a label, without its device."""
    service = label.rpartition(" (")[0]
    return service if service in evidence.services else label


def _whose(text, facts, evidence) -> set[str]:
    """The labels that a piece of text names, or the services that this turn did not read."""
    heads = {}
    for label in {fact.label for fact in facts}:
        service = _service(label, evidence)
        heads[label] = (service, label[len(service) :].strip(" ()"))
    strangers = _strangers(heads, evidence)
    services = _named(text, {service for service, _device in heads.values()}, evidence.services, strangers)
    if services & strangers:
        return services & strangers
    pool = {label: device for label, (service, device) in heads.items() if not services or service in services}
    on_device = _named(text, {device for device in pool.values() if device})
    if on_device or services:
        return {label for label, device in pool.items() if not on_device or device in on_device}
    return set()


def _owner(text, one, others, whose) -> set[str]:
    """What a number is about, by the place where its sentence puts the names.

    A name before the first number means that every name stands before its number, so a number with no
    name of its own has the one before it. Otherwise each name stands after its number. Words such as
    «للإبط» right after a number always say whose it is.
    """
    starts, stop = _sentence(text, one)
    inside = sorted((other for other in others if starts[-1] <= other.start < stop), key=lambda other: other.start)

    def after(number):
        end = min([stop, *(other.start for other in inside if other.start > number.start)])
        return _COMMA.split(text[number.end : end])[0]

    beside = whose(after(one)) if _FOR.match(after(one)) else set()
    if not whose(text[starts[-1] : inside[0].start]):
        if named := whose(after(one)):
            return named
        if len(inside) > 1 and whose(after(inside[0])):
            return set()
    right = one.start
    for left in [*(other.end for other in reversed(inside) if other.start < one.start), starts[-1]]:
        for piece in reversed(_COMMA.split(text[left:right])):
            if named := whose(piece):
                return beside & named or beside or named  # «ليزر الإبط بـ 550 جنيه على Candela»
        right = left
    for left, right in reversed(list(zip(starts, starts[1:], strict=False))):
        if named := whose(text[left:right]):
            return beside & named or beside or named
    return beside


def _together(text, one, others, facts, evidence, count) -> bool:
    """Whether a value is what several services have in common: their sum, or their longest."""
    starts, stop = _sentence(text, one)
    pieces = [starts[-1], *(other.end for other in others if starts[-1] <= other.start < one.start)]
    after = min([stop, *(other.start for other in others if other.start > one.start)])
    said_so = _TOGETHER.search(text[pieces[-1] : one.start]) or _TOGETHER.search(_COMMA.split(text[one.end : after])[0])
    named = _whose(text[pieces[-1] : one.start], facts, evidence)
    if said_so and len(named) < 2:
        ends = [*(other.start for other in others if starts[-1] <= other.start < one.start), one.start]
        named = set().union(*(_whose(text[left:right], facts, evidence) for left, right in zip(pieces, ends, strict=True)))
    known = {fact.label for fact in facts}
    for of in evidence.summed:
        if not (named or of) <= known:
            continue  # A sum beside a covered service needs the words that {{total}} brings with it.
        if (len(named) > 1 and named <= of) or (said_so and not named):
            # A quote and a plan of the same turn both hold the price of a service.
            if one.value == count({fact.label: fact.value for fact in facts if fact.label in (named or of)}.values()):
                return True
    return False


def _belongs(text, one, others, facts, evidence) -> str | None:
    """None when a value is the one of what is named beside it, and else what is wrong."""
    if not facts:
        return "no result of this turn holds it"
    named = _owner(text, one, others, lambda piece: _whose(piece, facts, evidence))
    # A line such as «على Candela: 550» has the service of the line above it.
    services = {_service(fact.label, evidence): fact.label for fact in facts}
    if named and len(services) < len({fact.label for fact in facts}):
        bare = [Fact(service, 0) for service in services]
        of = _owner(text, one, others, lambda piece: _whose(piece, bare, evidence))
        named = of - services.keys() or {label for label in named if not of or _service(label, evidence) in of} or named
    if stranger := next(iter(sorted(named - {fact.label for fact in facts})), None):
        return f"no result of this turn holds it for {stranger}"
    if not named:
        return None if {fact.value for fact in facts} == {one.value} else "it is not clear what it belongs to"
    if all(any(fact.label == label and fact.value == one.value for fact in facts) for label in named):
        return None
    return f"a result of this turn holds another value for {', '.join(sorted(named))}"


def _is_offer(text, price, sessions, found, evidence) -> bool:
    """Whether an amount and a number of sessions are one package offer, said in one breath."""
    offers = {fact.label for fact in evidence.offers if (fact.value, fact.sessions) == (price.value, sessions.value)}
    left, right = sorted((price, sessions), key=lambda one: one.start)
    between = text[left.end : right.start]
    if not offers or any(left.end <= other.start < right.start for other in found):
        return False
    if _COMMA.search(between) or _SENTENCE_END.search(between) or _ANOTHER.search(between):
        if between.count("\n") > (left is sessions) or not _OFFER_LINK.fullmatch(between):
            return False
    starts, _stop = _sentence(text, left)
    if _LEFT.search(re.split(r"\d", text[starts[-1] : left.start])[-1]):
        return False
    both = _Found("offer", None, left.start, right.end, text[left.start : right.end])
    others = [both, *(other for other in found if other.kind == price.kind and other is not price)]
    named = _whose(between, evidence.offers, evidence) or _owner(
        text, both, others, lambda piece: _whose(piece, evidence.offers, evidence)
    )
    return named <= offers if named else {fact.label for fact in evidence.offers} == offers


def _known_days(evidence):
    return {day for day, *_times in [*evidence.moments, *evidence.visits]} | evidence.dates | evidence.looked


def _with_its_article(text, found):
    """«للسبت» as «السبت», in the same length. An unsure word is a day only right before its date."""
    dates = [one.start for one in found if one.kind == "date"]
    for match in _FOR_THE_DAY.finditer(text):
        at, end = match.start("article"), match.end()
        if match["sure"] or any(end <= start and text[end:start].strip() in {"", "الموافق"} for start in dates):
            text = f"{text[:at]}ا{text[at + 1 :]}"
    return text


def _days(text, found, evidence):
    """The days that a text names, each with the dates it can mean."""
    text = _with_its_article(text, found)
    named = [(one.start, one.end, {one.value}) for one in found if one.kind == "date" and one.value]
    known = _known_days(evidence)
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    for one in found:
        if one.kind == "day" and (dates := {day for day in known | near if day.day == one.value}):
            named.append((one.start, one.end, dates))
    other_day = named or any(
        re.search(rf"(?<!\w)(?:و|ل|ب)?(?:{words})(?!\w)", text) for words, _weekday in _DAY_WORDS[3:]
    )
    for words, weekday in _DAY_WORDS:
        for match in re.finditer(rf"(?<!\w)(?:و|ل|ب)?(?:{words})(?!\w)", text, re.IGNORECASE):
            count = _ALSO_A_COUNT.search(match[0]) and not match[0].endswith("اء")
            after = text[match.end() :]
            if count and not (
                text[: match.start()].rstrip().endswith("يوم")
                or _LOOKS_LIKE_A_DAY.match(after)
                or (other_day and not re.match(r"\s*(?:مع|على) بعض", after))
            ):
                continue
            dates = {day for day in known if day.weekday() == weekday}
            named.append((*match.span(), dates or {day for day in near if day.weekday() == weekday}))
    taken = []
    for words, ahead in _RELATIVE:
        for match in re.finditer(rf"(?<!\w)(?:{words})(?!\w)", text, re.IGNORECASE):
            if not any(start <= match.start() < end for start, end in taken):
                taken.append(match.span())
                named.append((*match.span(), {evidence.today + timedelta(days=ahead)}))
    # «10/1 الأحد» is one day, so the hour after it belongs to that date and not to any Sunday.
    exact = [(start, end, dates) for start, end, dates in named if len(dates) == 1]
    return sorted(
        (start, end, next(
            (one for left, right, one in exact if one < dates and _side_by_side(text, left, right, start, end)), dates
        ))
        for start, end, dates in named
    )


def _side_by_side(text, start, end, other_start, other_end):
    """Whether two names of a day stand together, as in «الاتنين الموافق 4/1»."""
    between = text[end:other_start] if end <= other_start else text[other_end:start] if other_end <= start else None
    if between is None or not _BESIDE.fullmatch(between):
        return False
    return text[max(start, other_start)] != "و"  # «الأحد والاتنين» are two days.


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
    return _likely({half * 60 + minute for half in ({hour} if hour > 12 else halves)})


def _likely(hours):
    """Of two halves of the day, only the later one for an hour from 12 to 6: no clinic is open at 3 at night."""
    return {hour for hour in hours if len(hours) == 1 or hour >= 7 * 60}


def said_by_customer(texts: Iterable[str], today: date) -> tuple[set[int], set[date]]:
    """The hours and dates that a customer wrote. Never an amount, a length or a number of sessions:
    repeating one of these would confirm it."""
    hours, dates = set(), set()
    spelled = SPELLED_HOUR.pattern.replace(r"الساع[ةه]\s+", r"(?:الساع[ةه]|بعد|قبل|من|لحد|على|حوالي)\s+", 1)
    for text in texts:
        for one in _read(_ARABIZI.sub(" ", text.translate(_DIGITS)), today, spelled, any_hour=True):
            if one.kind == "hour":
                hours |= _likely(one.value)
            elif one.kind == "date" and one.value:
                dates.add(one.value)
    return hours, dates


@dataclass(frozen=True)
class Heading:
    """What the text says over a list, and beside it on the same line."""

    names: list[set[str]]  # The names that each place says, also by a word that tells one from the others.
    dates: list[set[date]]  # The dates that its days can mean.
    free: list[set[date]]  # And the day named last, when it is called free, as in «يوم الأربع فيه مواعيد فاضية:».
    written: set[str]  # The names that stand in full over this list, and not over an earlier one.
    without: set[str]  # And those of them that the text says have nothing: «فرع المعادي مفيهوش مواعيد».


def headings(pieces: list[str], names: Iterable[str], today: date, known: Iterable[date]) -> list[Heading]:
    """The heading of each list, from the text cut at the places of the lists.

    The closest line above that says a name or a day is the heading. A day also stands over the lists
    that come after, until another day does. What follows a list on its own line belongs to that list.
    """
    names = list(names)
    known = Evidence(today=today, looked=set(known))

    def read(line):
        rest = line.translate(_DIGITS)
        whole, without = set(), set()
        for name in sorted(names, key=len, reverse=True):
            words = name.translate(_DIGITS)
            short = words.removeprefix("فرع ")
            words = short if re.search(r"[^\W\d]", short) else words
            rest, count = re.subn(rf"(?<!\w)[ولب]?{re.escape(words)}(?!\w)", lambda match: " " * len(match[0]), rest)
            if count:
                whole.add(name)
                at = re.search(rf"(?<!\w)[ولب]?{re.escape(words)}(?!\w)", line.translate(_DIGITS))
                if _NOT.search(_COMMA.split(line.translate(_DIGITS)[at.end() :])[0]):
                    without.add(name)
        if any(re.fullmatch(rf"\W*[ولب]?(?:{words})\W*", rest) for words, _weekday in _DAY_WORDS):
            rest = re.sub(r"^\W*", "يوم ", rest)  # Alone over a list, «التلات:» is the day and not "the three".
        found = _read(rest, today, SPELLED_HOUR.pattern)
        days = _days(rest, found, known)
        dates = {day for _start, _end, one in days for day in one}
        # «الخميس فاضي الساعة 8، ولو حابة يوم تاني دي المواعيد:» offers that hour, and the list is something else.
        own_hour = [one.start for one in found if one.kind == "hour" and not any(cue.search(rest[: one.start]) for cue in (_AFTER, _RANGE_CUE))]
        free = [
            one for start, end, one in days[-1:]
            if _calls_the_day_free(rest, _Found("day", None, start, end, rest[start:end]))
            and not any(end <= hour and not _COMMA.search(rest[end:hour]) and _COMMA.search(rest[hour:]) for hour in own_hour)
        ]
        for one in found:  # «15 أكتوبر» is a day, and not the branch «6 أكتوبر».
            rest = rest[: one.start] + " " * (one.end - one.start) + rest[one.end :]
        bare = {name: re.sub(r"\d+", " ", name.translate(_DIGITS)) for name in names}
        shared = Counter(bare.values())
        told = _named(rest, bare.values())
        return whole, whole | {name for name, words in bare.items() if words in told and shared[words] == 1}, dates, free, without

    result, above = [], []
    for index, piece in enumerate(pieces[:-1]):
        beside, line_end, below = piece.partition("\n") if index else ("", "", piece)
        here = [read(line) for line in (below if line_end or not index else beside).split("\n")]
        above += here
        after, line_end, _rest = pieces[index + 1].partition("\n")
        after = read(after) if line_end or index + 2 == len(pieces) else (set(), set(), set(), [], set())
        dates, free = next(((dates, free) for _whole, _said, dates, free, _without in reversed(above) if dates), (set(), []))
        result.append(
            Heading(
                names=[next((said for _whole, said, *_days_said in reversed(here) if said), set()), after[1]],
                dates=[dates, after[2]],
                free=free + after[3],
                written=next((whole if whole == said else set() for whole, said, *_days_said in reversed(here) if said), set()),
                without=next((without for _whole, said, *_days_said, without in reversed(here) if said), set()),
            )
        )
    return result


def says_the_price(text: str, value: str, today: date) -> bool:
    """Whether a text says a verified price that is one amount. Any other value holds more than its number."""
    value = value.translate(_DIGITS).strip()
    facts = _read(value, today, SPELLED_HOUR.pattern)
    if [(one.kind, one.text.strip()) for one in facts] != [("amount", value)]:
        return False
    return any(
        one.kind == "amount" and one.value == facts[0].value
        for one in _read(text.translate(_DIGITS), today, SPELLED_HOUR.pattern)
    )


def problem(text: str, evidence: Evidence, said: Iterable[str] = (), names_from: str | None = None) -> str | None:
    """What is wrong with the first number that does not hold, or None.

    ``said`` holds the customer's messages, the newest last. ``names_from`` is the same text with the
    clinic's names, when ``text`` has blanks for those that hold a digit.
    """
    text = text.translate(_DIGITS)
    named_in = text if names_from is None else names_from
    for title in sorted(evidence.titles, key=len, reverse=True):
        # A name that begins or ends with a number could be a count, as in «6 جلسات».
        if re.fullmatch(r"\D.*\D", title, re.DOTALL):
            text = re.sub(rf"{re.escape(title.translate(_DIGITS))}(?!\w)", lambda match: " " * len(match[0]), text)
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
    # «الضهر» is a time here, and the back in the name of a laser session.
    named_in = _NOON.sub(lambda match: " " * len(match[0]), named_in)
    for one in found:
        if one.kind == "hour":
            named_in = named_in[: one.start] + " " * (one.end - one.start) + named_in[one.end :]
    rest = text
    for one in found:
        rest = rest[: one.start] + " " * (one.end - one.start) + rest[one.end :]
    if match := _ANY_CURRENCY.search(rest):
        return f"«{match[0]}» stands without the amount of a price."

    for one in found:
        same = [other for other in found if other.kind == one.kind]
        wrong = None
        if one.kind in {"amount", "minutes", "sessions", "pulses"}:
            wrong = _owned(text, named_in, one, same, found, evidence)
        elif one.kind in {"date", "day"}:
            wrong = _date_problem(text, one, days, evidence, said_dates)
        elif one.kind == "hour":
            day = _day_beside(text, one, days, same)
            free = _free_there(named_in, one, same, evidence)
            repeated = one.value & hours and (day is None or not evidence.looked or day & (evidence.looked | said_dates))
            if repeated and _says_free(text, one):
                # The customer asked for it, and only a lookup says that it is free. «بعد 6» says less:
                # that the day has free times.
                bound = _AFTER.search(text[: one.start])
                repeated = (bound and not evidence.moments) or any(
                    (day is None or of in day)
                    and any(
                        (end > hour if bound["after"] else start < hour) if bound else start <= hour < max(end, start + 1)
                        for hour in one.value & (hours if bound else evidence.hours)
                    )
                    for of, start, end in free
                )
            if not repeated and not _hour_holds(text, one, day, free, evidence):
                wrong = "no result of this turn holds this hour for the day named beside it"
            wrong = wrong or _doctor_problem(text, one, day, days, same, evidence)
        else:
            wrong = "no result of this turn holds it. Say it in another way, or leave it out"
        if wrong:
            return f"«{one.text.strip()}»: {wrong}."
    return None


def _owned(text, named_in, one, same, found, evidence) -> str | None:
    """What is wrong with an amount, a length or a count."""
    kind = one.kind
    if kind == "minutes" and not evidence.minutes and not re.search(r"\d", one.text):
        return None  # "Half an hour" in a turn that read no session length is about something else.
    facts, together = {
        "amount": (evidence.prices, sum),
        "minutes": (evidence.minutes, max),
        "sessions": (evidence.sessions, None),
        "pulses": (evidence.pulses, None),
    }[kind]
    if kind == "amount" and _PART_OF_AN_AMOUNT.search(text[: one.start]):
        return "it is only a part of an amount. Write the whole amount in digits"
    for other in found:
        pair = (one, other) if (kind, other.kind) == ("amount", "sessions") else (other, one)
        if {kind, other.kind} == {"amount", "sessions"} and _is_offer(named_in, *pair, found, evidence):
            return None
    clause = _clause(text, one)[0]
    if kind == "sessions" and _USED.search(clause) and not _LEFT.search(clause):
        return "a result of this turn holds only the sessions that are left"
    a_package = _PACKAGE_PRICE.search(clause[: clause.find(one.text)]) and not _NOT.search(clause)
    if kind == "amount" and a_package and not any(_PACKAGE_PRICE.search(fact.label) for fact in evidence.prices):
        return NOT_OF_A_PACKAGE
    if kind == "sessions" and one.value == 1 and not evidence.sessions:
        return None  # «1 جلسة» beside the price of one.
    if together:
        sums = [other for other in same if _together(named_in, other, same, facts, evidence, together)]
        if one in sums:
            return None
        same = [other for other in same if other not in sums]
    reason = _belongs(named_in, one, same, facts, evidence)
    if reason and kind == "amount":
        reason += (
            ". Name the service before its own price, or show it with {{price}}, several services together with {{total}} and "
            "one service on several devices with {{device_options}}. Say the price of a package offer together with its "
            "sessions. Never repeat an amount that the customer named"
        )
    return reason


def _clause(text, one):
    """The part of its sentence that holds a number, from comma to comma, and what ends it."""
    starts, stop = _sentence(text, one)
    left = max([starts[-1], *(match.end() for match in _COMMA.finditer(text, starts[-1], one.start))])
    right = min([stop, *(match.start() for match in _COMMA.finditer(text, one.end, stop))])
    return text[left:right], text[right : right + 1]


def _says_free(text, one):
    clause, end = _clause(text, one)
    return bool(_FREE.search(clause)) and end not in {"؟", "?"} and not _LOOKING.search(clause) and not _NOT.search(clause)


def _free_there(text, one, hours, evidence):
    """The free times that a sentence can mean: those of the doctor, service or branch that it names.

    Without a name an hour has to be free in every lookup of the turn.
    """
    lookups = evidence.lookups - {""}
    named = lookups and _owner(text, one, hours, lambda part: _named(part, lookups))
    free = [moment[:3] for moment in evidence.moments if not moment[3]]
    if not lookups:
        return free
    shared = _shared(evidence.moments, named or lookups)
    if named:
        # Said of several, a start that only one of them has can still be its own. An end has to be theirs.
        free += [(day, start, start) for day, start, _end, who in evidence.moments if who in named]
    return free + shared


def _shared(moments, names):
    """The free times that all of these lookups have. Those that start together are shared until the first one ends."""
    ends = {}
    for day, start, end, who in moments:
        if who in names:  # An end at midnight is written 0.
            ends.setdefault((day, start), {}).setdefault(who, set()).add(end if end > start else end + 24 * 60)
    return [
        (*at, end % (24 * 60))
        for at, by in ends.items() if by.keys() >= names
        for end in {min(map(max, by.values())), *set.intersection(*by.values())}
    ]


def _hour_holds(text, one, day, free, evidence) -> bool:
    ends_a_range = _RANGE_CUE.search(text[: one.start])
    for of, start, end in free:
        # An hour inside a window is a start only when it was looked up, and its end is no start at all.
        if (day is None or of in day) and (start in one.value or (ends_a_range and end in one.value)):
            return True
    starts, stop = _sentence(text, one)
    sentence = text[starts[-1] : stop]
    if not _VISIT.search(sentence) and (evidence.looked or _OFFERED.search(sentence)):
        return False
    return any(
        (day is None or of in day) and _whose(_clause(text, one)[0], [Fact(services, 0)], evidence) <= {services}
        for of, at, services in evidence.visits if at in one.value
    )


_DOCTOR = frozenset("د دكتور دكتوره dr doctor".split())
_IN_PLACE_OF = frozenset({"بدل", "بدلا", "مكان", "instead"})
_NOT_FREE = re.compile(r"غير\s+(?:متاح|موجود|فاضي)|(?<!\w)[أا]جاز[ةه](?!\w)|unavailable", re.IGNORECASE)
NOT_OF_A_PACKAGE = "it is the price of one session, and not of a package"


def _doctor_problem(text, one, day, days, hours, evidence) -> str | None:
    """Whether the sentence of a free time names a doctor who is not free then.

    With several hours in one sentence each doctor may belong to any of them. A doctor in a part without an
    hour is only mentioned when the sentence also names one who is free: «سألتي عن د. سارة، والساعة 1 مع د. أحمد». An hour that a booked visit
    of that day has too is left alone, because the name can be the one of that visit. So is a part of the
    sentence about another day, as in «والدكتورة سارة بتيجي السبت».
    """
    starts, stop = _sentence(text, one)
    said_hours = set().union(*(hour.value for hour in hours if starts[-1] <= hour.start < stop))
    free = [(of, start, names) for of, start, names in evidence.slots if start in said_hours and (day is None or of in day)]
    if not any(start in one.value for _of, start, _names in free) or any(
        at in one.value and (day is None or of in day) for of, at, _services in evidence.visits
    ):
        return None
    allowed = set().union(*(names for _of, _start, names in free))
    ends = [match.start() for match in _COMMA.finditer(text, starts[-1], stop)]

    def doctors(said):
        for at, word in enumerate(said):
            whole = {name for name in evidence.doctors if said[at : at + len(_words(name))] == _words(name)}
            titled = at and _forms(said[at - 1]) & _DOCTOR
            # «د. أحمد» can be any doctor of that first name.
            if named := whole or (titled and {name for name in evidence.doctors if _words(name)[:1] == [word]}):
                yield at, named

    offers_another = any(named <= allowed for _at, named in doctors(_words(text[starts[-1] : stop])))
    for left, right in zip([starts[-1], *(end + 1 for end in ends)], [*ends, stop], strict=True):
        clause = text[left:right]
        if offers_another and not any(left <= hour.start < right for hour in hours):
            continue
        if _NOT.search(clause) or _NOT_FREE.search(clause) or any(
            left <= start < right and not dates & {of for of, _start, _names in free} for start, _end, dates in days
        ):
            continue
        said = _words(clause)
        for at, named in doctors(said):
            if not named & allowed and not _IN_PLACE_OF & set(said[max(0, at - 3) : at]):
                return f"{min(named)} is not free then. A result of this turn has {', '.join(sorted(allowed - {''}))} at this time"
    return None


def _calls_the_day_free(text, one):
    """Whether a statement says of a date that it is free: «الأحد 3/1 فاضي», and not «لو الأحد 3/1 فاضي»."""
    clause, end = _clause(text, one)
    before = clause[: clause.find(one.text)]
    open_or_not = any(words.search(before) for words in (_IF, _LOOKING, _NOT))
    return bool(_IS_FREE.match(text[one.end :])) and end not in {"؟", "?"} and not open_or_not


def _date_problem(text, one, days, evidence, said) -> str | None:
    def written(name):
        return bool(re.search(r"\d", text[name[0] : name[1]]))

    def taken(name):
        """Whether it is the weekday of another written date, as in «الأحد 3/1، الاتنين 4/1»."""
        return any(
            written(other) and other[0] != one.start and other[2] <= name[2] and _side_by_side(text, *name[:2], *other[:2])
            for other in days
        )

    named = [name for name in days if not written(name) and not taken(name)]
    near_it = [name for name in named if _side_by_side(text, *name[:2], one.start, one.end)]
    beside = [dates for _start, _end, dates in near_it]
    near = {evidence.today + timedelta(days=ahead) for ahead in range(14)}
    known = _known_days(evidence) | said
    if one.kind == "day":
        fits = {day for day in known | near if day.day == one.value}
        return None if fits and any(day in known or beside for day in fits) else "it is not a day of a result of this turn"
    if one.value is None:
        return "it is not a date"
    weekdays = {day.weekday() for dates in beside for day in dates}
    # «بكرة الاتنين 4/1»: every name of the day has to fit, also the one before the name beside it.
    chain = beside + [
        name[2] for name in named if len(name[2]) == 1 and any(_side_by_side(text, *name[:2], *other[:2]) for other in near_it)
    ]
    if any(one.value.weekday() not in {day.weekday() for day in dates} for dates in chain):
        return f"it is a {one.value:%A}, and another day is named beside it"
    if _calls_the_day_free(text, one) and one.value not in {day for day, *_times in evidence.moments}:
        return "no lookup of this turn says that this day is free"
    # context.now lists the coming days with their weekdays, and the backend wrote that list. A turn
    # that looked days up says only those.
    coming = {evidence.today + timedelta(days=ahead) for ahead in range(7)}
    if one.value in known or (one.value in coming and weekdays and not evidence.looked):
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
