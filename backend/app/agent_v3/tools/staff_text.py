"""The words that reception reads about a customer (BL-A22). The model writes most of them."""

import re

_REFERENCE = re.compile(r"(?<![A-Za-z0-9_])[a-z]+(?:_[a-z]+)*_[0-9a-f]{16}(?![A-Za-z0-9_])")

NEEDS_RECEPTION = "العميل محتاج رد من الريسبشن."

SUPPORT_LABELS = {
    "complaint": "شكوى",
    "payment": "سؤال عن الدفع",
    "customer_request": "طلب من العميل",
    "booking_exception": "طلب بخصوص الحجز",
    "other": "متابعة من الريسبشن",
}


def without_references(text, name_of):
    """Put the record's name in place of a V3 reference, or drop the reference.

    A reference means nothing to reception. ``name_of`` gives the name, or None.
    """

    def replace(match):
        name = name_of(match[0])
        # "HydraFacial (service_...)" already has the name.
        return name if name and name not in text else ""

    cleaned = _REFERENCE.sub(replace, text)
    if cleaned == text:
        return text.strip()
    cleaned = re.sub(r"([,،;])(?:\s*[,،;])+", r"\1", cleaned)
    cleaned = re.sub(r"\(\s*[,،;]\s*", "(", cleaned)
    cleaned = re.sub(r"\s*[,،;]?\s*\)", ")", cleaned)
    cleaned = cleaned.replace("()", "")
    cleaned = re.sub(r"[ \t]+(?=[,،.;:)])", "", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip(" ,،;")
