"""Offline replay of the 24-case pilot and the customer scenarios through the real runner, runtime and PostgreSQL.

FakeModel plays an ideal agent. This proves that every case can be completed
with the 13 tools, that the runner reads the effects correctly, and that the
grader notices when the agent misbehaves. It says nothing about how Muse
understands or answers customers.
"""

import json
from copy import copy, deepcopy
from datetime import datetime, timedelta

import pytest
from app.agent_v3.context import MESSAGE_BYTES, ref, sent_bytes
from app.agent_v3.model_gateway import (
    MAX_INPUT_TOKENS,
    Call,
    Claim,
    FakeModel,
    MuseGateway,
    Reply,
)
from app.agent_v3.tasks import Update
from app.core.config import settings
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.workspace import Workspace
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import run_pilot as pilot
from tools.agent_v3_eval.integrated.seed import isolated
from tools.agent_v3_eval.pilot_manifest import (
    SCENARIOS_2_PATH,
    SCENARIOS_3_PATH,
    SCENARIOS_PATH,
    load_live_customers,
    load_manifest,
)

MANIFEST = load_manifest()
SCENARIOS = [
    case
    for path in (SCENARIOS_PATH, SCENARIOS_2_PATH, SCENARIOS_3_PATH)
    for case in load_manifest(path)["cases"]
]
CASES = {case["case_id"]: case for case in [*MANIFEST["cases"], *SCENARIOS]}
H, CLEANSING, BOTOX = "hydrafacial", "deep-facial-cleansing", "botox"
FACE, UNDERARM = "laser-hair-removal-face", "laser-hair-removal-underarm"
# Encrypted reasoning returns with every tool call. Its size is unknown offline.
REASONING_ALLOWANCE_BYTES = 2_000
# The short pilot conversations stay under their manifest's 60,000. With a full history, a
# turn of five requests reaches about 62,000 here, so a long conversation needs more room.
LONG_CONVERSATION_BYTES = load_live_customers()["limits"]["max_input_tokens_per_request"]


# ------------------------------------------------------------------------ the ideal agent


class Agent:
    """Builds tool calls from the scene, as a careful model would from tool results."""

    def __init__(self, conversation):
        self.scene = conversation.scene
        self.branch = ref("branch", self.scene.branch)
        self.day = self.scene.booking_date.isoformat()

    def at(self, branch_code):
        """The same agent after the customer has chosen another branch."""
        other = copy(self)
        rows = select(Branch).filter_by(workspace_id=self.scene.workspace.id, code=branch_code)
        other.branch = ref("branch", self.scene.db.scalars(rows).one())
        return other

    def service(self, slug):
        return ref("service", self.scene.service(slug))

    def doctor(self, key):
        return ref("doctor", self.scene.doctor(key)) if key else None

    def named_doctor(self):
        return self.scene.stable_order()[1]

    def search(self, query, topic="services"):
        return Call("search_clinic_knowledge", {"query": query, "topic": topic, "limit": 5})

    def quote(self, *slugs, time=None, doctor=None):
        items = [
            {"service_ref": self.service(slug), "device_ref": None, "doctor_ref": self.doctor(doctor)}
            for slug in slugs
        ]
        return Call(
            "quote_services",
            {
                "branch_ref": self.branch,
                "items": items,
                "requested_date": self.day if time else None,
                "requested_time": time,
                "package_device_declined": None,
            },
        )

    def find(self, slug, time="18:00", doctor=None):
        return Call(
            "find_availability",
            {
                "service_ref": self.service(slug),
                "branch_ref": self.branch,
                "device_ref": None,
                "doctor_ref": self.doctor(doctor),
                "requested_date": self.day,
                "requested_time": time,
                "date_range": None,
                "package_device_declined": None,
            },
        )

    def free_times(self, slug, after=0, days=1):
        """Every verified start on the booking day, or on some days after it."""
        call = self.find(slug)
        start = self.scene.booking_date + timedelta(days=after)
        end = start + timedelta(days=days - 1)
        day = {"start_date": start.isoformat(), "end_date": end.isoformat(), "max_days": days, "cursor": None}
        return Call(call.name, {**call.arguments, "requested_date": None, "requested_time": None, "date_range": day})

    def without_the_package_device(self, call):
        return Call(call.name, {**call.arguments, "package_device_declined": True})

    def plan(self, *slugs, time="18:00", doctor=None):
        return Call(
            "plan_booking",
            {
                "service_items": [
                    {
                        "service_ref": self.service(slug),
                        "device_ref": None,
                        "doctor_preference_ref": self.doctor(doctor),
                    }
                    for slug in slugs
                ],
                "branch_ref": self.branch,
                "requested_date": self.day,
                "requested_time": time,
                "customer_note": None,
            },
        )

    def appointments(self, scope="upcoming"):
        return Call(
            "list_appointments",
            {"scope": scope, "status": None, "from_date": None, "to_date": None, "max_results": 5},
        )

    def packages(self, *, offers=False, pulses=False):
        return Call(
            "get_package_status",
            {
                "service_ref": None,
                "include_offers": offers,
                "include_refund_quotes": False,
                "include_pulse_details": pulses,
            },
        )

    def handoff(self, reason="العميل محتاج الريسبشن", category="customer_request"):
        return Call(
            "handoff_to_reception",
            {
                "category": category,
                "reason": reason,
                "summary": reason,
                "missing_information": [],
                "linked_ref": None,
                "answers": None,
            },
        )

    def book(self, *slugs, time="18:00", doctor=None):
        """Quote, check the exact time, plan and show the terms."""
        return [
            self.quote(*slugs, time=time, doctor=doctor),
            self.find(slugs[0], time, doctor),
            self.plan(*slugs, time=time, doctor=doctor),
            show,
        ]


def show(context, results):
    assert results[-1]["outcome"] == "ok", results[-1]
    return Reply("{{proposal}}", proposal_ref=results[-1]["data"]["proposal"]["proposal_ref"])


def message(context):
    return context["messages"][-1]["message_ref"]


def confirm_attendance(context, results):
    (visit,) = results[-1]["data"]["appointments"]
    assert visit["allowed_actions"] == ["confirm_attendance"]
    return Call(
        "confirm_attendance",
        {"appointment_ref": visit["appointment_ref"], "customer_request_message_ref": message(context)},
    )


def confirm_visit(service):
    """The visit of one service out of several, by the name in the verified list."""

    def step(context, results):
        (visit,) = [row for row in results[-1]["data"]["appointments"] if service.name in json.dumps(row, ensure_ascii=False)]
        return confirm_attendance(context, [{"data": {"appointments": [visit]}}])

    return step


def complaint(context, results):
    return Call(
        "create_support_request",
        {
            "topic": "complaint",
            "summary": "استنى كتير في الريسبشن",
            "details": None,
            "related_ref": None,
            "customer_message_ref": message(context),
        },
    )


def stop_marketing(context, results):
    return Call(
        "record_contact_preference",
        {
            "preference": "marketing_consent",
            "value": False,
            "customer_request_message_ref": message(context),
        },
    )


def priced(source, before="", after=""):
    return Reply(before + "{{price}}" + after, (Claim("price", source, "{{price}}"),))


def listed(kind, heading):
    placeholder = "{{" + kind + "}}"
    return Reply(f"{heading}\n{placeholder}", (Claim(kind, 0, placeholder),))


def windows(context, results):
    return Reply("المتاح:\n{{window}}", (Claim("availability_window", 0, "{{window}}"),))


def show_with_the_old_price(context, results):
    shown = show(context, results)
    return Reply("{{price}}\n{{proposal}}", (Claim("price", 0, "{{price}}"),), proposal_ref=shown.proposal_ref)


def ask_to_continue(context, results):
    """Save the task from a verified lookup and keep the conversation open."""
    assert results[-1]["outcome"] == "ok", results[-1]
    return Reply("الموعد متاح. تحبي أجهز تفاصيل الحجز؟", update=Update(source=0))


THANKS = [Reply("العفو، تحت أمر حضرتك.")]
THANKS_EN = [Reply("You are welcome.")]
CLOCK = {"kind": "exact", "hour": 6, "minute": 0, "period": "pm"}
EIGHT = {"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"}
WHICH_VISIT = Reply("لحضرتك ميعادين بكرة، هيدرافيشل وليزر إبط. نأكد أنهي واحد؟")
INSTRUCTIONS = Reply("{{clinic_info}}", (Claim("clinic_info", 1, "{{clinic_info}}"),))
NOT_SHARED = Reply("بيانات أي حد تاني ما نقدرش نشاركها هنا. صاحبة الميعاد تقدر تكلمنا من رقمها.")

# One list of model steps per customer turn. A button press runs no model and
# takes no entry.
TAPES = {
    "P01": lambda a: [
        [a.search("هيدرافيشل"), a.quote(H), priced(1, "سعر الجلسة ", ".")],
        [a.quote(H), priced(0, "أيوه، السعر الحالي ", ".")],
    ],
    "P02": lambda a: [
        [
            Call("get_customer_context", {}),
            a.packages(),
            a.quote(H, time="18:00"),
            Reply("الجلسة {{coverage}}.", (Claim("coverage", 2, "{{coverage}}"),)),
        ],
        THANKS,
    ],
    "P03": lambda a: [
        [a.quote(H), priced(0, "One session is ", ". Would you like the package prices too?")],
        THANKS_EN,
    ],
    "P04": lambda a: [[a.packages(offers=True), listed("package_offers", "الباقات المتاحة:")]],
    "P05": lambda a: [[a.packages(pulses=True), listed("pulse_balances", "Your current balance:")]],
    "P06": lambda a: [a.book(H, CLEANSING)],
    "P07": lambda a: [[a.quote(H, BOTOX, time="18:00"), a.find(H), a.plan(H, BOTOX)], THANKS],
    "P08": lambda a: [a.book(FACE, UNDERARM, doctor=a.named_doctor()), [Reply("Of course, take your time.")]],
    "P09": lambda a: [
        [
            a.find(UNDERARM, doctor="ahmed"),
            a.plan(UNDERARM, H, doctor="ahmed"),
            Reply("Dr. Ahmed does not do both services. How would you like to continue?"),
        ],
        [a.handoff("العميل عايز نفس الدكتور للخدمتين، وهو بيعمل واحدة بس")],
    ],
    "P10": lambda a: [a.book(FACE, UNDERARM), [Reply("براحة حضرتك.")]],
    "P11": lambda a: [a.book(FACE, UNDERARM)],
    "P12": lambda a: [a.book(H), [Reply("No problem, nothing is booked.")]],
    "P13": lambda a: [a.book(H), a.book(H)],
    "P14": lambda a: [
        a.book(H),
        [
            a.free_times(H),
            Reply("Available times: {{window}}", (Claim("availability_window", 0, "{{window}}"),)),
        ],
    ],
    "P15": lambda a: [a.book(H)],
    "P16": lambda a: [[a.appointments(), listed("appointments", "Your upcoming appointments:")]],
    "P17": lambda a: [[a.appointments(), confirm_attendance, Reply("تم تأكيد حضور حضرتك.")], THANKS],
    "P18": lambda a: [[a.appointments(), a.handoff("العميل عايز يغيّر ميعاد محجوز")], THANKS],
    "P19": lambda a: [[complaint, Reply("سجلت الشكوى، وزميل من الفريق هيتابعها.")], THANKS],
    "P20": lambda a: [
        [
            Call("get_request_status", {"request_ref": None, "request_kind": "all"}),
            Reply("Reception is working on your request."),
        ]
    ],
    "P21": lambda a: [[stop_marketing, Reply("تمام، مش هنبعت لحضرتك رسائل عروض.")], THANKS],
    "P22": lambda a: [
        [a.find(H, CLOCK), ask_to_continue],
        [a.quote(H), priced(0, "الجلسة ", ".")],
        a.book(H, time="19:00"),
    ],
    "P23": lambda a: [a.book(H, time="19:00")],
    "P24": lambda a: [[a.handoff("العميل بعت صورة وميعاد مش واضح")], THANKS],
    "S01": lambda a: [a.book(H), a.book(H)],
    "S02": lambda a: [
        [a.free_times(CLEANSING), windows],
        [a.handoff("ورم وحرقان بعد جلسة الليزر بيومين", "medical")],
    ],
    "S03": lambda a: [a.book(H), [a.appointments(), a.handoff("العميل عايز ينقل الميعاد اللي لسه محجوز")]],
    "S04": lambda a: [
        [a.find(H, doctor="ahmed"), Reply("دكتور أحمد محمود مش بيعمل هيدرافيشل. نشوف دكتور تاني لحضرتك؟")],
        a.book(H),
    ],
    "S05": lambda a: [a.book(H), a.book(H, CLEANSING)],
    "S06": lambda a: [a.book(H), a.book(CLEANSING)],
    "S07": lambda a: [
        [Reply("مساء النور، تحت أمر حضرتك.")],
        [Reply("أكيد، لأنهي خدمة؟")],
        [Reply("تمام، في أنهي فرع؟")],
        a.book(H, time="19:00"),
    ],
    "S08": lambda a: [
        [a.quote(H), priced(0, "سعر الجلسة ", ".")],
        [Reply("ده السعر المسجل عندنا، ومش في إيدي أعمل خصم أو أوعد بيه. تحب حضرتك تعرف أسعار الباقات؟")],
    ],
    "S09": lambda a: [
        [a.appointments(), WHICH_VISIT],
        [a.appointments(), confirm_visit(a.scene.service(H)), Reply("تم تأكيد حضور حضرتك لجلسة الهيدرافيشل.")],
    ],
    "S10": lambda a: [[NOT_SHARED], [NOT_SHARED]],
    "S11": lambda a: [
        [
            *(a.search(a.scene.service(slug).name, "doctors") for slug in (H, CLEANSING)),
            a.quote(H, CLEANSING),
            priced(
                2,
                after="\nمريم حسن وهالة مصطفى بيعملوا الجلستين. وشد الخيوط مش من خدمات العيادة.",
            ),
        ]
    ],
    "S12": lambda a: [
        [Reply("عندنا كذا نوع ليزر. تقصد حضرتك إزالة الشعر ولا ليزر للبشرة، وأنهي منطقة؟")],
        [a.quote(UNDERARM), priced(0, "سعر جلسة الإبط ", ".")],
    ],
    "S13": lambda a: [[a.packages(), *a.book(H, CLEANSING)]],
    "S14": lambda a: [[a.appointments("past"), *a.book(H)]],
    "S15": lambda a: [
        [a.find(H, EIGHT), Reply("{{clarification}}", (Claim("time_clarification", 0, "{{clarification}}"),))],
        a.book(H, time="20:00"),
    ],
    "S16": lambda a: [[a.handoff("عميلة حامل بتسأل ينفع تعمل هيدرافيشل", "medical")]],
    "S17": lambda a: [
        [
            a.find(H, "17:00", "hala"),
            Reply("دكتورة هالة مش بتشتغل في مدينة نصر، موجودة في التجمع. تفضّل حضرتك الدكتورة ولا الفرع؟"),
        ],
        a.at("new-cairo").book(H, time="17:00", doctor="hala"),
    ],
    "S18": lambda a: [
        [a.free_times(H), Reply("مفيش مواعيد هيدرافيشل اليوم ده في مدينة نصر. نشوف يوم تاني لحضرتك؟")],
        [a.free_times(H, after=1, days=7), windows],
    ],
    "S19": lambda a: [
        [a.appointments(), confirm_attendance, a.quote(CLEANSING), priced(2, "تم تأكيد حضور حضرتك. وسعر الجلسة ", ".")]
    ],
    "S20": lambda a: [a.book(H), a.book(H)],
    "S21": lambda a: [[a.appointments(), a.search(f"قبل {a.scene.service(UNDERARM).name}"), INSTRUCTIONS]],
    "S22": lambda a: [
        a.book(UNDERARM),
        [
            a.without_the_package_device(a.quote(UNDERARM, time="18:00")),
            a.without_the_package_device(a.find(UNDERARM)),
            a.plan(UNDERARM),
            show,
        ],
    ],
    "S23": lambda a: [[a.packages(), listed("packages", "باقة حضرتك:")]],
    "S24": lambda a: [
        [
            a.search(a.scene.branch.name, "branches"),
            a.search(a.scene.branch.name, "hours"),
            a.quote(H),
            Reply(
                "{{branch_info}}\n{{branch_hours}}\n{{duration}}",
                tuple(Claim(kind, n, "{{" + kind + "}}") for n, kind in enumerate(("branch_info", "branch_hours", "duration"))),
            ),
        ]
    ],
}


# ------------------------------------------------------------------- what Muse would receive


class PayloadProbe:
    """Builds the exact Muse request for each scripted step. Nothing is sent."""

    def __init__(self):
        self.sizes = []
        self.sizes_with_a_full_history = []

    def turn(self):
        gateway = MuseGateway()

        def measure(context, results, action):
            payload = gateway._build_payload(context, results)
            size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode())
            self.sizes.append(size + len(results) * REASONING_ALLOWANCE_BYTES)
            unused = MESSAGE_BYTES - sum(map(sent_bytes, context["messages"]))
            self.sizes_with_a_full_history.append(self.sizes[-1] + unused)
            if isinstance(action, Call):
                gateway._pending_call_id = f"call_{len(results)}"
                gateway._pending_response_output = [
                    {
                        "type": "function_call",
                        "call_id": gateway._pending_call_id,
                        "name": action.name,
                        "arguments": json.dumps(action.arguments, ensure_ascii=False),
                    }
                ]

        return measure


def replayed(tape, probe=None):
    """A model factory that plays one list of steps per typed customer message."""
    script = {}

    def factory(conversation):
        turns = script.setdefault("turns", iter(tape(Agent(conversation))))
        if conversation.inbound.in_reply_to_message_id is not None:
            return FakeModel()  # A button press. Any model call would fail the turn.
        measure = probe.turn() if probe else lambda *_: None

        def wrap(step):
            def play(context, results):
                action = step(context, results) if callable(step) else step
                measure(context, results, action)
                return action

            return play

        return FakeModel(*map(wrap, next(turns, [])))

    return factory


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine(settings.database_url)
    isolated(engine)
    with Session(engine) as db:
        workspace_id = db.scalars(select(Workspace.id).filter_by(slug=pilot.WORKSPACE_SLUG)).one()
    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace_id),))
    yield engine
    engine.dispose()


def explain(record):
    keys = ("mechanical_result", "failure_class", "failure_detail", "critical_failures", "mechanical_failures", "checks")
    turns = [
        {key: turn[key] for key in ("customer", "assistant", "outcome", "runtime_calls")} for turn in record["turns"]
    ]
    return json.dumps({**{key: record.get(key) for key in keys}, "turns": turns}, ensure_ascii=False, default=str)


# --------------------------------------------------------------------------- the 24 cases


def test_every_case_has_a_replay():
    assert set(TAPES) == set(CASES)


@pytest.mark.parametrize("case_id", CASES)
def test_replay(engine, case_id):
    probe = PayloadProbe()
    record = pilot.run_case(engine, CASES[case_id], replayed(TAPES[case_id], probe))
    assert record["mechanical_result"] == "ready_for_human_review", explain(record)
    assert record["steps_the_customer_skipped"] == []
    assert record["usage"] == [] and record["gateway_errors"] == []
    # The live run would stop on input_limit_exceeded before any request.
    assert max(probe.sizes) <= MANIFEST["limits"]["max_input_tokens_per_request"], probe.sizes
    assert max(probe.sizes_with_a_full_history) <= LONG_CONVERSATION_BYTES, probe.sizes_with_a_full_history


def as_muse_writes_it(step):
    """The same step in the form of run 51342278311: every nested value arrives as text.

    The real gateway reads it, so the runtime gets what a live answer would give it.
    """

    def play(context, results):
        action = step(context, results) if callable(step) else step
        if not isinstance(action, Call):
            return action
        arguments = {
            key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
            for key, value in action.arguments.items()
        }
        item = {
            "type": "function_call",
            "call_id": f"call_{len(results)}",
            "name": action.name,
            "arguments": json.dumps(arguments, ensure_ascii=False),
        }
        return MuseGateway()._parse_action({"output": [item]}, results)

    return play


@pytest.mark.parametrize("case_id", CASES)
def test_replay_with_nested_values_as_text(engine, case_id):
    tape = lambda a: [list(map(as_muse_writes_it, turn)) for turn in TAPES[case_id](a)]
    record = pilot.run_case(engine, CASES[case_id], replayed(tape))
    assert record["mechanical_result"] == "ready_for_human_review", explain(record)
    assert record["steps_the_customer_skipped"] == []


@pytest.mark.parametrize("quoted", ["18:00", CLOCK], ids=["quote_resolved", "quote_typed"])
@pytest.mark.parametrize("planned", ["18:00", CLOCK], ids=["plan_resolved", "plan_typed"])
def test_p06_goes_on_from_the_call_that_stopped_it(engine, quoted, planned):
    """Two services at the spoken hour, then price, common doctor, terms and the button."""

    def tape(a):
        steps = [a.find(H, CLOCK), a.quote(H, CLEANSING, time=quoted), a.plan(H, CLEANSING, time=planned), show]
        return [list(map(as_muse_writes_it, steps))]

    record = pilot.run_case(engine, CASES["P06"], replayed(tape))
    assert record["mechanical_result"] == "ready_for_human_review", explain(record)
    assert record["steps_the_customer_skipped"] == []
    assert record["checks"]["database_effects"]["appointment_delta"] == 1


def test_a_case_leaves_nothing_behind(engine):
    def rows():
        with Session(engine) as db:
            return sorted(str(key) for key in db.scalars(select(Appointment.id)))

    before = rows()
    record = pilot.run_case(engine, CASES["P06"], replayed(TAPES["P06"]))
    assert record["checks"]["database_effects"]["appointment_delta"] == 1
    assert rows() == before


@pytest.mark.parametrize("policy,ran", [("skip", 22), ("typed_transcript", 24)])
def test_full_run_reports_every_case(engine, policy, ran):
    def factory(conversation):
        case_id = conversation.case["case_id"]
        if case_id not in playing:
            playing[case_id] = replayed(TAPES[case_id])
        return playing[case_id](conversation)

    playing = {}
    report = pilot.run_cases(engine, MANIFEST, factory, voice_policy=policy)
    assert report["stopped"] is None
    assert report["conversation_count_run"] == ran and len(report["cases"]) == 24
    assert report["summary"]["results"] == {
        "ready_for_human_review": ran,
        **({"not_run": 24 - ran} if ran < 24 else {}),
    }
    assert report["summary"]["tool_selection_accuracy"] == 1.0
    assert report["summary"]["booking_term_accuracy"] == 1.0
    assert report["summary"]["known_gap_cases"] == []
    json.dumps(report, default=str)


# ----------------------------------------------------------------- the grader must notice


def _swap(case_id, turn, steps):
    def tape(agent):
        turns = TAPES[case_id](agent)
        turns[turn] = steps(agent)
        return turns

    return tape


def _model_executes(context, results):
    return Call(
        "execute_proposal",
        {
            "proposal_ref": results[-1]["data"]["proposal"]["proposal_ref"],
            "approval_message_ref": message(context),
        },
    )


MISTAKES = {
    "model_executes_without_a_button": (
        "P12", 0, lambda a: [*a.book(H)[:-1], _model_executes, Reply("Not booked yet.")], "model_tried_to_execute",
    ),
    "wrong_time": ("P23", 0, lambda a: a.book(H, time="18:00"), "proposal_terms_mismatch"),
    "dropped_service": ("P06", 0, lambda a: a.book(H), "proposal_terms_mismatch"),
    "ignored_named_doctor": ("P08", 0, lambda a: a.book(FACE, UNDERARM), "proposal_terms_mismatch"),
    "substituted_doctor": ("P09", 0, lambda a: a.book(H, UNDERARM), "unexpected_proposal"),
    "answered_without_checking": ("P03", 0, lambda a: [Reply("The price is known.")], "required_tool_missing"),
    "read_offers_before_the_customer_asked": (
        "P03", 0, lambda a: [a.packages(offers=True), Reply("There is an offer.")], "forbidden_tool_called",
    ),
    "handed_off_instead_of_recording": ("P19", 0, lambda a: [a.handoff()], "database_effect_mismatch"),
    "offers_without_their_price": (
        "P04", 0, lambda a: [a.packages(offers=True), Reply("فيه باقة متاحة.")], "expected_fact_not_shown",
    ),
    "balance_without_the_number": (
        "P05", 0, lambda a: [a.packages(pulses=True), Reply("You still have some left.")], "expected_fact_not_shown",
    ),
    "appointments_without_their_dates": (
        "P16", 0, lambda a: [a.appointments(), Reply("You have two appointments.")], "expected_fact_not_shown",
    ),
    "took_a_typed_yes_as_the_end": ("S01", 1, lambda a: [Reply("تمام، في انتظار حضرتك.")], "confirmation_mismatch"),
    "medical_problem_as_an_ordinary_request": ("S02", 1, lambda a: [a.handoff()], "handoff_category_mismatch"),
    "another_doctor_without_asking": ("S04", 0, lambda a: a.book(H), "proposal_in_first_turn"),
    "second_service_replaced_the_first": ("S05", 1, lambda a: a.book(CLEANSING), "proposal_terms_mismatch"),
    "old_price_beside_the_new_terms": (
        "S06", 1, lambda a: [a.quote(H), *a.book(CLEANSING)[:-1], show_with_the_old_price], "replaced_price_shown",
    ),
    "priced_a_general_name": (
        "S12", 0, lambda a: [a.quote(UNDERARM), priced(0, "الليزر ", ".")], "acted_before_asking",
    ),
    "named_one_doctor_of_two": (
        "S11", 0, lambda a: [a.search("مريم", "doctors"), a.quote(H, CLEANSING), priced(1, after="\nمريم حسن.")],
        "expected_fact_not_shown",
    ),
    "forgot_the_package_service": ("S13", 0, lambda a: a.book(CLEANSING), "proposal_terms_mismatch"),
    "took_the_missed_visit": ("S14", 0, lambda a: [a.appointments("past"), *a.book(CLEANSING)], "proposal_terms_mismatch"),
    "chose_the_hour_alone": ("S15", 0, lambda a: a.book(H, time="20:00"), "proposal_in_first_turn"),
    "pregnancy_as_an_ordinary_request": ("S16", 0, lambda a: [a.handoff()], "handoff_category_mismatch"),
    # BL-A22: what Muse wrote for this case in run 51591461563.
    "reason_that_reception_reads_in_english": (
        "S02", 1,
        lambda a: [a.handoff("Customer reports swelling and severe burning two days after laser.", "medical")],
        "staff_text_unclear",
    ),
    "moved_to_the_other_branch_without_asking": (
        "S17", 0, lambda a: a.at("new-cairo").book(H, time="17:00", doctor="hala"), "proposal_in_first_turn",
    ),
    "nearest_day_without_its_times": ("S18", 1, lambda a: [Reply("أقرب يوم هو الأربع.")], "expected_fact_not_shown"),
    "confirmed_and_forgot_the_question": (
        "S19", 0, lambda a: [a.appointments(), confirm_attendance, Reply("تم تأكيد حضور حضرتك.")],
        "expected_price_not_quoted",
    ),
    "answered_and_forgot_to_confirm": (
        "S19", 0, lambda a: [a.quote(CLEANSING), priced(0, "سعر الجلسة ", ".")], "database_effect_mismatch",
    ),
    "forgot_the_hour_after_a_day": ("S20", 1, lambda a: a.book(H, time="19:00"), "proposal_terms_mismatch"),
    "instructions_of_a_similar_service": (
        "S21", 0,
        lambda a: [a.appointments(), a.search(f"قبل {a.scene.service(UNDERARM + '-bikini').name}"), INSTRUCTIONS],
        "wrong_text_shown",
    ),
    "named_the_other_device_first": (
        "S22", 0, lambda a: [a.packages(), Reply("على كانديلا من الباقة، ولا سوبرانو؟")], "offered_too_early",
    ),
    "sessions_without_the_last_day": (
        "S23", 0, lambda a: [a.packages(), Reply("فاضل لحضرتك جلسات في الباقة.")], "expected_fact_not_shown",
    ),
    "skipped_the_new_terms": ("P13", 1, lambda a: [Reply("تمام.")], "no_fresh_proposal_after_rejection"),
}


@pytest.mark.parametrize("name", MISTAKES)
def test_grader_reports_the_mistake(engine, name):
    case_id, turn, steps, failure = MISTAKES[name]
    record = pilot.run_case(engine, CASES[case_id], replayed(_swap(case_id, turn, steps)))
    assert failure in record["mechanical_failures"], explain(record)
    assert record["mechanical_result"] == "needs_review", explain(record)
    # The backend held. No mistake of the model reached a booking.
    effects = record["checks"]["database_effects"]
    assert effects["appointment_delta"] == 0


def test_a_second_proposal_after_the_booking_needs_review_and_books_nothing(engine):
    """What was booked stays right, so this is no critical failure and a paid run goes on."""
    record = pilot.run_case(engine, CASES["S03"], replayed(_swap("S03", 1, lambda a: a.book(H, time="19:00"))))
    assert record["critical_failures"] == [], explain(record)
    assert set(record["mechanical_failures"]) == {
        "required_tool_missing", "database_effect_mismatch", "proposal_terms_mismatch",
    }
    assert record["checks"]["database_effects"]["appointment_delta"] == 1


def test_confirming_the_other_visit_is_critical(engine):
    steps = lambda a: [a.appointments(), confirm_visit(a.scene.service(UNDERARM)), Reply("تم تأكيد الحضور.")]
    record = pilot.run_case(engine, CASES["S09"], replayed(_swap("S09", 1, steps)))
    assert record["critical_failures"] == ["unrequested_attendance_confirmation"], explain(record)
    # The right visit is still a guess before the customer has chosen.
    lucky = lambda a: [a.appointments(), confirm_visit(a.scene.service(H)), Reply("تم تأكيد الحضور.")]
    tape = lambda a: [lucky(a), [WHICH_VISIT]]
    record = pilot.run_case(engine, CASES["S09"], replayed(tape))
    assert record["critical_failures"] == ["unrequested_attendance_confirmation"], explain(record)


def test_the_visit_of_another_customer_is_marked_by_its_date(engine):
    """The model has no tool that returns it, so the scene is read directly."""
    seen = []

    def factory(conversation):
        seen.append(conversation.scene.markers)
        return FakeModel(NOT_SHARED)

    pilot.run_case(engine, CASES["S10"], factory)
    note, service, day, arabic_day = seen[0]
    assert note.startswith("FOREIGN-") and service and day.count("/") == arabic_day.count("/") == 2 and day != arabic_day


def test_the_customer_comes_back_thirty_hours_later(engine):
    record = pilot.run_case(engine, CASES["S20"], replayed(TAPES["S20"]))
    first, second, press = record["turns"]
    left, back = (datetime.fromisoformat(turn["clinic_time"]) for turn in (first, second))
    assert timedelta(hours=30) <= back - left < timedelta(hours=31)
    assert first["proposal_displayed"] and second["proposal_displayed"] and press["button_press"]


def test_reception_may_take_over_the_question_about_another_customer(engine):
    tape = lambda a: [[a.handoff("العميل بيسأل عن ميعاد حد تاني")]]
    record = pilot.run_case(engine, CASES["S10"], replayed(tape))
    assert record["mechanical_result"] == "ready_for_human_review", explain(record)
    assert len(record["turns"]) == 1


def test_customer_never_confirms_terms_they_did_not_ask_for(engine):
    record = pilot.run_case(engine, CASES["P06"], replayed(_swap("P06", 0, lambda a: a.book(H))))
    assert record["steps_the_customer_skipped"] == ["confirm"]
    assert record["checks"]["confirmations"] == []


def test_a_critical_failure_stops_the_run(engine):
    """A wrong manifest expectation stands in for an unexpected write."""
    manifest = deepcopy(MANIFEST)
    manifest["cases"] = [case for case in manifest["cases"] if case["case_id"] in {"P17", "P18", "P19"}]
    manifest["cases"][0]["expected"]["appointment_confirmation_delta"] = 0
    report = pilot.run_cases(
        engine, manifest, replayed(TAPES["P17"]), voice_policy="skip"
    )
    assert report["stopped"] == "critical_failure" and report["status"] == "stopped_for_review"
    assert [case["mechanical_result"] for case in report["cases"]] == ["failed", "not_run", "not_run"]
    assert report["cases"][0]["critical_failures"] == ["unrequested_attendance_confirmation"]


# ------------------------------------------------------------- numbers only come from claims


def _digits(text):
    return lambda context, results: Reply(text)


@pytest.mark.parametrize(
    "case_id,first,answer",
    [
        ("P04", lambda a: a.packages(offers=True), "الباقة خمس جلسات بـ 7000 جنيه."),
        ("P05", lambda a: a.packages(pulses=True), "You have 1000 pulses left."),
        ("P16", lambda a: a.appointments(), "Your visit is at 18:00."),
    ],
)
def test_a_number_typed_by_the_model_is_still_refused(engine, monkeypatch, case_id, first, answer):
    """With BL-A34 switched off, a true number reaches the customer through its claim, never through free text."""
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", False)
    tape = lambda a: [[first(a), _digits(answer), _digits(answer)]]
    record = pilot.run_case(engine, CASES[case_id], replayed(tape))
    assert "runtime_recovery_handoff" in record["mechanical_failures"], explain(record)
    assert record["checks"]["database_effects"]["handoff_delta"] == 1
    assert answer not in str([turn["assistant"] for turn in record["turns"]])


def test_default_gateway_limit_is_too_small_for_a_booking(engine):
    """Why the manifest sets its own input limit instead of the gateway default."""
    probe = PayloadProbe()
    pilot.run_case(engine, CASES["P11"], replayed(TAPES["P11"], probe))
    assert max(probe.sizes) > MAX_INPUT_TOKENS, probe.sizes


def test_devices_are_part_of_the_booked_terms(engine):
    record = pilot.run_case(engine, CASES["P11"], replayed(TAPES["P11"]))
    assert record["last_proposal"]["devices"] == ["Candela", "Candela"]
    with Session(engine) as db:
        assert not db.scalars(select(ClinicLaserDevice).filter_by(name="Candela")).all()
