"""Find approved clinic text for a customer question (BL E5, I18-T17).

The clinic keeps one explanatory text. A line that ends with a colon or starts
with # is a heading, and so is a line that is exactly a service name. A heading
that names a service owns the text up to the next heading. The text only
explains: lines that state a price, discount, session length or opening hours
are dropped, because those facts come from the clinic's own tables.
"""

import re
from dataclasses import dataclass

MAX_SECTION = 1000
MAX_HEADING = 160

_DIACRITICS = re.compile(r"[\u064b-\u0652\u0670\u0640]")
_LETTERS = str.maketrans("أإآىة", "ااايه")
_CURRENCY = re.compile(r"جنيه|ج\.\s?م|دولار|ريال|\b(?:egp|usd|eur|gbp|sar)\b|[$€£]", re.IGNORECASE)
_FACT_WORD = re.compile(
    r"\bو?(?:ال|بال|لل|ب|ل)?(?:سعر\w*|اسعار\w*|تكلف\w*|خصم|خصومات|عرض|عروض)\b"
    r"|مده الجلس|مواعيد العمل|مواعيد العياده|ساعات العمل"
    r"|\b(?:prices?|costs?|fees?|discounts?|offers?|opening hours|working hours|session (?:length|duration|takes))\b"
)
_BEFORE = frozenset({"قبل", "before", "pre"})
_AFTER = frozenset({"بعد", "after", "post"})
_STOPWORDS = frozenset({
    "عايز", "عايزه", "ايه", "اعمل", "علي", "هو", "هي", "جلسه",
    "the", "what", "for", "and", "are", "you", "should", "session",
})


@dataclass(frozen=True)
class Section:
    heading: str
    body: str
    services: frozenset[str]


def _normalize(value):
    value = _DIACRITICS.sub("", value.casefold()).translate(_LETTERS)
    return " ".join(re.findall(r"\w+", value))


def _word(value):
    for prefix in ("وال", "بال", "ال", "لل"):
        if value.startswith(prefix) and len(value) - len(prefix) >= 3:
            return value[len(prefix):]
    return value


def _words(value):
    return {_word(word) for word in _normalize(value).split()}


def _named_services(value, names):
    """Service names in the text. A longer name hides the shorter one inside it."""
    text = _normalize(value)
    found = set()
    for name in sorted({_normalize(name) for name in names} - {""}, key=len, reverse=True):
        pattern = rf"(?<!\w)و?(?:ال|بال|لل|ب|ل)?{re.escape(name)}(?!\w)"
        text, count = re.subn(pattern, " | ", text)
        if count:
            found.add(name)
    return frozenset(found)


def _states_operational_fact(line):
    if _CURRENCY.search(line):
        return True
    return bool(re.search(r"\d", line) and _FACT_WORD.search(_normalize(line)))


def _sections(content, names):
    exact = {_normalize(name) for name in names}
    heading, body, after_blank = "", [], True
    groups = [(heading, body)]
    for raw in content.splitlines():
        line = raw.strip()
        if not line:
            after_blank = True
            continue
        title = line.strip("#*•- ").rstrip(":").strip()
        is_heading = 0 < len(title) <= MAX_HEADING and (
            line.startswith("#") or line.rstrip("* ").endswith(":") or _normalize(title) in exact
        )
        # A plain subheading such as "قبل الجلسة:" stays inside its section
        # unless a blank line separates it.
        if is_heading and (after_blank or line.startswith("#") or _named_services(title, names)):
            heading, body = title, []
            groups.append((heading, body))
        elif after_blank and not heading:
            body = [line]
            groups.append((heading, body))
        else:
            body.append(line)
        after_blank = False
    for title, lines in groups:
        kept = "\n".join(line for line in lines if not _states_operational_fact(line))
        # Never cut approved instructions short, and never offer text that
        # imitates a reply placeholder.
        if kept and len(kept) <= MAX_SECTION and "{{" not in title + kept and "}}" not in title + kept:
            services = _named_services(title, names)
            if _states_operational_fact(title):
                title = ""
            yield Section(title, kept, services)


def _opposite_timing(query_words, heading_words):
    return any(
        query_words & asked and not query_words & other and heading_words & other and not heading_words & asked
        for asked, other in ((_BEFORE, _AFTER), (_AFTER, _BEFORE))
    )


def services_with_text(content, names, query):
    """The services whose own text this query did not reach, because it does not have their exact name.

    A query that names a service with a text has searched it, so nothing was left out. One that names a
    service without a text may mean a longer name, such as the same session for one area.
    """
    wanted = _named_services(query, names)
    owned = {name for section in _sections(content, names) for name in section.services}
    if wanted & owned:
        return []
    return [
        name for name in names
        if _normalize(name) in owned
        and (not wanted or any(re.search(rf"(?<!\w){re.escape(one)}(?!\w)", _normalize(name)) for one in wanted))
    ]


def has_general_text(content, names):
    """Whether the clinic wrote something that belongs to no service."""
    return any(not section.services for section in _sections(content, names))


def find_sections(content, names, query):
    """The best matching sections; several only when they match equally well.

    A query that names a service sees that service's own sections or nothing.
    Any other query sees only sections that belong to no service.
    """
    wanted = _named_services(query, names)
    query_words = _words(query)
    service_words = {word for name in wanted for word in _words(name)}
    tokens = {word for word in query_words - service_words - _STOPWORDS if len(word) >= 3}
    scored = []
    for section in _sections(content, names):
        heading_words = _words(section.heading)
        if wanted:
            if not section.services & wanted or _opposite_timing(query_words, heading_words):
                continue
        elif section.services:
            continue
        in_heading = tokens & heading_words
        in_body = (tokens & _words(section.body)) - in_heading
        if not wanted and 2 * (len(in_heading) + len(in_body)) <= len(tokens):
            continue
        scored.append(((len(in_heading), len(in_body)), section))
    best = max((score for score, _ in scored), default=None)
    return [section for score, section in scored if score == best]
