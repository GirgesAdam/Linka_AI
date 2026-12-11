from __future__ import annotations

import re

_DIGIT_TRANSLATION = str.maketrans({
    "\u0660": "0", "\u0661": "1", "\u0662": "2", "\u0663": "3", "\u0664": "4",
    "\u0665": "5", "\u0666": "6", "\u0667": "7", "\u0668": "8", "\u0669": "9",
    "\u06f0": "0", "\u06f1": "1", "\u06f2": "2", "\u06f3": "3", "\u06f4": "4",
    "\u06f5": "5", "\u06f6": "6", "\u06f7": "7", "\u06f8": "8", "\u06f9": "9",
})
_EXPLICIT_CLOCK_RE = re.compile(r"(?<![\d:])([0-2]?\d):([0-5]\d)(?![\d:])")
_RELATIVE_PERIOD_CLOCK_RE = re.compile(
    r"(?<![\w])(?P<direction>بعد|قبل|after|before)\s+(?:الساعة\s*)?"
    r"(?P<hour>1[0-2]|0?[1-9])"
    r"(?:\s*[:.]\s*(?P<minute>[0-5]\d))?\s*"
    r"(?P<period>بالليل|الليل|ليلاً|ليلا|مساءً|مساء|العصر|بعد\s+الظهر|الظهر|"
    r"صباحًا|صباحا|الصبح|صباح|a\.m\.|am|p\.m\.|pm|"
    r"in\s+the\s+(?:morning|afternoon|evening|night))"
    r"(?![\w])",
    re.IGNORECASE,
)


def normalize_decimal_digits(text: str) -> str:
    return text.translate(_DIGIT_TRANSLATION)


def extract_explicit_hhmm_values(text: str) -> list[str]:
    """Return valid colon-formatted clock values without AM/PM reinterpretation."""
    normalized = normalize_decimal_digits(text)
    values: list[str] = []
    for match in _EXPLICIT_CLOCK_RE.finditer(normalized):
        hour = int(match.group(1))
        minute = int(match.group(2))
        if hour > 23:
            continue
        value = f"{hour:02d}:{minute:02d}"
        if value not in values:
            values.append(value)
    return values


def extract_single_explicit_hhmm(text: str) -> str | None:
    values = extract_explicit_hhmm_values(text)
    return values[0] if len(values) == 1 else None



def extract_explicit_relative_time_constraint(text: str) -> tuple[str, str] | None:
    """Extract only an unambiguous before/after clock with an explicit day period.

    This is a narrow time-value normalizer, not an operation router. Callers must
    already have a booking, reschedule, or availability operation from the semantic
    interpreter. Bare 12-hour clocks without an explicit period remain model-owned.
    """
    normalized = normalize_decimal_digits(text)
    matches = list(_RELATIVE_PERIOD_CLOCK_RE.finditer(normalized))
    if len(matches) != 1:
        return None

    match = matches[0]
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or "0")
    period = " ".join(match.group("period").casefold().split())
    if period in {"صباح", "صباحا", "صباحًا", "الصبح", "am", "a.m.", "in the morning"}:
        hour = 0 if hour == 12 else hour
    elif period in {
        "بالليل", "الليل", "ليلا", "ليلاً", "مساء", "مساءً",
        "العصر", "بعد الظهر", "الظهر", "pm", "p.m.",
        "in the afternoon", "in the evening", "in the night",
    }:
        hour = 12 if hour == 12 else hour + 12
    else:
        return None

    direction = match.group("direction").casefold()
    mode = "after" if direction in {"بعد", "after"} else "before"
    return mode, f"{hour:02d}:{minute:02d}"
