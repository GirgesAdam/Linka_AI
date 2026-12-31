"""The check of the numbers in a reply (BL-A34), without a database.

Every case is one sentence and the results of one turn. A right number that is refused costs a
second try, and a wrong one that passes reaches a customer, so both sides are here.
"""

import unittest
from datetime import date

from app.agent_v3.reply.numbers import (
    Evidence,
    Fact,
    as_written_here,
    asked_hours,
    headings,
    problem,
)

SERVICES = (
    "هيدرافيشل", "كربون ليزر بيل", "بوتوكس", "سكين بوستر", "تنظيف بشرة عميق", "تقشير كيميائي طبي",
    "استشارة جلدية وليزر", "ليزر تجديد البشرة", "ليزر إزالة الشعر - إبط", "ليزر إزالة الشعر - إبط وبكيني",
    "ليزر إزالة الشعر - وجه كامل",
)
SATURDAY = date(2027, 1, 2)
SUNDAY, MONDAY = date(2027, 1, 3), date(2027, 1, 4)
UNDERARM, BOTH_AREAS = SERVICES[-3], SERVICES[-2]


def turn(moments=(), **results):
    named = [(*moment, "")[:4] if len(moment) == 3 else moment for moment in moments]
    results.setdefault("lookups", {who for *_time, who in named})
    return Evidence(today=SATURDAY, services=SERVICES, moments=named, **results)


ONE = turn(prices=[Fact("هيدرافيشل", 180000)], minutes=[Fact("هيدرافيشل", 60)])
TWO = turn(
    prices=[Fact("هيدرافيشل", 180000), Fact("كربون ليزر بيل", 200000)],
    summed=[frozenset({"هيدرافيشل", "كربون ليزر بيل"})],
    minutes=[Fact("هيدرافيشل", 60), Fact("كربون ليزر بيل", 45)],
)
AREAS = turn(prices=[Fact(UNDERARM, 55000), Fact(BOTH_AREAS, 110000)], summed=[frozenset({UNDERARM, BOTH_AREAS})])
DEVICES = turn(prices=[Fact(f"{UNDERARM} (Candela)", 55000), Fact(f"{UNDERARM} (Soprano)", 70000)])
SLOT = turn(moments=[(SUNDAY, 780, 840)], looked={SUNDAY})
WINDOWS = turn(moments=[(SUNDAY, 660, 1065), (MONDAY, 1080, 1320)], looked={SUNDAY, MONDAY})
PACKAGE = turn(sessions=[Fact("باقة إبط ليزر", 3)], dates={date(2027, 3, 1)})
OFFER = turn(prices=[Fact(UNDERARM, 55000)], offers=[Fact(UNDERARM, 270000, 6)])
OFFERS = turn(
    sessions=[Fact("باقة هيدرا هيدرافيشل", 3)],
    prices=[Fact("هيدرافيشل", 180000)],
    offers=[Fact("هيدرافيشل", 700000, 5), Fact("هيدرافيشل", 1200000, 10)],
)
NAMES = ("هيدرافيشل", "كربون ليزر بيل", "سكين بوستر")
THREE = turn(
    prices=[Fact(name, value) for name, value in zip(NAMES, (180000, 200000, 300000), strict=True)],
    minutes=[Fact(name, value) for name, value in zip(NAMES, (60, 45, 90), strict=True)],
    summed=[frozenset(NAMES)],
)
VISIT = turn(visits=[(SUNDAY, 1200, "هيدرافيشل")])
PAIR = turn(prices=[Fact(BOTH_AREAS, 110000)])
TITLED = turn(sessions=[Fact("باقة 6 جلسات ليزر إبط ليزر إزالة الشعر - إبط", 3)], titles={"باقة 6 جلسات ليزر إبط", "6 جلسات"})
TWO_OFFERS = turn(offers=[Fact("هيدرافيشل", 700000, 5), Fact("بوتوكس", 900000, 5)])
OWNER = turn(minutes=[Fact("هيدرافيشل", 60), Fact("كربون ليزر بيل", 45)], prices=[Fact("كربون ليزر بيل", 200000)],
             summed=[frozenset({"هيدرافيشل", "كربون ليزر بيل"})])
HALF_PAST = turn(minutes=[Fact("هيدرافيشل", 90)])
AGAIN = turn(prices=[*TWO.prices, *TWO.prices], minutes=TWO.minutes, summed=TWO.summed)  # Quoted, and then planned.
ARMS, LEGS = "ليزر إزالة الشعر - ذراعين كاملين", "ليزر إزالة الشعر - رجلين كاملتين"
LIMBS = Evidence(today=SATURDAY, services=(*SERVICES, ARMS, LEGS), prices=[Fact(ARMS, 120000)])
ASKED = turn(moments=[(SUNDAY, 780, 960)], looked={SATURDAY, SUNDAY, MONDAY}, hours={780, 840})
VISITS = turn(visits=[(SUNDAY, 1200, "هيدرافيشل"), (MONDAY, 1080, "كربون ليزر بيل")])
DOCTORS = turn(
    moments=[(SUNDAY, 780, 825, "أحمد محمود"), (SUNDAY, 1020, 1065, "سارة علي"), *((SUNDAY, 1140, 1200, who) for who in ("أحمد محمود", "سارة علي"))],
    looked={SUNDAY}, hours={1020},
)
FULL = turn(moments=[(SUNDAY, 780, 840, "هيدرافيشل")], looked={SUNDAY}, hours={780}, lookups={"هيدرافيشل", "بوتوكس"})
# Both branches are free from five, and one of them until later.
NASR, ZAYED = "فرع مدينة نصر", "فرع الشيخ زايد"
BRANCHES = turn(moments=[(SUNDAY, 1020, 1125, NASR), (SUNDAY, 1020, 1305, ZAYED)], looked={SUNDAY}, hours={1020, 1110})
ONE_LATER = turn(moments=[(SUNDAY, 1020, 1125, NASR), (SUNDAY, 1140, 1305, ZAYED)], looked={SUNDAY}, hours={1020})
ONE_FULL = turn(moments=[(SUNDAY, 1020, 1125, NASR)], looked={SUNDAY}, hours={1020}, lookups={NASR, ZAYED})
OTHER_DAY = turn(moments=[(SUNDAY, 1020, 1125, NASR), (MONDAY, 1020, 1305, ZAYED)], looked={SUNDAY, MONDAY}, hours={1020})
UNTIL_MIDNIGHT = turn(moments=[(SUNDAY, 1020, 0, NASR), (SUNDAY, 1020, 1305, ZAYED)], looked={SUNDAY}, hours={1020, 1080})
BOTH = [(SUNDAY, 1020, 1125, who) for who in (NASR, ZAYED)]
PLANNED = turn(moments=[*BOTH, (SUNDAY, 1020, 1065, "")], looked={SUNDAY}, hours={1020, 1080}, lookups={NASR, ZAYED})
AT_FIVE = turn(moments=[*BOTH, *((SUNDAY, 1020, 1065, who) for who in (NASR, ZAYED))], looked={SUNDAY}, hours={1020})
LATE = turn(moments=[(SUNDAY, 1380, 1440, who) for who in (NASR, ZAYED)], looked={SUNDAY}, hours={1320})
NOTHING = turn()


def clinic(*services, of="هيدرافيشل"):
    """A clinic with these other services, and a turn that priced one."""
    return Evidence(today=SATURDAY, services=(of, *services), prices=[Fact(of, 180000)], minutes=[Fact(of, 60)])


GLOW, GLOWS = clinic("كربون ليزر", "جلسة نضارة"), clinic("جلسة نضارة", "جلسة فريش")
LASER = clinic("ليزر كربوني", "بوتوكس", of=UNDERARM)
TWO_LASERS = clinic("ليزر بكيني", "هيدرافيشل", of="ليزر إبط")
INJECTION = clinic("حقن بوتوكس", "ليزر إزالة الشعر")
SHARED = clinic("جلسة ليزر", "ليزر إبط", "ليزر بكيني")
BALANCES = turn(sessions=[Fact(f"باقة ليزر {UNDERARM}", 3), Fact("باقة هيدرافيشل هيدرافيشل", 2)])
FIVE_HUNDRED = turn(prices=[Fact("هيدرافيشل", 50000)])
CLEANING = clinic("تنظيف هوليوود", of="تنظيف بشرة عميق")

HOLDS = [
    (ONE, "سعر جلسة الهيدرافيشل 1800 جنيه ومدتها 60 دقيقة"),
    (ONE, "الجلسة بـ ١٨٠٠ جنيه"),
    (ONE, "الجلسة بـ1,800 جنيه وبتاخد 1 ساعة"),
    (ONE, "The session is 1800 EGP and takes 60 minutes"),
    (TWO, "الهيدرافيشل 1800 جنيه والكربون 2000 جنيه"),
    (TWO, "1800 جنيه للهيدرافيشل و2000 جنيه للكربون ليزر"),
    (TWO, "- هيدرافيشل: 1800 جنيه\n- كربون ليزر بيل: 2000 جنيه"),
    (TWO, "1. هيدرافيشل: 1800 جنيه\n2. كربون ليزر بيل: 2000 جنيه"),
    (TWO, "الهيدرافيشل والكربون مع بعض 3800 جنيه وهياخدوا 60 دقيقة"),
    (TWO, "الاتنين مع بعض 3800 جنيه"),
    (TWO, "الكربون بياخد 45 دقيقة"),
    (AREAS, "ليزر الإبط 550 جنيه، والإبط والبكيني 1100 جنيه"),
    (DEVICES, "على Candela بـ 550 جنيه وعلى Soprano بـ 700 جنيه"),
    (SLOT, "فيه ميعاد الأحد 3/1 الساعة 1 الضهر"),
    (SLOT, "فيه ميعاد يوم الأحد 03/01/2027 الساعة 13:00"),
    (SLOT, "فيه ميعاد الأحد 3 يناير الساعة 1"),
    (SLOT, "فيه ميعاد بكرة الساعة 1 الضهر وتخلصي 2"),
    (WINDOWS, "الأحد متاح من 11 لـ 5:45، والاتنين بعد 6 بالليل"),
    (WINDOWS, "الأحد الساعة 11 الصبح، والاتنين 6 بالليل"),
    (NOTHING, "الأربع 6/1 تحبي الساعة كام؟"),
    (PACKAGE, "فاضل لك 3 جلسات لحد 1/3/2027"),
    (OFFER, "الجلسة بـ 550 جنيه، والباقة 6 جلسات بـ 2700 جنيه"),
    (NOTHING, "أهلًا بحضرتك، هيتسجّل الميعاد باسمك"),  # A letter with a mark on it is no currency.
    (TWO, "الاتنين متاحين عندنا"),  # "The two", and not a Monday.
    (TWO, "الهيدرافيشل بـ 1800 جنيه والكربون بـ 2000 جنيه، والإجمالي 3800 جنيه"),
    (THREE, "الهيدرافيشل والكربون مع بعض 3800 جنيه وهياخدوا 60 دقيقة"),
    (THREE, "التلاتة مع بعض 6800 جنيه"),
    (OFFERS, "باقة 5 جلسات بـ 7000 جنيه وباقة 10 جلسات بـ 12000 جنيه"),
    (OFFERS, "7000 جنيه لـ 5 جلسات، و12000 جنيه لـ 10 جلسات"),
    (OFFERS, "فاضل لك 3 جلسات"),
    (TWO, "الاتنين بـ 3800 جنيه (هيدرافيشل 1800 + كربون 2000)"),
    (DEVICES, "ليزر الإبط بـ 550 جنيه على Candela و700 جنيه على Soprano"),
    (VISIT, "ميعادك الأحد 3/1 الساعة 8 بالليل"),
    (ONE, "الجلسة بتاخد ساعة، وسعرها 1800 ج"),
    (TWO, "الحساب كله 3800 جنيه"),
    (AREAS, "الإبط 550 جنيه، والإبط والبكيني 1100 جنيه، يعني 1650 جنيه للاتنين"),
    (PACKAGE, "الجلسات المتبقية: 3، لحد March 1, 2027"),
    (NOTHING, "آسفين إنك استنيتي نص ساعة"),  # Nothing about a session.
    (WINDOWS, "الأحد 11 الصبح أو الاتنين 6 بالليل"),
    (WINDOWS, "يوم 4 الساعة 6 بالليل فاضي"),
    # One service on two devices: the service stands once, and each device beside its price.
    (DEVICES, "ليزر الإبط على Candela بـ 550 جنيه، وعلى Soprano بـ 700 جنيه"),
    (PAIR, "ليزر الإبط والبكيني بـ 1100 جنيه"),
    (HALF_PAST, "الهيدرافيشل بياخد ساعة و30 دقيقة"),
    (WINDOWS, "الاتنين الموافق 4/1 الساعة 6 بالليل"),
    (WINDOWS, "الاتنين يوم 4/1 بعد 6 بالليل"),
    (WINDOWS, "بعد 6 يوم 4/1"),
    (WINDOWS, "من 6 فرع مدينة نصر يوم الاتنين"),
    (WINDOWS, "January 3rd, 2027 at 11 am"),
    (VISIT, "ميعادك الأحد 3/1 الساعة 8 بالليل، ولو تحبي تغيريه فيه أيام تانية متاحة"),
    (VISIT, "الأحد 3/1 الساعة 8 بالليل، مستنيينك"),
    (OFFER, "باقة 6 جلسات، سعرها 2700 جنيه"),
    (OFFER, "باقة 6 جلسات: 2700 جنيه"),
    (OFFER, "من غير باقة الجلسة بـ 550 جنيه"),
    (clinic("بوتوكس", of="باقة عروسة"), "باقة العروسة بـ 1800 جنيه"),  # A service with such a name.
    (OFFER, "من غير الباقة هتبقى 550 جنيه"),
    (OFFER, "باقة 6 جلسات ليزر إبط بـ 2700 جنيه"),
    (OFFER, "الباقة بـ 2700 جنيه لـ 6 جلسات"),
    (TWO_OFFERS, "باقة 5 جلسات هيدرافيشل بـ 7000 جنيه، وباقة 5 جلسات بوتوكس بـ 9000 جنيه"),
    (TITLED, "عندك باقة 6 جلسات ليزر إبط، فاضل فيها 3 جلسات"),
    (OWNER, "الهيدرافيشل والكربون مع بعض 60 دقيقة"),
    (turn(sessions=[Fact("باقة هيدرا هيدرافيشل", 2)]), "فاضل لك جلستين"),
    (ONE, "الهيدرافيشل:\n1800 جنيه"),
    (AGAIN, "الهيدرافيشل والكربون مع بعض 3800 جنيه"),
    (TWO, "الهيدرافيشل ساعة والكربون 45 دقيقة"),
    (ONE, "تعالي قبل الميعاد بنص ساعة"),
    (ONE, "البوتوكس عندنا نوعه نيورونوكس"),
    (SLOT, "Sunday the 3rd of January at 1 PM is free"),
    (DEVICES, "Soprano بـ 700 وCandela بـ 550 لليزر الإبط"),
    (LIMBS, "ليزر الذراعين كاملين بـ 1200 جنيه"),
    (OFFER, "2700 جنيه لباقة الـ 6 جلسات"),
    (WINDOWS, "بكرة الأحد 3/1 الساعة 11 الصبح"),
    (ASKED, "الأحد الساعة 2 الضهر فاضي"),  # Inside a free window, and this turn looked it up.
    (ASKED, "الاتنين الساعة 1 الضهر مش فاضي"),
    (ASKED, "تحبي أشوفلك المتاح الاتنين بعد 1؟"),
    (ASKED, "المواعيد الفاضية الأحد بعد الساعة 1"),
    (WINDOWS, "متاح الأحد 3/1 والاتنين 4/1"),
    (WINDOWS, "المتاح الأحد 3/1، الاتنين 4/1"),
    (WINDOWS, "الأحد 3/1\nالاتنين 4/1"),
    (WINDOWS, "الأحد 3 يناير والاتنين 4 يناير"),
    (WINDOWS, "الأحد والاتنين 4/1"),
    (WINDOWS, "بكرة الأحد 3/1 والاتنين 4/1"),
    (WINDOWS, "Sunday 3/1, Monday 4/1"),
    (VISITS, "عندك ميعاد هيدرافيشل الأحد 3/1 الساعة 8 بالليل، وميعاد كربون الاتنين 4/1 الساعة 6 بالليل"),
    (VISIT, "ميعادك الأحد 3/1 الساعة 8 بالليل، تحبي نضيف البوتوكس عليه؟"),
    (FULL, "الهيدرافيشل فاضي الأحد الساعة 1 الضهر"),
    # A word for any visit is no name, also in a clinic where a service starts with it.
    (GLOW, "سعر الهيدرافيشل ١٨٠٠ جنيه والجلسة ساعة تقريبًا"),
    (GLOW, "الهيدرافيشل بـ 1800 جنيه، والجلسة بتاخد 60 دقيقة"),
    (GLOWS, "سعر الجلسة 1800 جنيه"),
    (clinic("زيارة منزلية"), "الزيارة كلها 60 دقيقة"),
    (clinic("حجز كشف"), "حجز الهيدرافيشل بـ 1800 جنيه"),
    # A word that two services share fits the one that this turn priced.
    (LASER, "جلسة الليزر بـ 1800 جنيه"),
    (CLEANING, "جلسة التنظيف بـ 1800 جنيه"),
    (clinic("ليزر إزالة الشعر", UNDERARM, BOTH_AREAS, of=SERVICES[-1]), "جلسة ليزر إزالة الشعر بـ 1800 جنيه"),
    (ONE, "سعر الخدمة 1800 جنيه"),  # It ends like «مية», a hundred.
    (ONE, "القيمة 1800 جنيه"),
    (BALANCES, "باقة الليزر فاضل فيها 3 جلسات، وباقة الهيدرافيشل فاضل فيها 2 جلسات"),
    (BALANCES, "فاضل لك 3 جلسات في باقة الليزر"),
    (FULL, "الأحد الساعة 1 فاضي للهيدرافيشل، بس البوتوكس مش فاضي"),
    (DOCTORS, "الأحد الساعة 5 فاضي عند د. سارة"),
    (DOCTORS, "د. أحمد الأحد الساعة 1 الضهر، ود. سارة الساعة 5"),
    (DOCTORS, "الأحد الساعة 7 بالليل فاضي"),  # Free with both.
    (PACKAGE, "لسه ما استخدمتيش ولا جلسة، وفاضل لك 3 جلسات"),
    (PACKAGE, "تمام اتعمل الحجز، وفاضل لك 3 جلسات في الباقة"),
    (TWO, "الكربون بـ 2000 جنيه. تحبي تيجي ساعة كام؟"),
    (TWO, "الكربون بـ 2000 جنيه، يناسبك أنهي ساعة؟"),
    (DEVICES, "ليزر الإبط:\n- على Candela 550 جنيه\n- على Soprano 700 جنيه"),
    (turn(minutes=[Fact("هيدرافيشل", 45)]), "الجلسة بتاخد تلات تربع ساعة"),
    (VISIT, "ميعاد الهيدرافيشل الأحد 3/1 الساعة 8 بالليل"),
    # A start that two lookups share, also when their free times end apart.
    (BRANCHES, "الأحد بعد 5 بالليل فيه مواعيد فاضية في الفرعين"),
    (BRANCHES, "الأحد الساعة 5 بالليل متاح في الفرعين"),
    (BRANCHES, "الأحد:\n- فرع مدينة نصر: من 5 لـ 6:45 بالليل\n- فرع الشيخ زايد: من 5 لـ 9:45 بالليل"),
    (PLANNED, "الأحد من 5 لـ 6:45 بالليل فاضي في الفرعين"),
    (PLANNED, "الأحد بعد 6 بالليل فيه مواعيد فاضية في الفرعين"),
    (UNTIL_MIDNIGHT, "الأحد بعد 5 بالليل فيه مواعيد فاضية في الفرعين"),
    # Two names in one part of a sentence, and each has its own time or none.
    (ONE_LATER, "في فرع مدينة نصر وفرع الشيخ زايد الأحد فيه الساعة 5 بالليل و7 بالليل"),
    (ONE_FULL, "فرع الشيخ زايد مفيهوش مواعيد الأحد لكن فرع مدينة نصر فاضي الساعة 5 بالليل"),
    (ONE_FULL, "الأحد الساعة 5 بالليل متاح في فرع مدينة نصر بدل فرع الشيخ زايد"),
    (OTHER_DAY, "الساعة 5 بالليل متاح الأحد في فرع مدينة نصر والاتنين في فرع الشيخ زايد"),
    (LATE, "الأحد بعد 10 بالليل فيه مواعيد فاضية في الفرعين"),
    (BRANCHES, "الأحد الساعة 5 بالليل متاح في فرع مدينة نصر وفرع الشيخ زايد"),
    (AT_FIVE, "الأحد من 5 لـ 5:45 بالليل فاضي في الفرعين"),
    (AT_FIVE, "الأحد من 5 لـ 6:45 بالليل فاضي في الفرعين"),
    (ONE_LATER, "الأحد فاضي الساعة 5 بالليل في فرع مدينة نصر والساعة 7 بالليل في فرع الشيخ زايد"),
    (SLOT, "فيه ميعاد الحد 3/1 الساعة 1 الضهر"),  # Sunday as customers write it.
]
FAILS = [
    # Said of both branches, and true of one.
    (BRANCHES, "الأحد من 5 لـ 9:45 بالليل فاضي في الفرعين"),
    (BRANCHES, "فرع مدينة نصر فاضي الأحد من 5 لـ 9:45 بالليل"),
    (BRANCHES, "الأحد من 5 لـ 9:45 بالليل فاضي في فرع مدينة نصر وفرع الشيخ زايد"),
    (BRANCHES, "الأحد فيه مواعيد من 5 لـ 9:45 بالليل في فرع مدينة نصر وفرع الشيخ زايد"),
    (UNTIL_MIDNIGHT, "الأحد من 5 لـ 12 بالليل فاضي في الفرعين"),
    (BRANCHES, "الأحد بعد 6:30 بالليل فيه مواعيد فاضية في الفرعين"),  # The last start of one is over by then.
    (ONE_LATER, "الأحد الساعة 5 بالليل متاح في الفرعين"),
    (ONE_LATER, "الأحد من 5 بالليل فاضي في الفرعين"),
    (ONE_LATER, "فرع الشيخ زايد فاضي الأحد الساعة 5 بالليل"),
    (ONE_FULL, "الأحد بعد 5 بالليل فيه مواعيد فاضية في الفرعين"),
    (ONE_FULL, "الأحد الساعة 5 بالليل متاح في الفرعين"),
    (OTHER_DAY, "الأحد الساعة 5 بالليل متاح في الفرعين"),
    (SLOT, "فيه ميعاد الحد 4/1 الساعة 1"),
    (ONE, "الجلسة 1900 جنيه"),
    (ONE, "الجلسة 18000"),
    (ONE, "البوتوكس بـ 1800 جنيه"),
    (ONE, "الهيدرافيشل بـ 1800 جنيه، والبوتوكس كمان بـ 1800 جنيه"),
    (ONE, "الجلسة 1800 دولار"),
    (ONE, "السعر ألف وتمنمية جنيه"),
    (ONE, "خصم 20%"),
    (ONE, "مدتها 45 دقيقة"),
    (ONE, "كلمنا على 01001234567"),
    (TWO, "الهيدرافيشل 2000 جنيه والكربون 1800 جنيه"),
    (TWO, "2000 جنيه للهيدرافيشل و1800 جنيه للكربون ليزر"),
    (TWO, "الهيدرافيشل 3800 جنيه"),
    (TWO, "السعر 1800 جنيه"),
    (TWO, "الكربون بياخد 60 دقيقة"),
    (AREAS, "ليزر الإبط 1100 جنيه، والإبط والبكيني 550 جنيه"),
    (DEVICES, "على Candela بـ 700 جنيه وعلى Soprano بـ 550 جنيه"),
    (DEVICES, "الإبط بـ 550 جنيه"),
    (SLOT, "فيه ميعاد الاتنين 3/1 الساعة 1"),
    (SLOT, "فيه ميعاد الأحد 3/1 الساعة 1 الصبح"),
    (SLOT, "فيه ميعاد الأحد 3/1 الساعة 3"),
    (SLOT, "فيه ميعاد الأحد 10/1 الساعة 1"),
    (WINDOWS, "الأحد الساعة 8 بالليل فاضية"),
    (WINDOWS, "الساعة 7 بالليل يوم الأحد"),
    (WINDOWS, "الأحد الساعة ستة ونص"),
    (NOTHING, "6/1 تحبي الساعة كام؟"),
    (PACKAGE, "فاضل لك 5 جلسات"),
    (OFFER, "الجلسة بـ 2700 جنيه"),
    (OFFER, "الباقة بـ 550 جنيه"),  # The price of one session.
    (OFFER, "سعر الباقة 550 جنيه"),
    # A service that this turn did not price, on either side of the number and by its short name.
    (ONE, "1800 جنيه للبوتوكس"),
    (ONE, "الجلسة بتاخد ساعة ونص"),
    (ONE, "الجلسة بتاخد نص ساعة"),
    (OFFER, "باقة الوجه الكامل 6 جلسات بـ 2700 جنيه"),
    (SLOT, "الأحد 10 يناير الساعة 1 الضهر"),
    (NOTHING, "الخميس 14 يناير تحبي الساعة كام؟"),  # Not the coming one, and nobody looked it up.
    (ONE, "تنظيف البشرة بـ 1800 جنيه"),
    (ONE, "ليزر الإبط بـ 1800 جنيه"),
    (ONE, "البوتوكس بياخد 60 دقيقة"),
    (ONE, "عندنا بوتوكس. الجلسة بـ 1800 جنيه"),
    (THREE, "الهيدرافيشل والكربون مع بعض 6800 جنيه"),
    (THREE, "الهيدرافيشل والكربون هياخدوا 90 دقيقة"),
    (OFFERS, "باقة 5 جلسات بـ 12000 جنيه وباقة 10 جلسات بـ 7000 جنيه"),
    (OFFERS, "الجلسة بـ 7000 جنيه، وعندنا باقة 5 جلسات"),
    (OFFERS, "فاضل لك 5 جلسات"),
    (OFFERS, "فاضل لك 5 جلسات، والباقة الجديدة بـ 7000 جنيه"),
    (TWO, "الكربون بـ 2000 جنيه وبياخد 60 دقيقة، والهيدرافيشل بـ 1800 جنيه"),
    # A booked visit is no free time, and the end of a window is no start.
    (VISIT, "الأحد الساعة 8 بالليل فاضية"),
    (WINDOWS, "الأحد الساعة 5:45 فاضية"),
    (WINDOWS, "الأحد الساعة 2 فاضية"),  # Inside the window, and nobody looked it up.
    (WINDOWS, "الاتنين الساعة 10 بالليل فاضية"),
    (WINDOWS, "يوم 3 الساعة 6 بالليل فاضي"),
    # A small number is an hour only when the sentence says so.
    (WINDOWS, "في خصم 11 في المائة"),
    (WINDOWS, "الأحد في خصم 11 بالمية"),
    (WINDOWS, "كل 6 أسابيع"),
    (WINDOWS, "بعد 6 أسابيع"),
    (WINDOWS, "عندنا 6 فروع"),
    (WINDOWS, "الجلسة بـ 6 ألف"),
    # A sentence with a name before its number never borrows one from another sentence.
    (TWO, "- كربون ليزر بيل: 2000 جنيه\n- هيدرافيشل: 2000 جنيه"),
    (TWO, "عندنا الكربون. الهيدرافيشل بـ 2000 جنيه، والكربون بـ 1800 جنيه"),
    (TWO, "الهيدرافيشل حلو، والسعر 1800 جنيه للكربون"),
    (ONE, "الهيدرافيشل بـ 1800 جنيه.\nالبوتوكس بـ 1800 جنيه."),
    (DEVICES, "Candela: 550 جنيه\nSoprano: 550 جنيه"),
    # A part of a name is the name of another service.
    (PAIR, "ليزر الإبط بـ 1100 جنيه"),
    (PAIR, "ليزر إزالة الشعر - إبط بـ 1100 جنيه"),
    (DEVICES, "ليزر الإبط على Candela بـ 700 جنيه، وعلى Soprano بـ 550 جنيه"),
    (HALF_PAST, "الهيدرافيشل بياخد ساعة و15 دقيقة"),
    (turn(minutes=[Fact("هيدرافيشل", 30)]), "الهيدرافيشل بياخد ساعة و30 دقيقة"),
    (turn(prices=[Fact("هيدرافيشل", 50000)]), "الهيدرافيشل بـ ألف و500 جنيه"),
    (WINDOWS, "الاتنين يوم 3/1 الساعة 11"),
    (WINDOWS, "الاتنين الموافق 3/1"),
    (SLOT, "10/1 الأحد الساعة 1"),
    (VISIT, "نقدر نحجزلك الأحد الساعة 8 بالليل"),
    (VISIT, "ينفع الأحد الساعة 8 بالليل"),
    (VISIT, "فيه ميعاد الأحد الساعة 8 بالليل"),
    (OFFER, "باقة 6 جلسات بـ 2700 جنيه للوجه الكامل"),
    (OFFER, "باقة الوجه الكامل، 6 جلسات بـ 2700 جنيه"),
    (OFFER, "1 جلسة = 2700 جنيه\n6 جلسات = 550 جنيه"),
    (TWO_OFFERS, "باقة 5 جلسات بـ 7000 جنيه"),
    (TWO_OFFERS, "باقة 5 جلسات هيدرافيشل بـ 9000 جنيه"),
    (OFFER, "فاضل لك 6 جلسات بـ 2700 جنيه"),
    (TITLED, "فاضل لك 6 جلسات"),
    (OWNER, "الهيدرافيشل بـ 2000 جنيه"),
    (OWNER, "الهيدرافيشل والكربون مع بعض 2000 جنيه"),
    (PACKAGE, "فاضل لك جلستين"),
    (PACKAGE, "فاضلك خمس جلسات"),
    (PACKAGE, "عندك جلستين متبقيين"),
    (PACKAGE, "استخدمتي 3 جلسات"),
    (AGAIN, "الهيدرافيشل والكربون مع بعض 7600 جنيه"),
    (TWO, "جلسة الكربون ساعة بس"),
    (LIMBS, "ليزر الرجلين كاملين بـ 1200 جنيه"),
    (WINDOWS, "بكرة الاتنين 4/1 الساعة 6 بالليل"),
    (WINDOWS, "الاتنين الصبح من 6 لـ 10"),
    (ASKED, "الاتنين الساعة 1 الضهر فاضي"),  # Asked for and looked up, and this turn found nothing that day.
    (VISIT, "ميعاد البوتوكس الأحد 3/1 الساعة 8 بالليل"),
    (ONE, "الجلسة بـ 100 يورو"),
    (DEVICES, "ليزر الوجه الكامل:\n- على Candela 550 جنيه\n- على Soprano 700 جنيه"),
    (ASKED, "يوم الاتنين فاضي بعد 1"),
    (ASKED, "الاتنين الساعة 1 الضهر فاضي، تحبي أحجزلك؟"),
    (ASKED, "مفيش مشكلة، الاتنين الساعة 1 الضهر فاضي"),
    (ASKED, "تمام، نقدر نحجزلك الاتنين الساعة 1 الضهر"),
    (ASKED, "أيوه، عندنا الاتنين الساعة 1 الضهر"),
    (WINDOWS, "الأحد 4/1 والاتنين 3/1"),
    (VISITS, "ميعاد الكربون الأحد 3/1 الساعة 8 بالليل"),
    (DOCTORS, "د. سارة فاضية الأحد الساعة 1 الضهر"),
    (FULL, "البوتوكس فاضي الأحد الساعة 1 الضهر"),  # Looked up as well, and nothing was free.
    (FULL, "الأحد الساعة 1 الضهر فاضي"),
    (GLOW, "جلسة النضارة بـ 1800 جنيه"),
    (ONE, "تجديد البشرة بـ 1800 جنيه"),
    (ONE, "الهيدرافيشل وتجديد البشرة بـ 1800 جنيه"),
    (ONE, "الهيدرافيشل بـ 1800 جنيه، والبشرة بـ 1800 جنيه"),
    (GLOW, "جلسة نضارة بـ 1800 جنيه"),
    (GLOW, "النضارة بـ 1800 جنيه"),
    (GLOW, "الهيدرافيشل بـ 1800 جنيه، وجلسة النضارة بـ 1800 جنيه"),
    (GLOWS, "جلسة الفريش 60 دقيقة"),
    (LASER, "الليزر الكربوني بـ 1800 جنيه"),
    (CLEANING, "تنظيف هوليوود بـ 1800 جنيه"),
    # Two services at one price, when this turn priced one of them.
    (TWO_LASERS, "ليزر الإبط والبكيني بـ 1800 جنيه"),
    (TWO_LASERS, "ليزر الإبط وليزر البكيني بـ 1800 جنيه"),
    (clinic("PRP للشعر", of="PRP للبشرة"), "PRP للبشرة وPRP للشعر بـ 1800 جنيه"),
    (clinic("PRP للشعر", of="PRP للبشرة"), "PRP للشعر بـ 1800 جنيه"),
    (INJECTION, "الهيدرافيشل والبوتوكس بـ 1800 جنيه"),
    (INJECTION, "الهيدرافيشل وإزالة الشعر بـ 1800 جنيه"),
    (ONE, "الهيدرافيشل والبوستر بـ 1800 جنيه"),
    (TWO, "الهيدرافيشل والكربون والبوستر مع بعض بـ 3800 جنيه"),
    (SHARED, "جلسة الليزر بـ 1800 جنيه"),
    (clinic(UNDERARM, "ليزر إزالة الشعر - بكيني"), "الهيدرافيشل وإزالة الشعر بـ 1800 جنيه"),
    (clinic("ليزر بكيني", "تفتيح إبط", "تفتيح بكيني", of="ليزر إبط"), "الإبط والبكيني بـ 1800 جنيه"),
    (clinic("فيلر شفايف", "توريد شفايف"), "الهيدرافيشل والشفايف بـ 1800 جنيه"),
    (clinic("تنظيف بشرة", of="تنظيف بشرة عميق"), "التنظيف بـ 1800 جنيه"),
    (clinic("ليزر منطقة واحدة", of="ليزر جسم كامل"), "ليزر المنطقة بـ 1800 جنيه"),
    (BALANCES, "باقة الليزر فاضل فيها 2 جلسات"),
    (clinic("ليزر إزالة الشعر", UNDERARM, BOTH_AREAS), "الهيدرافيشل وليزر إزالة الشعر بـ 1800 جنيه"),
    *((FIVE_HUNDRED, f"الهيدرافيشل {amount}500 جنيه") for amount in (
        "بـألف و", "بألف و", "بـ ألف و", "وبألفين و", "ألف ", "بـ مية و", "بـ تلتمية و", "بـ متين و", "بخمسمية و", "بـ 3 آلاف و",
        "بـ خمس تالاف و", "بـ تلاتالاف و", "بخمستلاف و", "بـ تلاتمية و",
    )),
    (DOCTORS, "الأحد الساعة 1 الضهر فاضي"),  # Only with one of the two, and the sentence does not say which.
    (TWO, "الكربون بيخلص في ساعة"),
    (TWO, "الكربون بياخد أكتر من ساعة"),
]
SAID = [  # Evidence, the customer's messages, the reply, whether it holds.
    (NOTHING, ["ba3d 6 plz"], "بعد الساعة 6 في مدينة نصر", True),
    (NOTHING, ["ba3d 6 plz"], "بعد الساعة ستة في مدينة نصر", True),
    (NOTHING, ["7 w nos"], "الساعة 7 ونص في مدينة نصر", True),
    (NOTHING, ["بعد ستة"], "بعد 6 في مدينة نصر", True),
    (NOTHING, ["el sa3a 1 fadya?"], "الساعة 3 في مدينة نصر", False),  # The 3 of "sa3a" is a letter.
    (NOTHING, ["mn 12 le 3"], "من 12 لـ 3", True),
    (NOTHING, ["بعد 6"], "بعد 6 الصبح", False),
    (SLOT, ["ينفع 3؟"], "الأحد الساعة 3 مش فاضية", True),
    # The turn looked times up, so an hour of an older message is not enough.
    (SLOT, ["ينفع 3؟", "طب الساعة 1؟"], "الأحد الساعة 3 فاضية", False),
    # What the customer asked for stays with the day that was looked up.
    (SLOT, ["ينفع الأحد 3؟"], "الاتنين الساعة 3 فاضية", False),
    (VISIT, ["عايزة بعد 6", "مدينة نصر"], "بعد الساعة 6 في مدينة نصر", True),
    # The customer named the day, and only a lookup says that it is free.
    (NOTHING, ["عايزة الأحد 3/1"], "الأحد 3/1 فاضي", False),
    (NOTHING, ["عايزة 20/1"], "20/1 متاح", False),
    (NOTHING, ["عايزة 20/1"], "20/1 تحبي الساعة كام؟", True),
    (SLOT, ["عايزة الأحد 3/1"], "الأحد 3/1 فاضي", True),
    (ONE, ["شفته بـ 1999"], "الإعلان 1999 جنيه لسه شغال", False),
    (ONE, ["في خصم 20%؟"], "أيوه في خصم 20%", False),
    (NOTHING, ["ينفع 5؟"], "الساعة 5 فاضية، تحبي أحجزلك؟", False),
    (WINDOWS, ["ينفع الأحد بعد 6؟"], "الأحد فاضي بعد 6", False),
    (SLOT, ["عايزة ليزر 2 منطقة"], "الأحد الساعة 2 الضهر فاضية", False),
    (PACKAGE, ["فاضلي 5 جلسات صح؟"], "أيوه، فاضل 5 جلسات", False),
]


FOR_A_DAY = [  # Evidence, a day after «لـ» with its article, whether it holds. Today is a Saturday.
    # The coming days are in context.now, so their dates may be named beside their weekday.
    (NOTHING, "تحبي نكمّل الحجز للأحد 3/1؟", True),
    (NOTHING, "تحبي نكمّل الحجز للخميس ٠٧/٠١/٢٠٢٧؟", True),
    (NOTHING, "تحبي نكمّل الحجز للاتنين 4/1؟", True),
    (NOTHING, "تحبي نكمّل الحجز للجمعة أو للخميس 7/1؟", True),
    (SLOT, "ميعاد للأحد 3/1 الساعة 1 الضهر", True),
    (SLOT, "ميعاد للأحد الساعة 1 الضهر", True),
    (NOTHING, "تحبي نكمّل الحجز للخميس 14/1؟", False),  # Not the coming one, and nobody looked it up.
    (NOTHING, "تحبي نكمّل الحجز للجمعة 7/1؟", False),
    (SLOT, "ميعاد للاتنين 3/1", False),
    (SLOT, "ميعاد للأربع 3/1", False),
    (WINDOWS, "فيه ميعاد للاتنين 4/1 الساعة 11 الصبح", False),  # Free on the Sunday.
    # These words mean a day only beside its date: «للاتنين» is also "for both", and «للحد» "to the limit".
    (TWO, "السعر للاتنين 3800 جنيه", True),
    (SLOT, "السعر واحد للاتنين، والميعاد الساعة 1 الضهر", True),
    (SLOT, "وصلنا للحد الأقصى، والميعاد الساعة 1 الضهر", True),
    (SLOT, "الميعاد للاتنين يوم 3/1 الساعة 1 الضهر", True),
    (SLOT, "الميعاد للاتنين، 3/1 الساعة 1", True),
    (SLOT, "الحجز للاتنين (3/1)", True),
    (NOTHING, "تحبي نكمّل الحجز للاتنين الموافق 4/1؟", True),
    # A day that this turn did not look up may be named, and only a lookup says that it is free.
    (NOTHING, "الأحد 3/1 فاضي", False),
    (NOTHING, "الأحد 3/1 فيه مواعيد كتير", False),
    (NOTHING, "الأحد 3/1، فاضي", False),
    (NOTHING, "**الأحد 3/1**: متاح", False),
    (NOTHING, "الأحد 3/1 فاضي لو حابة", False),
    (NOTHING, "الأحد 3/1 فاضي، تحبي أحجزلك؟", False),
    (ASKED, "الاتنين 4/1 فاضي", False),  # Looked up, and this turn found nothing that day.
    (VISIT, "الأحد 3/1 فاضي", False),
    (NOTHING, "الأحد 3/1 لسه فاضي", False),
    (NOTHING, "**الأحد 3/1** لسة متاح", False),
    (NOTHING, "الأحد 3/1 لسّه فاضي", False),
    (NOTHING, "الأحد 3/1 لسا فاضي", False),
    (NOTHING, "Sunday 3/1 still free", False),
    (NOTHING, "الأحد 3/1 لسه فيه مواعيد", False),
    (ASKED, "الاتنين 4/1 لسه متاح", False),
    (SLOT, "الأحد 3/1 لسه فاضي", True),
    (NOTHING, "الأحد 3/1 لسه مش متاح", True),
    (NOTHING, "الأحد 3/1 لسه بدري عليه", True),
    (NOTHING, "الأحد 3/1 لسه ما اتأكدش", True),
    (NOTHING, "الأحد 3/1 لسه متاحش", True),
    (NOTHING, "هتأكد إن الأحد 3/1 لسه فاضي", False),  # A promise that nobody keeps, as without «لسه».
    (NOTHING, "تحبي أشوف الأحد 3/1 لسه فاضي؟", True),
    (NOTHING, "لو الأحد 3/1 لسه فاضي هحجزلك", True),
    (VISIT, "ميعادك الأحد 3/1 لسه زي ما هو", True),
    (PACKAGE, "باقتك لحد 1/3/2027 لسه متاحة", True),
    (ASKED, "من الأحد 3/1 لحد الاتنين 4/1 لسه متاح", False),  # The Monday was looked up and full.
    (NOTHING, "الأحد 3/1 غير متاح", True),
    (ASKED, "للأسف مش لاقية الاتنين 4/1 فاضي", True),
    (NOTHING, "اختاري الفرع عشان أعرض لك المواعيد المتاحة يوم الأحد 3/1", True),
    (NOTHING, "هتأكد من المواعيد المتاحة للأحد 3/1", True),
    (NOTHING, "هشوفلك الأحد 3/1 فاضي ولا لأ", True),
    (NOTHING, "تحبي أشوفلك الأحد 3/1 فاضي ولا لأ؟", True),
    (NOTHING, "ممكن أحجزلك الأحد 3/1", True),
    (NOTHING, "قوليلي لو الأحد 3/1 ينفعك", True),
    (NOTHING, "هشوفلك لو الأحد 3/1 فاضي", True),
    (NOTHING, "نستناكي عندنا الأحد 3/1", True),
    (PACKAGE, "باقتك متاحة لحد 1/3/2027", True),
    (NOTHING, "الأحد 3/1 مش متاح", True),
    (SLOT, "الأحد 3/1 فاضي", True),
]


class ReplyNumbersTests(unittest.TestCase):
    def test_a_day_with_its_article_and_preposition_is_a_day(self):
        """Run 52969963347: a right question was refused because its day stood as «للسبت»."""
        for evidence, text, holds in FOR_A_DAY:
            with self.subTest(text):
                self.assertEqual(problem(text, evidence) is None, holds)

    def test_right_numbers_pass(self):
        for evidence, text in HOLDS:
            with self.subTest(text):
                self.assertIsNone(problem(text, evidence))

    def test_wrong_numbers_are_named(self):
        for evidence, text in FAILS:
            with self.subTest(text):
                self.assertRegex(problem(text, evidence) or "", "^«")

    def test_only_hours_and_dates_of_the_customer_count(self):
        for evidence, said, text, holds in SAID:
            with self.subTest(text):
                self.assertEqual(problem(text, evidence, said) is None, holds)

    def test_the_hours_of_a_lookup(self):
        exact = {"kind": "exact", "hour": 1, "minute": 0, "period": "pm"}
        self.assertEqual(asked_hours("20:00"), {1200})
        self.assertEqual(asked_hours(None), set())
        self.assertEqual(asked_hours({"kind": "after", "anchor": exact}), {780})
        self.assertEqual(asked_hours({"kind": "between", "start": exact, "end": {**exact, "hour": 4}}), {780, 960})
        # No clinic is open at one at night. Nine can be both.
        self.assertEqual(asked_hours({**exact, "period": "unspecified"}), {780})
        self.assertEqual(asked_hours({**exact, "hour": 9, "period": "unspecified"}), {540, 1260})

    def test_an_hour_may_end_the_words_over_a_list(self):
        """«بعد 6:» was read as half a clock, and a true sentence was refused."""
        for text in ("بعد 1:", "المتاح الأحد من 1 الضهر:", "الأحد بعد 1:\n"):
            with self.subTest(text):
                self.assertIsNone(problem(text, SLOT))
        for text in ("بعد 3:", "الأحد الساعة 1:3", "الأحد الساعة 1:45"):
            with self.subTest(text):
                self.assertRegex(problem(text, SLOT) or "", "^«")

    def test_a_free_time_comes_with_a_doctor_who_is_free_then(self):
        both = ("أحمد محمود", "سارة علي", "أحمد سمير")
        at_one = turn(moments=[(SUNDAY, 780, 840)], looked={SUNDAY})
        at_one.doctors, at_one.slots = both, [(SUNDAY, 780, frozenset({"أحمد محمود"}))]
        for text in (
            "الأحد الساعة 1 الضهر متاح مع د. أحمد محمود",
            "الأحد الساعة 1 الضهر متاح مع دكتور أحمد",
            "الأحد الساعة 1 الضهر متاح، والدكتورة سارة علي بتيجي الاتنين",
            "الأحد الساعة 1 الضهر فاضي، بس مش مع دكتورة سارة علي",
            "أهلاً يا سارة، الأحد الساعة 1 الضهر فاضي",
            "دكتورة سارة علي بتعمل الخدمة دي. الأحد الساعة 1 الضهر فاضي",
            "د. سارة علي غير متاحة الأحد الساعة 1 الضهر",
            "الأحد الساعة 1 الضهر متاح مع د. أحمد محمود بدل د. سارة علي",
            "الأحد الساعة 1 الضهر متاح مع د. أحمد محمود بدلاً من د. سارة علي",
            "د. سارة علي إجازة يوم الأحد، والساعة 1 الضهر متاح مع د. أحمد محمود",
            "سألتي عن د. سارة علي، الأحد الساعة 1 الضهر متاح مع د. أحمد محمود",
        ):
            with self.subTest(text):
                self.assertIsNone(problem(text, at_one))
        for text in (
            "الأحد الساعة 1 الضهر متاح مع دكتورة سارة علي",
            "الأحد الساعة 1 الضهر متاح، والجلسة مع د. سارة",
            "ميعاد الأحد الساعة 1 الضهر مع أحمد سمير",
            "الأحد الساعة 1 الضهر متاح، والدكتورة سارة هتكون معاكي",
            "الأحد الساعة 1 الضهر متاح، والجلسة مع د. سارة علي أو د. أحمد",
        ):
            with self.subTest(text):
                self.assertIn("is not free then", problem(text, at_one) or "")
        at_one.visits = [(SUNDAY, 780, "هيدرافيشل")]
        self.assertIsNone(problem("ميعادك الأحد الساعة 1 الضهر مع سارة علي", at_one))
        at_one.visits = [(MONDAY, 780, "هيدرافيشل")]
        self.assertIn("is not free then", problem("الأحد الساعة 1 الضهر متاح مع سارة علي", at_one) or "")

    def test_two_hours_of_one_sentence_may_each_have_their_doctor(self):
        two = turn(moments=[(SUNDAY, 780, 840), (SUNDAY, 1020, 1080)], looked={SUNDAY})
        two.doctors = ("أحمد محمود", "سارة علي", "عمر خليل")
        two.slots = [(SUNDAY, 780, frozenset({"أحمد محمود"})), (SUNDAY, 1020, frozenset({"سارة علي"}))]
        text = "الأحد متاح مع د. أحمد محمود الساعة 1 الضهر، ومع د. {} الساعة 5 العصر"
        self.assertIsNone(problem(text.format("سارة علي"), two))
        self.assertIn("is not free then", problem(text.format("عمر خليل"), two) or "")

    def test_a_heading_says_which_days_it_calls_free(self):
        known = {SUNDAY, MONDAY}
        for line, free in (
            ("يوم الأحد مفيش مواعيد فاضية، إنما يوم الاتنين فيه مواعيد فاضية:", [{MONDAY}]),
            ("الأحد فاضي:", [{SUNDAY}]),
            ("يوم الاتنين لسه متاح بعد 6:", [{MONDAY}]),
            ("مواعيد يوم الأحد:", []),
            ("لو يوم الأحد فاضي عندك:", []),
            ("يوم الأحد مش فاضي، دي أقرب المواعيد:", []),
            ("يوم الأحد فاضي الساعة 8، ولو حابة الاتنين 4/1 كمان:", []),
            ("الأحد فاضي الساعة 8 بالليل، ولو حابة يوم تاني دي المواعيد:", []),
            ("الأحد فاضي بعد الساعة 8، ودي المواعيد:", [{SUNDAY}]),
            ("الأحد فاضي الساعة 8:", [{SUNDAY}]),
            ("المواعيد الفاضية:", []),
        ):
            with self.subTest(line):
                (heading,) = headings([f"{line}\n", ""], [], SATURDAY, known)
                self.assertEqual(heading.free, free)

    def test_the_digits_follow_the_language_and_a_name_keeps_its_own(self):
        text = "جلسة CO2 بـ 1800 جنيه\nPrice 1800"
        written = text.replace("CO2", "   ")
        self.assertEqual(as_written_here(text, written), "جلسة CO2 بـ ١٨٠٠ جنيه\nPrice 1800")


if __name__ == "__main__":
    unittest.main()
