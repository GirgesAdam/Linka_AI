"""A branch's address, phone and weekly hours, word for word from the clinic's own tables (KN-07, RD-14)."""

from app.agent_v3.reply import _arabic_digits

# BranchWorkingHour counts from Monday. The clinic week reads from Saturday.
_WEEK = (5, 6, 0, 1, 2, 3, 4)
_DAYS = {
    "ar": ("الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الأحد"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}


def branch_contact(branch, language):
    """The name, then the address and phone that the clinic has saved. A missing field is not mentioned."""
    english = language == "en"
    parts = [part.strip() for part in (branch.address_line1, branch.address_line2, branch.city) if part and part.strip()]
    lines = [branch.name]
    if parts:
        lines.append(("Address: " if english else "العنوان: ") + (", " if english else "، ").join(parts))
    if branch.phone and branch.phone.strip():
        lines.append(("Phone: " if english else "التليفون: ") + branch.phone.strip())
    return "\n".join(lines)


def branch_week(branch, rows, language):
    """One line for all the days that share the same hours. None when the clinic saved no hours."""
    if not rows:
        return None
    english = language == "en"
    comma = ", " if english else "، "
    by_day = {}
    for row in sorted(rows, key=lambda row: row.start_time):
        by_day.setdefault(row.weekday, []).append(f"{row.start_time:%H:%M}–{row.end_time:%H:%M}")
    days_by_hours = {}
    for day in _WEEK:
        hours = comma.join(by_day.get(day, [])) or ("closed" if english else "مقفول")
        days_by_hours.setdefault(hours, []).append(_DAYS["en" if english else "ar"][day])
    lines = [f"{comma.join(days)}: {hours}" for hours, days in days_by_hours.items()]
    text = "\n".join([branch.name, *lines])
    return text if english else _arabic_digits(text)
