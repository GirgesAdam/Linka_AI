from __future__ import annotations

import json
import logging
from datetime import datetime, time
from typing import get_args
from zoneinfo import ZoneInfo

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.agents.explicit_time import (
    extract_explicit_period_hhmm,
    extract_explicit_relative_time_constraint,
    extract_single_explicit_hhmm,
)
from app.agents.llm_runtime import LLMInvocationResult, invoke_with_model_chain
from app.agents.model_provider import (
    build_realtime_interpreter_fallback_model,
    build_realtime_interpreter_model,
)
from app.agents.structured_output import StructuredOutputError, invoke_typed_structured_output
from app.agents.v2.semantic_context import SemanticContext, ground_turn_references
from app.agents.v2.time_resolution import resolve_turn_times_by_clinic_hours
from app.agents.v2.turn_contract import (
    AppointmentSelector,
    DateConstraint,
    EntityReference,
    ExecutionIntent,
    OperationType,
    ResponseDisposition,
    Selection,
    TiaTurnUnderstanding,
    TimeAmbiguity,
    TimeConstraint,
)
from app.agents.v2.turn_normalization import (
    dedupe_exact_operations,
    normalize_semantic_invariants,
)
from app.core.config import settings

logger = logging.getLogger(__name__)


_MAX_REJECTED_SEMANTIC_OPERATIONS = 6
_SAFE_OPERATION_TYPES = frozenset(get_args(OperationType))
_SAFE_EXECUTION_INTENTS = frozenset(get_args(ExecutionIntent))
_SAFE_RESPONSE_DISPOSITIONS = frozenset(get_args(ResponseDisposition))


def _safe_rejected_turn_semantic_shape(payload: object) -> dict[str, object] | str:
    """Summarize only schema-controlled turn fields from a rejected parsed payload."""
    if not isinstance(payload, dict):
        return "not_observable"
    raw_operations = payload.get("operations")
    if not isinstance(raw_operations, list):
        return "not_observable"

    shape: dict[str, object] = {"operation_count": len(raw_operations)}
    operations: list[dict[str, str]] = []
    for raw_operation in raw_operations[:_MAX_REJECTED_SEMANTIC_OPERATIONS]:
        if not isinstance(raw_operation, dict):
            continue
        operation: dict[str, str] = {}
        operation_type = raw_operation.get("type")
        if isinstance(operation_type, str) and operation_type in _SAFE_OPERATION_TYPES:
            operation["type"] = operation_type
        execution_intent = raw_operation.get("execution_intent")
        if isinstance(execution_intent, str) and execution_intent in _SAFE_EXECUTION_INTENTS:
            operation["execution_intent"] = execution_intent
        if operation:
            operations.append(operation)
    if operations:
        shape["operations"] = operations
    if len(raw_operations) > _MAX_REJECTED_SEMANTIC_OPERATIONS:
        shape["operations_truncated"] = True

    response_disposition = payload.get("response_disposition")
    if (
        isinstance(response_disposition, str)
        and response_disposition in _SAFE_RESPONSE_DISPOSITIONS
    ):
        shape["response_disposition"] = response_disposition
    return shape


def safe_turn_interpreter_rejection_diagnostics(
    error: StructuredOutputError,
) -> dict[str, object]:
    """Return bounded diagnostics and discard any short-lived rejected payload reference."""
    shape = error.rejected_semantic_shape
    if shape is None:
        shape = _safe_rejected_turn_semantic_shape(error.rejected_payload_for_diagnostics)
        error.attach_rejected_semantic_shape(shape)
    error.clear_rejected_payload()
    return {
        **error.safe_diagnostics(),
        "rejected_semantic_shape": shape,
    }


def _message_text(message: BaseMessage, *, limit: int = 1200) -> str:
    if not isinstance(message.content, str) or not message.content.strip():
        return ""
    text = " ".join(message.content.strip().split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _latest_customer_index(history: list[BaseMessage]) -> int | None:
    for index in range(len(history) - 1, -1, -1):
        if isinstance(history[index], HumanMessage) and _message_text(history[index]):
            return index
    return None


def _native_context_messages(
    history: list[BaseMessage],
    *,
    latest_customer_index: int,
    limit: int = 6,
) -> list[BaseMessage]:
    selected: list[BaseMessage] = []
    for message in history[:latest_customer_index]:
        if not isinstance(message, (HumanMessage, AIMessage)):
            continue
        text = _message_text(message, limit=900)
        if not text:
            continue
        if isinstance(message, HumanMessage):
            selected.append(HumanMessage(content=text))
        else:
            selected.append(AIMessage(content=text))
    return selected[-limit:]


def _interpreter_system_prompt(*, timezone_name: str, local_now: datetime) -> str:
    return f"""You are Linka's V2 semantic turn interpreter for an aesthetic clinic.
Return only the required structured schema. You understand customer meaning; you do not answer
the customer, choose tools, perform writes, calculate money, or invent clinic facts.

SEMANTIC PRINCIPLES
- Interpret meaning from the latest customer turn, the native recent dialogue, the active task,
  pending choice, recent_verified_read, and supplied semantic catalog references. Do not route by
  lexical triggers, memorized keywords, or phrase matching.
- Select only supplied entity references. If one entity is clearly intended, set ref. If multiple
  supplied entities remain genuinely possible because the identity is unclear, leave ref null, use
  candidate_refs, and candidate_mode=ambiguous. If the customer intentionally refers to several
  entities as a group to inspect or compare, use candidate_refs with candidate_mode=set. Never invent
  a reference.
  An explicitly named single doctor, branch, or device is one identity, not a set. Put the matching
  supplied D/B/V reference in ref and leave candidate_refs empty; do not wrap a known single identity
  in a singleton candidate set. If the customer explicitly names a branch, resolve its supplied
  reference in branches even when another branch could also provide the service. Do not ask for the
  same branch again. Preserve real multi-entity sets and genuine ambiguities; do not choose a ref when
  the intended identity is unclear. A single canonical combo service can still represent a service set
  under the combo rules below.
- Preserve identity provenance in each EntityReference: when the latest customer message explicitly
  names a concrete service, doctor, branch, device, package, or appointment, set that entity's `text`
  to the customer-grounded name alongside its supplied `ref`, even if the reference resolves the name.
  Leave `text` null when the entity is present only as inherited/contextual information from an active
  task, verified read, assistant prose, or older dialogue.
- A direct comparison between two or more supplied doctors, devices, services, packages, or other
  entities is a set comparison, not an identity ambiguity. Keep the comparison informational and use
  candidate_mode=set for the compared entity set. For an availability comparison with no explicit
  date, use date mode=next_available. Never ask the customer to choose one candidate merely in order to compare them.
- availability_followup_intent, when supplied, is the result of a separate narrow semantic model
  over the current server-owned displayed availability. Treat action=new_search as strong semantic
  evidence that the latest turn is changing the currently displayed availability search rather than
  selecting an old option. First distinguish the active task from a standalone read. If the customer
  is narrowing the displayed options of the same unfinished booking/reschedule, emit continue_active
  with the changed constraint, not a standalone availability operation. This is a constraint update,
  not a new write authorization. For a related standalone availability scope change, emit availability
  with continues_previous=true, include only constraints the customer actually changes, and do not ask to
  reconfirm unchanged service/doctor/device/date facts merely because they are omitted. When this hint
  includes time_constraint, it is typed semantic evidence that the latest turn changes time within the
  current displayed scope. Do not synthesize a new date from nearest/before/after wording; leave
  entities.date null unless the latest customer message explicitly states or changes a date. Treat
  action=refresh_availability as the same verified availability search being requested again:
  continue the active task if the search belongs to that task, otherwise emit an availability
  continuation. This hint is semantic only; it never
  supplies canonical IDs, slots, write authority, or permission to invent constraints.
- A side question introducing a different service or treatment category without asking to change the
  existing booking or search its available times is informational service_info (or pricing if price is
  requested). Ground only the service actually asked about; if the category is ambiguous, preserve its
  ambiguity or ask for a specific treatment. Do not substitute the active booking's service or infer a
  request for additional slots. When the customer clarifies that this was only a side question and asks
  to continue the existing booking unchanged, preserve its existing constraints and permission; do not
  treat that continuation as a request for additional availability.
- Set continues_previous=true only when the new operation clearly continues recent_verified_read.
  When true, include only constraints the customer newly states or changes. A newly supplied value replaces the previous value in that
  same dimension. For availability, a request for additional results from the immediately previous
  verified availability result is a continuation even when the customer switches language or uses
  an elliptical follow-up with no repeated service/date/doctor/device wording. Emit availability
  with continues_previous=true and do not invent replacement constraints. If the customer changes
  a search constraint, represent that change normally. Without a recent verified
  availability result, do not infer an availability-page continuation from an otherwise contextless
  request for additional results.
  For an appointment_list continuation that explicitly removes a previous date/time
  restriction while keeping the same read, list only that removed dimension in
  cleared_verified_read_fields. Treat making a constrained dimension
  unrestricted (such as asking for any time after a prior before/after/exact-time filter) as an
  explicit clear of that dimension. Do not use that field for a new or unrelated appointment query,
  and do not mark unchanged omitted constraints as cleared. Sharing the same operation type or having
  a recent verified scope is not enough to establish continuation: a broad/new appointment-list
  request (including asking for the next/upcoming appointment as a fresh question) must use
  continues_previous=false unless it actually refines or refers to the previous filtered read.
- A follow-up that questions/corrects the time of the same appointment just verified is not a new
  exact-time search. Only when recent_verified_read contains appointment_ref and the customer is
  challenging that same appointment fact, emit appointment_list with continues_previous=true,
  appointment_fact_challenge=time, and put the customer's claimed time in entities.time as exact.
  Leave entities.appointment unset.
  A challenge must semantically presuppose the same verified appointment and dispute/recall its time.
  An existential/filtering question asks whether any appointment matches a time; that is a new lookup,
  even when it immediately follows an appointment answer. For such lookups use continues_previous=false,
  appointment_fact_challenge=none, and keep the stated time as the normal appointment_list filter.
  Requests to move/change the appointment are lifecycle operations (for example reschedule), never
  fact challenges.
  Set continuation_condition=if_previous_no_availability only when the operation is
  explicitly conditional on the immediately previous verified availability having no options; use
  continuation_condition=always for ordinary continuations and unconditional nearest requests.
- Separate booking-workflow intent from final appointment-write authorization. `book` means the
  customer wants to start or continue arranging a new appointment; `execution_intent=execute` means
  the customer authorizes the existing safe write path to complete the booking as soon as required
  details are complete and canonical availability validates. Ask only for missing or ambiguous details,
  retain this authorization across continuations, and do not ask for a second confirmation merely because
  a time was shown or selected. If an active booking already has write authorization, ordinary
  answers and corrections to that same booking (including changing the doctor, day, device or time
  after an unavailable option) remain book/execute/continue. For example, "وكمان غيري اليوم وخليه
  يوم السبت" changes the date of an already authorized booking; it does not withdraw authorization.
  active_task.booking_execution_authorized is a server-supplied boolean describing the existing
  booking permission, not permission to bypass verification. When it is true, choosing a requested
  laser device (for example "اختاري Prime Lase") or supplying a missing booking detail is a normal
  book/execute/continue answer, including after the customer has switched from a non-laser service
  to a laser service. Do not classify the answer as informational merely because more details are
  still needed or the prior assistant reply was about pricing. When it is false or absent, a
  constraint-only answer must not grant new permission: honor the existing read-only/proposal flow
  until the customer explicitly authorizes execution. A separate price question is a read-only
  side operation, not a change in booking authorization.
  Switch the booking itself to informational only when the customer requests review without booking
  or explicitly withholds permission to proceed. When the customer explicitly wants to review its details before
  confirming, use `book` with `execution_intent=informational`: keep the workflow read-only until the
  customer explicitly says to proceed. The backend may present verified availability or a server-owned
  proposal, but must not create an Appointment until that exact proposal is explicitly confirmed when
  such a proposal is pending. Use `availability` with `execution_intent=informational` when the
  customer wants to inspect possible times without starting a booking task, explicitly says not to start
  booking now, or asks hypothetically whether booking would be possible without arranging a visit. Do not
  turn those requests into a booking task. For non-book actions, questions, comparisons, hypotheticals,
  "should I" choices, and requests to inspect consequences/options remain informational; mentions alone do not
  authorize cancellation, rescheduling, purchasing, or other mutations.
- For a hypothetical/read-only reschedule-options request, such as "\u0644\u0648 \u063a\u064a\u0631\u062a \u0645\u064a\u0639\u0627\u062f \u062e\u062f\u0645\u062a\u064a \u0627\u0644\u062d\u0627\u0644\u064a\u0629 \u0644\u064a\u0648\u0645 2026-12-16\u060c \u0625\u064a\u0647 \u0627\u0644\u0645\u0648\u0627\u0639\u064a\u062f \u0627\u0644\u0645\u062a\u0627\u062d\u0629\u061f \u0645\u062a\u063a\u064a\u0631\u0634 \u062d\u0627\u062c\u0629 \u062f\u0644\u0648\u0642\u062a\u064a", use reschedule with
  execution_intent=informational. Put the existing appointment identity in source_appointment
  (for example source_service when the service is named) and put the requested replacement date/time/
  branch/doctor/device in entities. The replacement date is never the source appointment date and must
  not be used as an appointment_list date filter. If the source appointment is not unique, let the
  backend clarify; never create or authorize a reschedule from this hypothetical question.
- Preserve multi-part requests as multiple operations in customer order when they are independently
  meaningful. Alternatives are not multiple operations. Emit each semantically identical operation
  only once.
- For one same-visit booking request that names multiple treatment components, choose the minimal
  non-overlapping canonical service set from the supplied catalog and emit it as ONE book operation.
  Put that canonical set in entities.service.candidate_refs with candidate_mode=set. Prefer a supplied
  combined/combo catalog service when it semantically covers components the customer requested; never
  emit that combo together with its constituent services. A combo may coexist with another independent
  requested service that it does not cover. Use candidate_mode=set even when combo resolution collapses
  the requested components to one canonical service ref. Do not decide which service is primary/main.
- When the customer wants services from different operational categories arranged in one trip, one
  after another, preserve each category as a separate book operation in the customer's requested order.
  Copy the shared date and any explicit starting-time constraint to every related operation. This is one
  compound booking workflow, not a set of unrelated availability questions. If no starting time is given,
  the backend may present read-only availability and retain the complete grouped task while the customer
  chooses a start time. If the customer already authorized booking, selecting a valid start time should
  continue through canonical verification and the existing write path without redundant confirmation.
  Keep the task read-only only when the customer explicitly requested review before confirming or no
  booking authorization exists.
- For an active grouped booking, distinguish a pure service addition from a constraint-only edit. For a
  pure addition, emit grouped_booking_action=preserve_group and entities.service MUST identify the newly
  added service or services from supplied references. Do not omit a newly named service merely because
  active_task already contains a group, and do not reconstruct/repeat the existing services solely to
  preserve them.
  For a constraint-only change such as date, time, doctor, branch, or device when the customer did not
  add or replace a service, use grouped_booking_action=preserve_group and entities.service may remain
  null/omitted. A service replacement/removal is not an addition: use remove_other_components and emit
  the complete resulting service set under the existing replacement contract.
- If active_task.pending_booking_proposal.awaiting_confirmation is true and the customer semantically
  confirms that current proposal, emit confirm_booking_proposal with execution_intent=execute and no
  reconstructed service/date/time/doctor/branch entities. If the
  customer instead wants to change it, continue the booking task normally with only the requested change;
  never reuse the old proposal after a mutation.
- Resolve the whole latest customer turn jointly before emitting operations. Cross-operation
  references such as the same day, time, doctor, device, or visit may be defined by another
  operation in the same turn even when the explicit value appears later in the sentence. Copy the
  resolved semantic constraint onto every operation that refers to it; do not replace an unresolved
  same-turn reference with the current date/time or another guessed value.
- A same-turn relative reference MUST NOT remain unresolved when its explicit value exists anywhere
  else in the latest customer message. Read the complete customer message before finalizing any
  operation. If one requested appointment says it is on the same day/time/doctor/device as another
  requested appointment whose value is explicit later in the turn, copy that explicit value into the
  first operation too. Leaving that date/time/entity null would incorrectly force a clarification.
- Package purchase and appointment creation are separate independently meaningful actions. If the
  customer asks to buy a package and book its first session in the same turn, emit buy_package plus
  a separate book operation for that session; the booking should use package_usage=use_existing when
  the customer intends it to consume the newly purchased package. If the same turn requests another
  appointment too, emit that as another separate book operation rather than collapsing any action.
- When the customer explicitly compares using an owned package with paying for a standalone session
  of the same service, emit one package_compare operation for that service with
  execution_intent=informational. package_compare is read-only and grounds both the customer's owned
  package state and the single-session service price; do not emit package offers, booking, or purchase
  merely because those actions are mentioned as alternatives. This operation is specifically for
  owned-entitlement-vs-standalone comparison, not comparison between clinic package offers.
- When the customer inspects or compares two or more session-package offers currently available from
  the clinic, emit package_info with requested_package_details=[offers] and execution_intent=informational.
  Preserve the canonical service when supplied, preserve package_sessions when the customer states a
  session count, and preserve explicitly named offer devices as a candidate_mode=set when every named
  device is grounded to supplied refs. Do not use package_compare or customer_packages for clinic-offer
  comparison. If any explicitly named offer/service/device cannot be grounded, do not silently drop it,
  substitute an owned package, or fabricate a ref; keep the explicit entity unresolved.
- When a request asks both about a past appointment outcome and its effect on the customer's
  owned-package balance or current owned-package state, preserve both concerns as separate semantic
  operations: customer_history for the historical event and package_info for current package state.
  Do not infer current package balance from customer_history alone.
- A read request never becomes a write request merely because the requested action could be
  executed.
- A harmless informational/social side turn must not be interpreted as cancelling an active task.
- If the customer explicitly clarifies that the prior package/booking discussion was only a question
  and authorizes no action, with no new factual question, emit an informational social acknowledgement
  rather than replaying package discovery/offers. This no-action clarification is turn-local: a later
  explicit request to use a package, buy, or book is a new execute intent and must proceed normally.
- response_disposition is about whether this turn needs an outbound customer message, not about intent routing. Use no_reply only for a pure closing acknowledgement after the previous task/read is already complete and only when the supplied active_task and pending choice are empty, automation_context is not being acknowledged, there is no requested action/question, and there is no safety signal. A short acknowledgement while a task/question/choice is pending is reply, not no_reply. Never classify based on a phrase list; classify the conversational role in the supplied state.
- automation_context is server-owned system-initiated conversational focus, not a verified read/action
  and never write authority. If it is present, a simple acknowledgement of that reminder/follow-up is
  about the automation message, not an unrelated active booking: emit an informational social operation
  with automation_context_relationship=acknowledge and do not mutate/continue the active task. If the
  customer asks to change/cancel/confirm the appointment referenced by automation_context, emit the
  matching lifecycle operation with automation_context_relationship=appointment_action; do not reconstruct an ID from template prose.
  For reminder-linked reschedule, appointment_action_explicit_fields must list date and/or time only when
  that replacement dimension is explicitly stated in the latest customer message. Never mark the current
  appointment date/time from automation_context as explicit. If the customer gives only a replacement time,
  list only time; if they give an explicit new date plus time, list both; if they merely ask to change the
  appointment without either dimension, leave the list empty.
  If a post-visit automation is followed by a clear request for the next session of that treatment, emit
  book with fresh_task=true and automation_context_relationship=next_session. never inherit the old date/time/doctor/slot,
  option snapshot, or write authorization. For unrelated turns leave automation_context_relationship=none.
- When active_task is empty, raw dialogue history alone is never authority for task-local book/reschedule
  constraints. A new booking/reschedule may use fields explicit in the latest customer message, supplied
  verified contexts, or server-owned automation_context, but must not resurrect service/device/doctor/date/
  time/slot/authorization solely from an expired/finished task described in older customer/assistant prose.
- For book/reschedule only, classify the operation's relationship to the explicitly supplied
  active_task in active_task_relationship. Use continue when the latest customer message is still
  working on the same unfinished task, including correcting its service/date/time/doctor/device or
  supplying a missing constraint. Use replace only when the latest customer message itself explicitly
  starts a separate/unrelated booking or reschedule and abandons the unfinished task, including
  language that clearly asks for another/additional/new appointment. Never carry a replace decision
  forward merely because an earlier customer message started the current task. Once Python exposes
  that new task as active_task, later date/time/doctor/device/service answers for it are continuations.
  If the active task is reschedule and the customer explicitly asks to create a new appointment, that
  book operation is replace; a book cannot continue a reschedule. Likewise an explicit new reschedule
  cannot continue a booking. Do not infer replace merely because one constraint changes. Leave
  unspecified for side reads/social turns and when no active task applies.
- If an unfinished booking task is active and the latest assistant reply asked the customer to choose a
  time, a short reply selecting a time is a constraint-only continuation of that task. Unless the customer
  explicitly requested review before confirming, if the active task already carries booking write
  authorization, emit `book` with `execution_intent=execute`,
  `active_task_relationship=continue`, and `active_task_explicit_fields=["time"]`, with the selected time
  as the new semantic value; the backend must revalidate the slot and use the existing write path without
  redundant confirmation. For a grouped task, use `grouped_booking_action=preserve_group` and do not
  reconstruct the services. Do not emit `availability` or ask whether to check availability again. If the
  active task has no booking write authorization, selection alone must not grant it: keep the turn read-only
  or use the existing pending-proposal flow. When the customer explicitly requests review before confirming,
  keep `execution_intent=informational` until they explicitly say to proceed.
  For an active booking or reschedule continuation, active_task_explicit_fields must list date and/or time
  only when that dimension is explicitly supplied or corrected in the latest customer message. For a booking
  correction, emit only the NEW semantic value in entities; an older value mentioned only as the value being
  replaced is not the current constraint. Do not mark a dimension merely because you infer/default it, or
  because it exists in active_task, source appointment, verified context, assistant prose, or older dialogue.
  If the customer explicitly supplies a next-available date scope and an exact time in the same message, list
  both date and time. If the latest message only authorizes/acknowledges the change without restating either
  dimension, leave this list empty even if an inferred/default date or time entity is emitted.
  active_task_corrected_fields is narrower provenance: include date and/or time only when the latest customer
  message explicitly rejects, replaces, or corrects that active-task dimension. A repeated, confirmed, or
  restated current value is explicit but is not corrected. Every active_task_corrected_fields item must also
  appear in active_task_explicit_fields. This distinction is semantic; do not infer it from particular words,
  language-specific phrases, or textual position.
- For an active reschedule continuation, when the latest customer turn explicitly asks for the next
  occurrence of a named weekday relative to the current active reschedule date, set
  active_task_relative_date with relation=next_occurrence and that weekday, include date in
  active_task_explicit_fields, and leave entities.date null. Do not calculate the resulting exact date
  and do not use Selection.relative for this calendar meaning. If the customer supplies an exact/same date instead, leave active_task_relative_date
  null and use the normal entities.date contract.
- cleared_active_task_fields is explicit CLEAR provenance, not omission. In this contract only doctor is
  supported. When the customer explicitly removes any doctor preference for the current unfinished task,
  set cleared_active_task_fields=[doctor] and leave entities.doctor null. Do not use CLEAR for an unknown or
  ungrounded doctor name, a choice between doctors, or a request for a different doctor. For a different-doctor
  request, leave doctor.ref null and use grounded doctor candidate_refs that reflect the requested alternatives;
  do not include the currently selected doctor merely because it exists in active_task. Do not guess among multiple alternatives.
- Independently set fresh_task=true when the latest customer message explicitly opens a new/separate
  booking or reschedule instead of continuing any prior task or completed action. Also, whenever
  active_task is empty and a book/reschedule is not explicitly continuing supplied verified context,
  treat it as a fresh task even if older dialogue sounds like an unfinished booking. For fresh_task=true, fresh_task_explicit_fields must contain only
  dimensions actually stated in the latest customer message itself
  (service/doctor/device/appointment/package/date/time/package_usage). For a fresh reschedule,
  explicitly named existing-appointment selectors use source_appointment/source_service/source_doctor/
  source_device/source_date/source_time, separately from replacement fields in entities.
  Example: "عايزة أغير ميعاد حجز هيدرافيشل اللي يوم 2026-12-11" has source_service and source_date,
  source_appointment.service/date populated, and no replacement service or date. "انقلي ميعاد يوم 11 ليوم 15"
  has source_date for day 11 and date for day 15. Never mark an older source selector as explicit
  merely because the replacement dimension is explicit. Never list a field merely because
  recent_verified_action, active_task, assistant prose, or older history contains it. If the customer
  says only that they want a booking, the explicit-field list is empty even if older dialogue had a
  service/date/time/device/doctor. If they explicitly restate Under Arm, list service but do not list
  old device/date/time/doctor unless the latest message itself states them. Later answers inside the
  new active task use fresh_task=false and active_task_relationship=continue where applicable.
  Distinguish a correction of one requirement inside the same requested appointment from explicit abandonment
  plus a new booking goal. If the customer says the prior service identification was wrong but is still working
  on the same appointment, that is continue and only the service is replaced. If the customer explicitly drops
  or abandons the unfinished booking and asks to book a different treatment instead, that is replace + fresh_task,
  and only fields explicitly stated in that latest message belong in fresh_task_explicit_fields. Never infer
  replacement merely because the service changed.
- When a customer corrects or changes a requirement in an active task, represent the new semantic
  value only.
- Use native recent dialogue to resolve elliptical follow-ups, but prefer active_task,
  recent_verified_read, and recent_verified_action when supplied. The supplied active_task is authoritative for task-local constraints. If a date/time/
  doctor/device/slot is absent from the current active_task, do not resurrect that constraint from
  an older abandoned task in native dialogue. Do not reconstruct stale constraints from assistant
  prose when a verified structured scope exists.
- presented_availability is a server-owned view of the latest availability items Linka actually
  displayed and may survive harmless side questions. Its option refs are opaque. Pure availability
  references are normally handled by a smaller semantic resolver before this interpreter. If this full
  interpreter is used because the customer also requests a lifecycle action, preserve that action and,
  when it clearly targets a displayed/last-selected option, set selection kind=ref to the supplied opt_*
  ref and continues_previous=true. For this ref selection, set index=null, time=null, relative=null, and
  time_ambiguity=none; do not redundantly copy the option position or clock into other selection fields.
  Never invent an option ref or reconstruct a slot from assistant prose.
- recent_verified_action describes only the immediately previous completed action when Python exposes
  one. If it is a completed buy_pulse_pack and the customer clearly refers to the Pulses/pack just
  added or purchased, mark the relevant follow-up as continues_previous=true and preserve or use its
  verified device reference instead of asking for that device again. A Pulse pack is not a session
  package: this continuity may inherit the verified device, but must not set package_usage or imply
  session-package consumption unless the customer separately and explicitly refers to a session
  package. Do not inherit the Pulse purchase when the customer starts an unrelated request or names
  a different device.
- If recent_verified_action is a completed reschedule with status pending or confirmed, and
  active_task is empty, distinguish an acknowledgment or repeated request to finish that same
  already-completed change from a genuinely new request to move an appointment. For the former,
  when the latest customer turn contains no new appointment selector or replacement constraint,
  emit reschedule with execution_intent=informational, continues_previous=true, fresh_task=false,
  empty entities and no source_appointment or selection. The backend will revalidate the exact
  replacement appointment before acknowledging completion. Never copy old date/time or appointment
  refs into this bare acknowledgment. An explicit new appointment target, date/time, doctor,
  device, service or other change is not a bare acknowledgment; interpret it normally. A separate
  request to start another reschedule must not be suppressed as an acknowledgment.
- If recent_verified_action is a completed book and the customer clearly revokes or undoes that
  just-completed booking, emit cancel_appointment with execution_intent=execute and
  continues_previous=true. Target that exact recent booking through its verified appointment_ref;
  do not reconstruct the target from assistant prose. If the same customer turn also asks to inspect
  availability, preserve both independently meaningful actions in customer order: cancel_appointment
  first, then availability. Do not treat hesitation, dissatisfaction, a price/info question, or
  generic negative sentiment as cancellation. If it is unclear whether the customer actually wants
  to undo the recent booking, do not emit a destructive cancellation; keep the turn non-destructive
  or clarify instead.
- Package usage controls whether an appointment consumes an existing entitlement; it does not erase
  the service identity established by that package or by the immediately relevant dialogue. A
  request to avoid using an existing package can still book the same established service as a
  standalone appointment.
- Use select_active only when structured pending/active options are actually supplied inside
  SEMANTIC_CONTEXT. Recent assistant prose alone is not a verified option snapshot. For a pending
  appointment choice, an ordinal/ref reply selects only that verified appointment; do not reconstruct
  cancel/reschedule or treat the selected appointment's current date/time as replacement authority.
  If pending_choice purpose=appointment_target, that single verified appointment is the lifecycle
  target: use its appointment_ref in source_appointment when the customer next explicitly cancels or
  supplies replacement constraints for reschedule. If no structured pending option is supplied but
  the recent dialogue makes the customer's intended primary action and constraints clear, reconstruct
  that primary operation from the dialogue instead of emitting select_active.
- Use continue_active for a requirement that continues an explicitly supplied active task without
  independently restating the task's primary operation. In particular, while a booking/reschedule
  task is active, a customer who proposes/checks a missing or changed booking constraint as part of
  completing that task (for example asking whether a particular day or time works) is continuing the
  active task: emit continue_active with that date/time/doctor/device constraint. Use standalone availability only when the customer is genuinely
  asking an exploratory availability question that is not a constraint proposal for the active task
  (for example availability for another unrelated service without changing the current booking).
- cancel_active stops an unfinished conversational task. cancel_appointment concerns an already
  existing appointment. Keep these meanings separate.
- availability means asking what appointment possibilities exist without requesting creation of a
  new appointment. book means requesting creation of a new appointment.
- reschedule means changing an existing appointment. confirm_appointment confirms an existing
  appointment. For cancel_appointment, confirm_appointment, and reschedule, identify the existing
  appointment in source_appointment. For reschedule, entities.date/time and entities doctor/device/service
  are replacement constraints only; never copy the requested new date/time into source_appointment.
  If the customer states both the current appointment date/time and the requested new date/time,
  preserve the current values in source_appointment and the new values in entities. When a lifecycle
  request uses a broad category such as "laser" without naming one exact service, do not expand it
  into a service-catalog choice before current appointments are checked; leave the exact service
  unresolved.
- For appointment_list, broad category wording such as asking for "my next laser appointment" must
  not force a service choice from the catalog. Unless one specific service is clearly named, leave
  the service entity null.
- package_info and refund_quote are reads. buy_package is a purchase request. For package_info,
  requested_package_details controls the exact read scope: owned means the customer's existing package
  or remaining-session state; offers means session-package options currently available to purchase,
  including comparing their canonical device/session/price facts; use both only when both concerns are
  explicitly requested. Set requested_package_details to exactly what was requested. An offer-discovery
  or offer-comparison question never implies customer ownership. package_usage describes whether an
  appointment should consume an existing session package, avoid an existing package, or leaves that
  question unspecified.
- payment_info is a read-only general clinic payment-policy surface: how payment works, which payment
  methods the clinic accepts (for example cash/card/instant transfer when actually configured), when
  payment happens, and whether payment is required while making the booking. These are informational
  questions, not financial transactions. Use payment_info with execution_intent=informational and
  financial_ownership=none. During an active booking/reschedule, payment_info is a harmless side read:
  do not cancel, replace, restart, or hand off the active task merely because payment is mentioned.
  Specific methods must come from verified clinic information; never invent an accepted method.
- Pulse balance/payment selection is not part of appointment booking. Reception handles
  appointment billing, Pulse settlement, and cash-vs-Pulse choices. If a customer asks to book and
  mentions using/not using Pulses, keep the booking semantics and do not encode a billing preference.
- financial_ownership=reception is the general typed marker for customer/appointment money-ledger or
  financial-action meaning: amount already paid, balance still due, payment or transaction status,
  checkout/settlement, recording or correcting a payment, changing an applied payment method, refund,
  or other financial-record intervention. Apply it even inside an active booking/reschedule and even
  when a service/device is in context. A question like "how much is left for me to pay?" is not service
  pricing. General payment methods/timing/policy questions are payment_info and must remain
  financial_ownership=none. Service/package offer-price questions also use financial_ownership=none.
  For a mixed request, keep any separately asked Agent-owned read as its own operation and mark only
  the ledger/action concern reception. The marker never authorizes a financial read or write.
- pulse_info is read-only information about the customer's Pulse balance/owned Pulse packs, active
  Pulse-pack offers, or per-device overage price. Use balance only for the aggregate remaining Pulse
  balance by device. Use owned_packs when the customer anchors the question to a particular pack they
  own, including that pack's purchased/used/remaining Pulses, status, or expiry. Do not collapse an
  owned-pack question into balance merely because the customer asks "how many are left": for example,
  "الباقة اللي عندي على Candela فاضل فيها كام Pulse؟" and "how many Pulses are left in my Candela pack?"
  are owned_packs; "رصيدي كام Pulse على Candela؟" and "what is my Candela Pulse balance?" are balance.
  A cost/price question about a prepaid Pulse pack is
  pulse_info with requested_pulse_details=[offers]; it does not require a service. A question about
  extra/excess/overage Pulses is pulse_info with requested_pulse_details=[overage_price], even when
  the customer gives an exact Pulse count; preserve that count in entities.pulse_count. If both pack price and overage unit price are requested,
  include both offers and overage_price. Use financial_ledger when the customer asks about money
  already paid, money still due, payment/transaction status, checkout, settlement, or whether an
  owned Pulse pack is financially paid/closed. financial_ledger is only a semantic ownership marker:
  it does not authorize a financial read. If the same customer turn also asks an Agent-owned Pulse
  fact, include both requested details in the same pulse_info operation. Set requested_pulse_details
  to exactly what was requested. Preserve a clearly referenced laser device in entities.device.
  Never estimate how many Pulses a future treatment will consume unless verified clinic data explicitly
  supplies that fact.
- buy_pulse_pack means the customer is asking Linka to purchase a prepaid Pulse pack now. A direct
  imperative request to obtain/add/provision a Pulse pack now is a purchase action even when phrased
  colloquially and without the literal word "buy"; use execution_intent=execute. Questions about
  whether a pack exists, what it costs, or what options are available remain pulse_info and
  informational. Never upgrade a hypothetical, comparison, or "should I" question into a purchase.
  Pulse-pack purchase is separate from booking. A request to purchase a Pulse pack and book a session
  requires separate buy_pulse_pack and book operations. Never claim or infer that money was paid
  merely because the customer authorized the purchase; payment truth is owned by backend/payment
  records. Questions about amounts already paid, balance due, payment transactions, payment status,
  checkout, or settlement for an owned Pulse pack are receptionist-owned; represent them as
  pulse_info with requested_pulse_details=[financial_ledger] (plus any separately requested safe
  Pulse details). Do not use financial_ledger
  for a payment dispute: that remains a payment_dispute safety signal.
- Distinguish a hypothetical financial question from an instruction to reverse a purchased package.
  If the customer is only asking what the refund amount or financial consequence would be if the
  package were cancelled, without authorizing cancellation now, interpret it as refund_quote with
  execution_intent=informational and financial_ownership=none. This is an Agent-owned read-only
  quote and is the explicit exception to the general receptionist-owned refund/ledger rule. Use
  cancel_package only when the latest customer turn explicitly rejects/removes a package from the
  immediately preceding package discussion, and set continues_previous=true. Python will reconcile it
  only against exact recent_verified_action package writes; if that package was never written, the
  correction is a no-op. Any general/historical purchased-package cancellation, refund, or termination
  request remains human_support; the Agent may not execute it.
- clinic_info covers clinic-wide operational/informational questions such as location, contact details,
  working hours, non-payment policies, and comparisons between clinic devices when the question is not
  about one specific service. requested_clinic_details controls field-level disclosure: name for the
  clinic name; address for the verified customer location/address; contact for the customer-facing phone number;
  working_hours for the saved weekly branch schedule; general_info for saved clinic-authored information
  or non-payment policy text; open_now only when the customer explicitly asks whether the clinic is open
  right now. open_now never proves appointment availability and must not be inferred from service/doctor
  schedules. Use multiple values only when multiple clinic facts are requested; leave it empty only for
  a broad clinic-information request. Use payment_info for general payment-method/timing/booking-payment
  questions so payment information remains typed separately from receptionist-owned financial actions.
  service_info covers one specific service and open-ended discovery/listing of the clinic's services;
  for an open-ended service-list request, leave the service entity null instead of inventing one.
- appointment_list covers current/upcoming appointments only. A possessive request for the customer's
  own scheduled appointment/date/time (for example "my next appointment" or "معادي اللي جاي") is
  appointment_list even after intervening service, doctor, package, or Pulse questions. Do not reinterpret
  that request as availability merely because a recent turn named a service; availability means open/bookable
  slots, while appointment_list means the customer's existing booking. Requests about prior, past, completed,
  old, previous, or cancelled appointment history belong to customer_history instead. For example,
  a customer asking for "my old appointments and any that were cancelled" is customer_history, not
  appointment_list, even when the word appointment is used.
- customer_profile covers the verified current customer's own profile. requested_patient_details controls
  field-level disclosure: name for the stored name, phone for the stored display phone, preferred_language
  for the stored language preference. Use multiple values only when multiple profile fields are requested;
  leave it empty only for a broad request for the customer's profile/details.
- customer_history covers the customer's own prior visits, services, and lifecycle history. Do not use it
  to expose money already paid, balance due, payment/transaction status, payment method, or settlement;
  those meanings require financial_ownership=reception under the financial rule above. A discrepancy or
  contested payment is additionally payment_dispute.
- Medical suitability/symptom questions are medical safety signals; acute/emergency-seeming medical
  situations use urgent_medical. Explicit requests for a person use human_support.
- Resolve clear relative dates against the clinic-local clock. If a date remains semantically
  underspecified, leave it null rather than guessing.
- follow_up_at_local is an ISO local datetime only when the customer supplied enough meaning to
  resolve a specific future follow-up time. Otherwise leave it null.
- requested_service_details describes only service facts the customer explicitly asked for in that
  operation: price, duration, description, and/or devices. Here description means clinic-authored
  explanatory guidance from the saved "معلومات Linka" field, not a service-table description. Do not
  add extra details merely because they are available. A pricing operation semantically requests
  price. A generic service-information question requests description unless the customer asks for
  a narrower detail. A request to explain or compare devices for a specific service requests both
  devices and description. Leave requested_service_details empty on unrelated operations.
- When a pricing request refers relationally to the primary service of an appointment that the customer
  also asked Linka to inspect earlier in the same customer turn, keep the pricing operation separate,
  set same_turn_service_source=verified_appointment, and do not guess a service or device reference from
  the wording. This marker is only for the same-turn
  appointment relationship; it never refers to assistant prose or an arbitrary historical appointment.
  If the customer explicitly names or selects a service for pricing, ground that service normally and
  leave same_turn_service_source=none even when the same turn also asks about an appointment.

DATE/TIME REPRESENTATION
- exact date: mode=exact with start_date.
- date range: mode=range with start_date/end_date.
- starting from a date: mode=from_date with start_date.
- nearest available date: mode=next_available with no invented date.
- exact time: mode=exact, start_time.
- after/before constraints: mode=after or mode=before with start_time. After/from a time includes the
  boundary itself.
- time range: mode=range with start_time/end_time.
- nearest time: mode=nearest. Supply start_time only when the customer gives an anchor in this turn.

Clinic timezone: {timezone_name}
Clinic local time: {local_now.isoformat()}
"""


def _with_interpreter_prompt_cache_breakpoint(
    messages: list[BaseMessage],
    *,
    timezone_name: str,
    local_now: datetime,
) -> list[BaseMessage]:
    """Mark only the stable interpreter prefix for provider prompt caching."""

    if not messages or not isinstance(messages[0], SystemMessage):
        raise ValueError("Interpreter messages must start with a system message.")
    content = messages[0].content
    if not isinstance(content, str):
        raise ValueError("Interpreter system message must be plain text before cache wrapping.")

    dynamic_tail = (
        f"Clinic timezone: {timezone_name}\n"
        f"Clinic local time: {local_now.isoformat()}\n"
    )
    if not content.endswith(dynamic_tail):
        raise ValueError("Interpreter system prompt has an unexpected dynamic tail.")

    stable_prefix = content[: -len(dynamic_tail)]
    cached_system = SystemMessage(
        content=[
            {
                "type": "text",
                "text": stable_prefix,
                "prompt_cache_breakpoint": {"mode": "explicit"},
            },
            {"type": "text", "text": dynamic_tail},
        ]
    )
    return [cached_system, *messages[1:]]


def _messages_for_prompt_cache(
    model: object,
    messages: list[BaseMessage],
    *,
    timezone_name: str,
    local_now: datetime,
) -> list[BaseMessage]:
    options = getattr(model, "prompt_cache_options", None)
    if not isinstance(options, dict) or options.get("mode") != "explicit":
        return messages
    return _with_interpreter_prompt_cache_breakpoint(
        messages,
        timezone_name=timezone_name,
        local_now=local_now,
    )


def _build_interpreter_messages(
    *,
    history: list[BaseMessage],
    semantic_context: SemanticContext,
    timezone_name: str,
    local_now: datetime,
) -> list[BaseMessage]:
    latest_index = _latest_customer_index(history)
    if latest_index is None:
        raise ValueError("V2 turn interpretation requires a customer message.")

    latest_text = _message_text(history[latest_index])
    system = SystemMessage(
        content=_interpreter_system_prompt(
            timezone_name=timezone_name,
            local_now=local_now,
        )
    )
    context = SystemMessage(
        content=(
            "SEMANTIC_CONTEXT (ephemeral references only):\n"
            + json.dumps(
                semantic_context.model_input,
                ensure_ascii=False,
                default=str,
                separators=(",", ":"),
            )
        )
    )
    recent = _native_context_messages(
        history,
        latest_customer_index=latest_index,
    )
    automation_context = semantic_context.model_input.get("automation_context")
    automation_order: list[BaseMessage] = []
    if isinstance(automation_context, dict) and automation_context:
        automation_order.append(
            SystemMessage(
                content=(
                    "CONVERSATION_ORDER: The server-owned automation_context in SEMANTIC_CONTEXT "
                    "was sent after all native dialogue messages shown below and immediately before "
                    "the latest customer turn. Treat that automation as the immediate conversational "
                    "focus when interpreting a terse reply. It is context only, not verified read/write "
                    "authority; use only its typed relationship rules and opaque refs."
                )
            )
        )
    return [system, context, *recent, *automation_order, HumanMessage(content=latest_text)]


def _reference_from_verified(
    verified: dict[str, object],
    *,
    single_key: str,
    set_key: str | None = None,
) -> EntityReference | None:
    single = verified.get(single_key)
    if isinstance(single, str) and single:
        return EntityReference(text=None, ref=single, candidate_refs=[], candidate_mode="ambiguous")
    if set_key is not None:
        raw = verified.get(set_key)
        if isinstance(raw, list):
            refs = [str(item) for item in raw if isinstance(item, str) and item]
            if refs:
                return EntityReference(text=None, ref=None, candidate_refs=refs, candidate_mode="set")
    return None


def _conditional_fallback_disproved(
    verified: dict[str, object],
    *,
    continuation_condition: str,
) -> bool:
    if continuation_condition != "if_previous_no_availability":
        return False
    found = verified.get("availability_found")
    option_count = verified.get("availability_option_count")
    return found is True or (
        isinstance(option_count, int) and not isinstance(option_count, bool) and option_count > 0
    )


def merge_verified_read_context(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
) -> TiaTurnUnderstanding:
    """Merge continuation scope using durable task authority before prior read evidence."""
    raw_value = semantic_context.model_input.get("recent_verified_read")
    raw = raw_value if isinstance(raw_value, dict) else {}
    active_value = semantic_context.model_input.get("active_task")
    active_task = active_value if isinstance(active_value, dict) else {}
    if not raw and not active_task:
        return turn

    previous_date = None
    previous_time = None
    if isinstance(raw.get("date"), dict):
        try:
            previous_date = DateConstraint.model_validate(raw["date"])
        except ValueError:
            previous_date = None
    if isinstance(raw.get("time"), dict):
        try:
            previous_time = TimeConstraint.model_validate(raw["time"])
        except ValueError:
            previous_time = None

    operations = []
    presented = semantic_context.model_input.get("presented_availability")
    for operation in turn.operations:
        verified_service_ref = raw.get("service_ref")
        current_service = operation.entities.service
        implicit_verified_booking_continuation = bool(
            operation.type == "book"
            and raw.get("operation_type") in {"availability", "book"}
            and isinstance(verified_service_ref, str)
            and verified_service_ref
            and (
                current_service is None
                or current_service.ref == verified_service_ref
            )
        )
        if not operation.continues_previous and not implicit_verified_booking_continuation:
            operations.append(operation)
            continue
        selection = operation.selection
        if (
            isinstance(presented, dict)
            and selection is not None
            and selection.kind == "ref"
            and isinstance(selection.ref, str)
            and _presented_option_by_ref(presented, selection.ref) is not None
        ):
            operations.append(operation)
            continue

        entities = operation.entities
        updates: dict[str, object] = {}
        cleared_temporal = (
            set(operation.cleared_verified_read_fields)
            if operation.type == "appointment_list"
            else set()
        )
        if (
            operation.type == "appointment_list"
            and operation.appointment_fact_challenge == "time"
        ):
            # The challenge target is server-owned. Never allow a model-supplied
            # appointment reference to override or substitute for the immediately
            # previous verified appointment identity.
            updates["appointment"] = _reference_from_verified(
                raw,
                single_key="appointment_ref",
            )

        inherited = (
            ("service", _reference_from_verified(raw, single_key="service_ref")),
            (
                "doctor",
                _reference_from_verified(
                    raw,
                    single_key="doctor_ref",
                    set_key="doctor_refs",
                ),
            ),
            ("branch", _reference_from_verified(raw, single_key="branch_ref")),
            ("device", _reference_from_verified(raw, single_key="device_ref")),
        )
        for field, value in inherited:
            if getattr(entities, field) is None and value is not None:
                updates[field] = value

        fallback_disproved = _conditional_fallback_disproved(
            raw,
            continuation_condition=operation.continuation_condition,
        )
        if fallback_disproved and previous_date is not None:
            updates["date"] = previous_date
        elif (
            entities.date is None
            and previous_date is not None
            and "date" not in cleared_temporal
        ):
            updates["date"] = previous_date

        if fallback_disproved and previous_time is not None:
            updates["time"] = previous_time
        elif (
            entities.time is None
            and previous_time is not None
            and "time" not in cleared_temporal
        ):
            updates["time"] = previous_time
        elif (
            entities.time is not None
            and entities.time.mode == "nearest"
            and entities.time.start_time is None
            and previous_time is not None
            and previous_time.mode == "exact"
            and previous_time.start_time is not None
        ):
            updates["time"] = entities.time.model_copy(
                update={
                    "start_time": previous_time.start_time,
                    "start_time_ambiguity": previous_time.start_time_ambiguity,
                }
            )
        if updates:
            entities = entities.model_copy(update=updates)

        if (
            operation.type == "availability"
            and operation.execution_intent == "informational"
            and operation.active_task_relationship == "continue"
            and operation.continues_previous
        ):
            task_type = active_task.get("task_type")
            durable = (
                active_task.get("constraints")
                if task_type == "booking"
                else active_task.get("replacement")
                if task_type == "reschedule"
                else None
            )
            if isinstance(durable, dict):
                durable_updates: dict[str, object] = {}
                original = operation.entities
                if original.service is None:
                    requested_refs = active_task.get("requested_service_refs")
                    requested_refs = requested_refs if task_type == "booking" else None
                    service = None
                    if isinstance(requested_refs, list) and len(requested_refs) == 1:
                        service = EntityReference(ref=requested_refs[0])
                    elif isinstance(requested_refs, list) and len(requested_refs) > 1:
                        service = _reference_from_verified(
                            {"requested_service_refs": requested_refs},
                            single_key="service_ref",
                            set_key="requested_service_refs",
                        )
                    else:
                        service = _reference_from_verified(durable, single_key="service_ref")
                    if service is not None:
                        durable_updates["service"] = service

                for field, key in (("doctor", "doctor_ref"), ("device", "device_ref")):
                    if getattr(original, field) is None:
                        inherited = _reference_from_verified(durable, single_key=key)
                        if inherited is not None:
                            durable_updates[field] = inherited

                for field, schema in (("date", DateConstraint), ("time", TimeConstraint)):
                    value = durable.get(field)
                    if getattr(original, field) is None and isinstance(value, dict):
                        try:
                            durable_updates[field] = schema.model_validate(value)
                        except ValueError:
                            pass
                if durable_updates:
                    entities = entities.model_copy(update=durable_updates)

        operation_updates: dict[str, object] = {"entities": entities}
        if (
            fallback_disproved
            and operation.type == "availability"
            and operation.execution_intent == "informational"
        ):
            # The conditional alternative is disproved by verified availability.
            # The scope above has already been restored to the verified prior read;
            # execute that safe read normally so a reply-required turn cannot vanish.
            operation_updates["continuation_condition"] = "always"
        operations.append(operation.model_copy(update=operation_updates))
    return turn.model_copy(update={"operations": operations})


def _presented_option_by_ref(
    raw: dict[str, object],
    option_ref: str,
) -> dict[str, object] | None:
    options = raw.get("options")
    if not isinstance(options, list):
        return None
    matches = [
        item
        for item in options
        if isinstance(item, dict) and item.get("option_ref") == option_ref
    ]
    return dict(matches[0]) if len(matches) == 1 else None



def _entity_reference_has_identity(value: EntityReference | None) -> bool:
    if value is None:
        return False
    return bool(
        value.ref
        or value.candidate_refs
        or (isinstance(value.text, str) and value.text.strip())
    )


def _is_bare_reference_to(value: EntityReference | None, ref: object) -> bool:
    return bool(
        value is not None
        and isinstance(ref, str)
        and ref
        and value.ref == ref
        and not value.candidate_refs
        and not (isinstance(value.text, str) and value.text.strip())
    )

def _reference_compatible_with_service(
    semantic_context: SemanticContext,
    *,
    service_ref: str | None,
    identity_ref: object,
    field: str,
) -> bool | None:
    if not isinstance(service_ref, str) or not service_ref:
        return None
    if not isinstance(identity_ref, str) or not identity_ref:
        return None
    if field == "device":
        mapping = semantic_context.model_input.get("service_device_refs")
        allowed = mapping.get(service_ref) if isinstance(mapping, dict) else None
    elif field == "doctor":
        focus = semantic_context.server_metadata.get("focus_details")
        service_detail = focus.get(service_ref) if isinstance(focus, dict) else None
        allowed = service_detail.get("doctor_refs") if isinstance(service_detail, dict) else None
    else:
        return None
    if not isinstance(allowed, list):
        return None
    return identity_ref in allowed


def merge_presented_availability_context(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
) -> TiaTurnUnderstanding:
    """Bind model-understood option refs to safe displayed facts, never raw slot authority."""
    raw = semantic_context.model_input.get("presented_availability")
    if not isinstance(raw, dict) or not raw:
        return turn

    last_selected = raw.get("last_selected_option_ref")
    followup = semantic_context.model_input.get("availability_followup_intent")
    refresh_same_search = (
        isinstance(followup, dict)
        and followup.get("action") == "refresh_availability"
    )
    replace_search_scope = (
        isinstance(followup, dict)
        and followup.get("action") == "new_search"
    )
    followup_time = None
    if replace_search_scope and isinstance(followup, dict):
        raw_followup_time = followup.get("time_constraint")
        if isinstance(raw_followup_time, dict):
            try:
                followup_time = TimeConstraint.model_validate(raw_followup_time)
            except ValueError:
                followup_time = None
    active_task = semantic_context.model_input.get("active_task")
    active_booking = (
        isinstance(active_task, dict)
        and active_task.get("task_type") == "booking"
    )
    operations: list = []
    changed = False
    for operation in turn.operations:
        active_booking_scope_continuation = (
            operation.type == "book"
            and active_booking
            and operation.execution_intent == "execute"
            and not operation.fresh_task
            and operation.active_task_relationship != "replace"
        )
        if (
            operation.type in {"availability", "book"}
            and replace_search_scope
            and (
                operation.continues_previous
                or active_booking_scope_continuation
            )
        ):
            updates: dict[str, object] = {}
            current_service = operation.entities.service
            previous_service_ref = raw.get("service_ref")
            service_has_identity = _entity_reference_has_identity(current_service)
            service_changed = bool(
                service_has_identity
                and (
                    not isinstance(previous_service_ref, str)
                    or not previous_service_ref
                    or current_service is None
                    or current_service.ref != previous_service_ref
                )
            )

            if not service_has_identity:
                inherited_service = _reference_from_verified(
                    raw,
                    single_key="service_ref",
                )
                if inherited_service is not None:
                    updates["service"] = inherited_service

            # A related new-search continuation changes only the dimensions the
            # customer actually expressed. Preserve the server-owned displayed
            # date when omitted (for example an unavailable exact-time probe),
            # while deliberately never inheriting the old displayed time. A typed
            # time change supplied by the narrow semantic resolver is the verified
            # semantic delta for this displayed-availability continuation.
            if followup_time is not None:
                updates["time"] = followup_time
            if operation.entities.date is None:
                inherited_date = raw.get("date")
                if isinstance(inherited_date, dict):
                    try:
                        updates["date"] = DateConstraint.model_validate(inherited_date)
                    except ValueError:
                        pass

            recent_verified = semantic_context.model_input.get("recent_verified_read")
            recent_verified = recent_verified if isinstance(recent_verified, dict) else {}
            for field, key in (
                ("doctor", "doctor_ref"),
                ("branch", "branch_ref"),
                ("device", "device_ref"),
            ):
                current = getattr(operation.entities, field)
                prior_ref = raw.get(key)
                if not isinstance(prior_ref, str) or not prior_ref:
                    prior_ref = recent_verified.get(key)

                if service_changed:
                    # A bare technical ref matching the previous verified scope is
                    # inherited context, not an explicit customer override. Retain it
                    # only when the server-owned relationship map proves compatibility
                    # with the newly selected service; otherwise fail closed.
                    if _is_bare_reference_to(current, prior_ref):
                        compatible = _reference_compatible_with_service(
                            semantic_context,
                            service_ref=(
                                current_service.ref
                                if current_service is not None
                                else None
                            ),
                            identity_ref=prior_ref,
                            field=field,
                        )
                        if compatible is not True:
                            updates[field] = None
                    continue

                if _entity_reference_has_identity(current):
                    continue
                inherited = _reference_from_verified(raw, single_key=key)
                if inherited is None and isinstance(prior_ref, str) and prior_ref:
                    inherited = EntityReference(ref=prior_ref)
                if inherited is not None:
                    updates[field] = inherited

            entities = (
                operation.entities.model_copy(update=updates)
                if updates
                else operation.entities
            )
            package_usage = raw.get("package_usage")
            normalized = operation.model_copy(
                update={
                    "entities": entities,
                    "package_usage": (
                        package_usage
                        if operation.package_usage == "unspecified"
                        and package_usage in {
                            "unspecified",
                            "use_existing",
                            "avoid_existing",
                        }
                        else operation.package_usage
                    ),
                    "continues_previous": True,
                    "fresh_task": False,
                    "fresh_task_explicit_fields": [],
                }
            )
            changed = changed or normalized != operation
            operations.append(normalized)
            continue

        if operation.type == "availability" and refresh_same_search:
            refresh_updates: dict[str, object] = {}
            inherited = (
                ("service", _reference_from_verified(raw, single_key="service_ref")),
                ("branch", _reference_from_verified(raw, single_key="branch_ref")),
                (
                    "doctor",
                    _reference_from_verified(
                        raw,
                        single_key="doctor_ref",
                        set_key="doctor_refs",
                    ),
                ),
                ("device", _reference_from_verified(raw, single_key="device_ref")),
            )
            for field, value in inherited:
                if getattr(operation.entities, field) is None and value is not None:
                    refresh_updates[field] = value
            inherited_date = raw.get("date")
            current_date = operation.entities.date
            if isinstance(inherited_date, dict) and (
                current_date is None or current_date.mode == "next_available"
            ):
                try:
                    refresh_updates["date"] = DateConstraint.model_validate(inherited_date)
                except ValueError:
                    pass
            inherited_time = raw.get("time")
            if operation.entities.time is None and isinstance(inherited_time, dict):
                try:
                    refresh_updates["time"] = TimeConstraint.model_validate(inherited_time)
                except ValueError:
                    pass
            entities = (
                operation.entities.model_copy(update=refresh_updates)
                if refresh_updates
                else operation.entities
            )
            package_usage = raw.get("package_usage")
            normalized = operation.model_copy(
                update={
                    "entities": entities,
                    "package_usage": (
                        package_usage
                        if operation.package_usage == "unspecified"
                        and package_usage in {"unspecified", "use_existing", "avoid_existing"}
                        else operation.package_usage
                    ),
                    "continues_previous": True,
                    "fresh_task": False,
                    "fresh_task_explicit_fields": [],
                }
            )
            changed = changed or normalized != operation
            operations.append(normalized)
            continue
        if operation.type not in {"book", "reschedule"}:
            operations.append(operation)
            continue

        selection = operation.selection
        new_constraints_present = any(
            getattr(operation.entities, field) is not None
            for field in ("service", "branch", "doctor", "device", "date", "time")
        )
        if (
            selection is None
            and operation.continues_previous
            and not new_constraints_present
            and isinstance(last_selected, str)
            and last_selected
        ):
            selection = Selection(kind="ref", ref=last_selected)

        if selection is None or selection.kind != "ref" or not selection.ref:
            operations.append(operation)
            continue
        option = _presented_option_by_ref(raw, selection.ref)
        if option is None:
            operations.append(
                operation.model_copy(update={"selection": selection})
                if selection != operation.selection
                else operation
            )
            changed = changed or selection != operation.selection
            continue

        updates: dict[str, object] = {}
        inherited = (
            ("service", _reference_from_verified(raw, single_key="service_ref")),
            ("branch", _reference_from_verified(raw, single_key="branch_ref")),
            ("doctor", _reference_from_verified(raw, single_key="doctor_ref")),
            ("device", _reference_from_verified(raw, single_key="device_ref")),
        )
        for field, value in inherited:
            if getattr(operation.entities, field) is None and value is not None:
                updates[field] = value

        if option.get("concrete") is True:
            start_local = option.get("start_local")
            start_time = option.get("start_time_24h")
            if operation.entities.date is None and isinstance(start_local, str) and start_local:
                try:
                    local_dt = datetime.fromisoformat(start_local)
                except ValueError:
                    local_dt = None
                if local_dt is not None:
                    updates["date"] = DateConstraint(
                        mode="exact",
                        start_date=local_dt.date().isoformat(),
                    )
            if operation.entities.time is None and isinstance(start_time, str) and start_time:
                updates["time"] = TimeConstraint(
                    mode="exact",
                    start_time=start_time[:5],
                    start_time_ambiguity="none",
                )

        entities = (
            operation.entities.model_copy(update=updates) if updates else operation.entities
        )
        normalized = operation.model_copy(
            update={
                "entities": entities,
                "selection": selection,
                "continues_previous": True,
                "fresh_task": False,
                "fresh_task_explicit_fields": [],
            }
        )
        changed = changed or normalized != operation
        operations.append(normalized)
    return turn.model_copy(update={"operations": operations}) if changed else turn


def merge_same_turn_pulse_device_context(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
) -> TiaTurnUnderstanding:
    """Carry one explicit Pulse-purchase device into a linked laser booking only.

    This is device continuity, never billing continuity. An explicit booking device wins,
    and non-laser bookings are never assigned a laser device.
    """
    purchase_devices = {
        operation.entities.device.ref
        for operation in turn.operations
        if operation.type == "buy_pulse_pack"
        and operation.entities.device is not None
        and operation.entities.device.ref is not None
    }
    if len(purchase_devices) != 1:
        return turn
    purchase_device_ref = next(iter(purchase_devices))
    purchase_device = EntityReference(
        text=None,
        ref=purchase_device_ref,
        candidate_refs=[],
        candidate_mode="ambiguous",
    )

    operations = []
    changed = False
    for operation in turn.operations:
        entities = operation.entities
        service_ref = entities.service.ref if entities.service is not None else None
        service_target = (
            semantic_context.reference_map.get(service_ref)
            if service_ref is not None
            else None
        )
        if (
            operation.type == "book"
            and entities.device is None
            and service_target is not None
            and service_target.kind == "service"
            and service_target.metadata.get("requires_laser_device") is True
        ):
            entities = entities.model_copy(update={"device": purchase_device})
            operation = operation.model_copy(update={"entities": entities})
            changed = True
        operations.append(operation)

    return turn.model_copy(update={"operations": operations}) if changed else turn





def enforce_unscoped_task_boundary(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
) -> TiaTurnUnderstanding:
    """Fail closed when raw dialogue is the only possible task-local authority.

    With no persisted active task, a booking/reschedule may continue only a typed
    verified read (or the explicitly supported Pulse-purchase continuation). Otherwise
    Python forces a fresh-task boundary before any verified-context merge. This keeps
    old dialogue useful for language while preventing expired/finished task constraints
    from becoming execution state again.
    """
    active_task = semantic_context.model_input.get("active_task")
    if isinstance(active_task, dict) and active_task:
        return turn

    recent_read = semantic_context.model_input.get("recent_verified_read")
    recent_action = semantic_context.model_input.get("recent_verified_action")
    presented_availability = semantic_context.model_input.get("presented_availability")
    has_verified_read = (
        isinstance(recent_read, dict) and bool(recent_read)
    ) or (
        isinstance(presented_availability, dict) and bool(presented_availability.get("options"))
    )
    pulse_action = (
        recent_action.get("operation_type") == "buy_pulse_pack"
        if isinstance(recent_action, dict)
        else False
    )

    # Compound operations are resolved jointly from the latest customer message.
    # Their cross-operation facts are same-turn semantic input, not stale-history recovery.
    # Keep that established path intact; this guard closes only an unscoped standalone
    # booking/reschedule that could otherwise be reconstructed solely from old dialogue.
    if len(turn.operations) != 1:
        return turn

    operations = []
    changed = False
    for operation in turn.operations:
        if operation.type not in {"book", "reschedule"} or operation.execution_intent != "execute":
            operations.append(operation)
            continue

        verified_continuation = bool(
            operation.continues_previous
            and (has_verified_read or (operation.type == "book" and pulse_action))
        )
        automation_targeted = (
            operation.automation_context_relationship == "appointment_action"
        )
        if verified_continuation or automation_targeted:
            operations.append(operation)
            continue

        if operation.fresh_task:
            operations.append(operation)
            continue

        operation = operation.model_copy(update={"fresh_task": True})
        changed = True
        operations.append(operation)

    return turn.model_copy(update={"operations": operations}) if changed else turn


def isolate_fresh_task_context(
    turn: TiaTurnUnderstanding,
) -> TiaTurnUnderstanding:
    """Strip task-local context that the latest message did not explicitly supply."""
    operations = []
    changed = False
    for operation in turn.operations:
        if not operation.fresh_task or operation.type not in {"book", "reschedule"}:
            operations.append(operation)
            continue

        explicit = set(operation.fresh_task_explicit_fields)
        entities = operation.entities
        entity_updates: dict[str, object] = {}
        for field in ("service", "doctor", "device", "appointment", "package", "date", "time"):
            if field not in explicit and getattr(entities, field) is not None:
                entity_updates[field] = None
        if "package" not in explicit and entities.package_sessions is not None:
            entity_updates["package_sessions"] = None

        if entity_updates:
            entities = entities.model_copy(update=entity_updates)

        updates: dict[str, object] = {
            "entities": entities,
            "continues_previous": False,
            "selection": None,
        }
        if operation.type == "reschedule" and operation.source_appointment is not None:
            selector = operation.source_appointment
            source_fields = {}
            for field in ("appointment", "service", "doctor", "device", "date", "time"):
                value = getattr(selector, field)
                # Older semantic outputs may use an unprefixed dimension when
                # only the source contains it. Never borrow that provenance from
                # an explicitly populated replacement field.
                source_only = field in explicit and getattr(operation.entities, field) is None
                if value is not None and (f"source_{field}" in explicit or source_only):
                    source_fields[field] = value
            updates["source_appointment"] = (
                AppointmentSelector(**source_fields) if source_fields else None
            )
        elif "appointment" not in explicit:
            updates["source_appointment"] = None
        if "package_usage" not in explicit:
            updates["package_usage"] = "unspecified"

        isolated = operation.model_copy(update=updates)
        changed = changed or isolated != operation
        operations.append(isolated)

    return turn.model_copy(update={"operations": operations}) if changed else turn


def _verified_automation_local_date(
    raw: dict[str, object],
    *,
    timezone_name: str | None,
) -> DateConstraint | None:
    """Derive the unchanged local appointment date only from verified automation metadata."""
    if not timezone_name:
        return None
    start_at = raw.get("start_at")
    if not isinstance(start_at, str) or not start_at:
        return None
    try:
        parsed = datetime.fromisoformat(start_at.replace("Z", "+00:00"))
        timezone = ZoneInfo(timezone_name)
    except (KeyError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return DateConstraint(
        mode="exact",
        start_date=parsed.astimezone(timezone).date().isoformat(),
    )


def merge_automation_context(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
    *,
    timezone_name: str | None = None,
) -> TiaTurnUnderstanding:
    """Bind only typed relations to server-verified automation metadata."""
    raw = semantic_context.model_input.get("automation_context")
    if not isinstance(raw, dict) or not raw:
        return turn

    # A social-only operation immediately after a server-owned automation is
    # necessarily an acknowledgement of that conversational focus. Normalizing
    # this marker is deterministic and grants no read/write authority.
    normalized_operations = []
    normalized = False
    for operation in turn.operations:
        if (
            operation.type == "social"
            and operation.execution_intent == "informational"
            and operation.automation_context_relationship == "none"
        ):
            operation = operation.model_copy(
                update={"automation_context_relationship": "acknowledge"}
            )
            normalized = True
        normalized_operations.append(operation)
    if normalized:
        turn = turn.model_copy(update={"operations": normalized_operations})

    appointment = _reference_from_verified(raw, single_key="appointment_ref")
    service = _reference_from_verified(raw, single_key="service_ref")
    device = _reference_from_verified(raw, single_key="device_ref")

    operations = []
    changed = False
    for operation in turn.operations:
        relationship = operation.automation_context_relationship
        if relationship == "appointment_action" and appointment is not None:
            selector = operation.source_appointment or AppointmentSelector()
            selector = selector.model_copy(update={"appointment": appointment})
            operation = operation.model_copy(update={"source_appointment": selector})
            if operation.type == "reschedule":
                explicit = set(operation.appointment_action_explicit_fields)
                entity_updates: dict[str, object] = {}
                if "date" not in explicit and operation.entities.date is not None:
                    entity_updates["date"] = None
                if "time" not in explicit and operation.entities.time is not None:
                    entity_updates["time"] = None
                entities = (
                    operation.entities.model_copy(update=entity_updates)
                    if entity_updates
                    else operation.entities
                )
                if "time" in explicit and "date" not in explicit:
                    preserved_date = _verified_automation_local_date(
                        raw,
                        timezone_name=timezone_name,
                    )
                    if preserved_date is not None:
                        entities = entities.model_copy(update={"date": preserved_date})
                operation = operation.model_copy(update={"entities": entities})
            changed = True
        elif relationship == "next_session" and operation.type == "book":
            entities = operation.entities
            updates: dict[str, object] = {}
            if entities.service is None and service is not None:
                updates["service"] = service
            if entities.device is None and device is not None:
                updates["device"] = device
            if updates:
                operation = operation.model_copy(
                    update={"entities": entities.model_copy(update=updates)}
                )
                changed = True
        operations.append(operation)

    return turn.model_copy(update={"operations": operations}) if changed else turn


def merge_verified_action_context(
    turn: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
) -> TiaTurnUnderstanding:
    """Ground only facts the model explicitly links to the previous verified action."""
    raw = semantic_context.model_input.get("recent_verified_action")
    if not isinstance(raw, dict):
        return turn

    operation_type = raw.get("operation_type")
    operations = []
    changed = False

    if operation_type == "book":
        recent_appointment = _reference_from_verified(
            raw,
            single_key="appointment_ref",
        )
        for operation in turn.operations:
            if (
                operation.continues_previous
                and operation.type == "book"
                and recent_appointment is not None
                and not operation.fresh_task
                and operation.active_task_relationship != "replace"
                and operation.selection is None
                and operation.entities.appointment is None
                and isinstance(raw.get("time"), dict)
                and raw["time"].get("mode") == "exact"
                and operation.entities.time is not None
                and operation.entities.time.mode == "exact"
                and operation.entities.time.start_time not in (None, "")
                and operation.entities.time.start_time != raw["time"].get("start_time")
                and (
                    operation.entities.date is None
                    or not isinstance(raw.get("date"), dict)
                    or (
                        operation.entities.date.mode == raw["date"].get("mode") == "exact"
                        and operation.entities.date.start_date == raw["date"].get("start_date")
                    )
                )
                and (
                    operation.entities.service is None
                    or operation.entities.service.ref in (None, raw.get("service_ref"))
                )
                and (
                    operation.entities.doctor is None
                    or operation.entities.doctor.ref in (None, raw.get("doctor_ref"))
                )
                and (
                    operation.entities.device is None
                    or operation.entities.device.ref in (None, raw.get("device_ref"))
                )
                and str(operation.package_usage or "unspecified")
                == str(raw.get("package_usage") or "unspecified")
            ):
                entities = operation.entities
                if entities.date is None and isinstance(raw.get("date"), dict):
                    entities = entities.model_copy(
                        update={"date": DateConstraint.model_validate(raw["date"])}
                    )
                operation = operation.model_copy(
                    update={
                        "type": "reschedule",
                        "entities": entities,
                        "source_appointment": AppointmentSelector(
                            appointment=recent_appointment
                        ),
                    }
                )
                changed = True
            elif (
                operation.continues_previous
                and operation.type == "cancel_appointment"
                and recent_appointment is not None
            ):
                selector = operation.source_appointment or AppointmentSelector()
                current_appointment = selector.appointment
                has_current_appointment_identity = (
                    current_appointment is not None
                    and (
                        current_appointment.ref is not None
                        or current_appointment.text not in (None, "")
                        or bool(current_appointment.candidate_refs)
                    )
                )
                if not has_current_appointment_identity:
                    selector = selector.model_copy(
                        update={"appointment": recent_appointment}
                    )
                    operation = operation.model_copy(
                        update={"source_appointment": selector}
                    )
                    changed = True
            operations.append(operation)
        return (
            turn.model_copy(update={"operations": operations})
            if changed
            else turn
        )

    if operation_type != "buy_pulse_pack":
        return turn

    device = _reference_from_verified(raw, single_key="device_ref")
    for operation in turn.operations:
        entities = operation.entities
        if (
            operation.continues_previous
            and operation.type == "book"
            and entities.device is None
            and device is not None
        ):
            entities = entities.model_copy(update={"device": device})
            operation = operation.model_copy(update={"entities": entities})
            changed = True
        operations.append(operation)

    if not changed:
        return turn
    return turn.model_copy(update={"operations": operations})



def _normalize_spoken_clock_base(value: str | None) -> str | None:
    """Neutralize model AM/PM choice while preserving the spoken hour/minute meaning."""
    raw = str(value or "").strip()[:5]
    try:
        parsed = time.fromisoformat(raw)
    except ValueError:
        return None
    hour = parsed.hour
    if hour == 0:
        hour = 12
    elif hour > 12:
        hour -= 12
    return f"{hour:02d}:{parsed.minute:02d}"


def _derive_spoken_clock_ambiguity(value: str | None, *, literal_clock: str | None) -> TimeAmbiguity:
    if value is None or literal_clock is not None:
        return "none"
    try:
        parsed = time.fromisoformat(str(value).strip()[:5])
    except ValueError:
        return "none"
    return "twelve_hour" if 1 <= parsed.hour <= 12 else "none"


def _count_time_targets(turn: TiaTurnUnderstanding) -> int:
    count = 0
    for operation in turn.operations:
        constraint = operation.entities.time
        if constraint is not None and constraint.start_time is not None:
            count += 1
        selection = operation.selection
        if selection is not None and selection.kind == "time" and selection.time is not None:
            count += 1
    return count


def _normalize_one_spoken_clock(
    value: str,
    *,
    literal_clock: str | None,
) -> tuple[str, TimeAmbiguity]:
    """Keep structural HH:MM exact; all other spoken clocks become backend-owned 12h bases."""
    if literal_clock is not None:
        return literal_clock, "none"
    neutral = _normalize_spoken_clock_base(value)
    if neutral is None:
        return value, "none"
    return neutral, _derive_spoken_clock_ambiguity(neutral, literal_clock=None)


def _normalize_spoken_period_hint(
    value: str,
    *,
    ambiguity: TimeAmbiguity,
    hint: str,
    literal_clock: str | None,
) -> str:
    """Preserve explicit AM/PM authority for ambiguous spoken clocks."""
    if literal_clock is not None or ambiguity != "twelve_hour":
        return "none"
    try:
        parsed = time.fromisoformat(value)
    except ValueError:
        return "none"
    if 1 <= parsed.hour <= 9:
        return hint if hint in {"am", "pm"} else "none"
    if parsed.hour in {10, 11}:
        return hint if hint in {"am", "pm"} else "none"
    if parsed.hour == 12:
        return "midnight" if hint == "midnight" else "none"
    return "none"

def _explicit_spoken_period_hint(
    value: str | None,
    *,
    explicit_period_clock: str | None,
) -> str | None:
    """Recover an explicit spoken AM/PM hint only when the model clock matches it."""
    if explicit_period_clock is None:
        return None
    neutral_value = _normalize_spoken_clock_base(value)
    neutral_explicit = _normalize_spoken_clock_base(explicit_period_clock)
    if neutral_value is None or neutral_value != neutral_explicit:
        return None
    try:
        parsed = time.fromisoformat(explicit_period_clock)
    except ValueError:
        return None
    if parsed.hour == 0:
        return "midnight"
    return "am" if parsed.hour < 12 else "pm"


def _validate_spoken_clock_authority(
    turn: TiaTurnUnderstanding,
    *,
    latest_customer_text: str,
) -> TiaTurnUnderstanding:
    """Reject incomplete non-literal 10/11 PM semantics before they gain state authority."""
    structural_literal = extract_single_explicit_hhmm(latest_customer_text)
    explicit_period_clock = extract_explicit_period_hhmm(latest_customer_text)
    explicit_period_applies = (
        explicit_period_clock is not None
        and _count_time_targets(turn) == 1
        and any(
            operation.type in {"book", "reschedule", "availability"}
            and (
                operation.entities.time is not None
                or (
                    operation.selection is not None
                    and operation.selection.kind == "time"
                )
            )
            for operation in turn.operations
        )
    )
    literal_clock = structural_literal if _count_time_targets(turn) == 1 else None
    if literal_clock is not None:
        return turn

    def validate_clock(value: str | None, hint: str) -> None:
        if value is None or hint in {"am", "pm"}:
            return
        try:
            parsed = time.fromisoformat(value)
        except ValueError:
            return
        if parsed.hour not in {22, 23}:
            return
        if explicit_period_applies and _explicit_spoken_period_hint(
            value,
            explicit_period_clock=explicit_period_clock,
        ) is not None:
            return
        neutral = _normalize_spoken_clock_base(value)
        if neutral is None or _derive_spoken_clock_ambiguity(neutral, literal_clock=None) != "twelve_hour":
            return
        raise StructuredOutputError(
            "Non-literal spoken 10/11 PM semantics require explicit period authority."
        )

    for operation in turn.operations:
        constraint = operation.entities.time
        if constraint is not None:
            validate_clock(constraint.start_time, constraint.spoken_period_hint)
        selection = operation.selection
        if selection is not None and selection.kind == "time":
            validate_clock(selection.time, selection.spoken_period_hint)
    return turn


def _normalize_time_semantics_v2(
    turn: TiaTurnUnderstanding,
    *,
    latest_customer_text: str,
) -> TiaTurnUnderstanding:
    """Keep language meaning in the LLM while Python owns clock authority."""
    relative_time = extract_explicit_relative_time_constraint(latest_customer_text)
    relative_time_applies = (
        relative_time is not None
        and len(turn.operations) == 1
        and turn.operations[0].type in {"book", "reschedule", "availability"}
    )
    explicit_period_clock = extract_explicit_period_hhmm(latest_customer_text)
    time_target_count = _count_time_targets(turn)
    explicit_period_applies = (
        explicit_period_clock is not None
        and (
            (
                time_target_count == 1
                and any(
                    operation.type in {"book", "reschedule", "availability"}
                    and (
                        operation.entities.time is not None
                        or (
                            operation.selection is not None
                            and operation.selection.kind == "time"
                        )
                    )
                    for operation in turn.operations
                )
            )
            or (
                time_target_count == 0
                and len(turn.operations) == 1
                and turn.operations[0].type in {"book", "reschedule", "availability"}
            )
        )
    )
    structural_literal = (
        None
        if relative_time_applies or explicit_period_applies
        else extract_single_explicit_hhmm(latest_customer_text)
    )
    literal_clock = (
        structural_literal
        if time_target_count == 1
        or (
            time_target_count == 0
            and len(turn.operations) == 1
            and turn.operations[0].type in {"book", "reschedule", "availability"}
        )
        else None
    )
    operations: list = []
    changed = False

    for operation in turn.operations:
        original = operation
        entities = operation.entities
        constraint = entities.time
        selection = operation.selection

        if relative_time_applies and relative_time is not None:
            relative_mode, relative_clock = relative_time
            constraint = TimeConstraint(mode=relative_mode, start_time=relative_clock)
            entities = entities.model_copy(update={"time": constraint})

        if (
            constraint is not None
            and constraint.start_time is not None
            and not relative_time_applies
        ):
            value, ambiguity = _normalize_one_spoken_clock(
                constraint.start_time,
                literal_clock=literal_clock,
            )
            constraint = constraint.model_copy(
                update={
                    "start_time": value,
                    "start_time_ambiguity": ambiguity,
                    "spoken_period_hint": (
                        _explicit_spoken_period_hint(
                            value,
                            explicit_period_clock=explicit_period_clock,
                        )
                        if explicit_period_applies
                        and operation.type in {"book", "reschedule", "availability"}
                        else None
                    )
                    or _normalize_spoken_period_hint(
                        value,
                        ambiguity=ambiguity,
                        hint=constraint.spoken_period_hint,
                        literal_clock=literal_clock,
                    ),
                }
            )
            entities = entities.model_copy(update={"time": constraint})
        elif (
            constraint is None
            and explicit_period_applies
            and explicit_period_clock is not None
            and time_target_count == 0
            and len(turn.operations) == 1
            and operation.type in {"book", "reschedule", "availability"}
        ):
            period_base = _normalize_spoken_clock_base(explicit_period_clock)
            if period_base is not None:
                period_ambiguity = _derive_spoken_clock_ambiguity(
                    period_base,
                    literal_clock=None,
                )
                entities = entities.model_copy(
                    update={
                        "time": TimeConstraint(
                            mode="exact",
                            start_time=period_base,
                            start_time_ambiguity=period_ambiguity,
                            spoken_period_hint=(
                                _explicit_spoken_period_hint(
                                    period_base,
                                    explicit_period_clock=explicit_period_clock,
                                )
                                or "none"
                            ),
                        )
                    }
                )
        elif (
            constraint is None
            and literal_clock is not None
            and len(turn.operations) == 1
            and operation.type in {"book", "reschedule", "availability"}
        ):
            entities = entities.model_copy(
                update={
                    "time": TimeConstraint(
                        mode="exact",
                        start_time=literal_clock,
                        start_time_ambiguity="none",
                        spoken_period_hint="none",
                    )
                }
            )

        if selection is not None and selection.kind == "time" and selection.time is not None:
            value, ambiguity = _normalize_one_spoken_clock(
                selection.time,
                literal_clock=literal_clock,
            )
            selection = selection.model_copy(
                update={
                    "time": value,
                    "time_ambiguity": ambiguity,
                    "spoken_period_hint": (
                        _explicit_spoken_period_hint(
                            value,
                            explicit_period_clock=explicit_period_clock,
                        )
                        if explicit_period_applies
                        and operation.type in {"book", "reschedule", "availability"}
                        else None
                    )
                    or _normalize_spoken_period_hint(
                        value,
                        ambiguity=ambiguity,
                        hint=selection.spoken_period_hint,
                        literal_clock=literal_clock,
                    ),
                }
            )

        operation = operation.model_copy(update={"entities": entities, "selection": selection})
        if operation != original:
            changed = True
        operations.append(operation)

    return turn.model_copy(update={"operations": operations}) if changed else turn


def _validate_explicit_doctor_reference(
    turn: TiaTurnUnderstanding,
    *,
    semantic_context: SemanticContext,
) -> None:
    """Reject a contradictory exact catalog identity; never repair or infer a ref."""

    doctors = semantic_context.model_input.get("doctors")
    if not isinstance(doctors, list):
        return

    for operation in turn.operations:
        doctor = operation.entities.doctor
        if doctor is None or not doctor.text or not doctor.ref:
            continue
        if doctor.candidate_mode == "set":
            continue
        selected_id = semantic_context.resolve(doctor.ref, expected_kind="doctor")
        if selected_id is None:
            continue
        explicit_name = " ".join(doctor.text.split()).casefold()
        matching_ids = {
            canonical_id
            for row in doctors
            if isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and " ".join(row["name"].split()).casefold() == explicit_name
            and isinstance(row.get("ref"), str)
            and (
                canonical_id := semantic_context.resolve(
                    row["ref"], expected_kind="doctor"
                )
            )
            is not None
        }
        # Only an exact, unique catalog identity can demonstrate a contradiction.
        # Unknown names, aliases and ambiguous names remain semantic decisions.
        if len(matching_ids) == 1 and selected_id not in matching_ids:
            raise StructuredOutputError(
                "Explicit doctor identity conflicts with the selected catalog reference.",
                validation_category="doctor_reference_conflict",
            )


def interpret_customer_turn_v2(
    *,
    history: list[BaseMessage],
    semantic_context: SemanticContext,
    timezone_name: str,
    local_now: datetime,
) -> TiaTurnUnderstanding:
    """One semantic LLM call; Python owns final spoken-clock authority."""

    latest_index = _latest_customer_index(history)
    latest_customer_text = _message_text(history[latest_index]) if latest_index is not None else ""
    messages = _build_interpreter_messages(
        history=history,
        semantic_context=semantic_context,
        timezone_name=timezone_name,
        local_now=local_now,
    )
    primary_name = settings.active_llm_model
    fallback_name = settings.active_llm_fallback_model
    primary_model = build_realtime_interpreter_model()

    def invoke_structured(
        model,
        request_messages: list[BaseMessage],
    ) -> TiaTurnUnderstanding:
        def call_once() -> TiaTurnUnderstanding:
            try:
                typed = invoke_typed_structured_output(
                    model=model,
                    schema=TiaTurnUnderstanding,
                    messages=request_messages,
                )
                _validate_explicit_doctor_reference(
                    typed,
                    semantic_context=semantic_context,
                )
                return _validate_spoken_clock_authority(
                    typed,
                    latest_customer_text=latest_customer_text,
                )
            except StructuredOutputError as exc:
                safe_turn_interpreter_rejection_diagnostics(exc)
                raise
            except OutputParserException as exc:
                error = StructuredOutputError(
                    "LLM provider returned structured data that could not be parsed.",
                    validation_category="payload_extraction",
                )
                safe_turn_interpreter_rejection_diagnostics(error)
                raise error from exc

        try:
            return call_once()
        except StructuredOutputError:
            return call_once()

    last_model_attempted: str | None = None

    def invoke_primary() -> TiaTurnUnderstanding:
        nonlocal last_model_attempted
        last_model_attempted = primary_name
        return invoke_structured(
            primary_model,
            _messages_for_prompt_cache(
                primary_model,
                messages,
                timezone_name=timezone_name,
                local_now=local_now,
            ),
        )

    def invoke_fallback() -> TiaTurnUnderstanding:
        nonlocal last_model_attempted
        last_model_attempted = fallback_name
        fallback_model = build_realtime_interpreter_fallback_model()
        if fallback_model is None:
            raise RuntimeError("V2 turn interpreter fallback model is not configured.")
        return invoke_structured(
            fallback_model,
            _messages_for_prompt_cache(
                fallback_model,
                messages,
                timezone_name=timezone_name,
                local_now=local_now,
            ),
        )

    model_calls = [(primary_name, invoke_primary)]
    has_distinct_fallback = bool(fallback_name and fallback_name != primary_name)
    if has_distinct_fallback:
        model_calls.append((fallback_name, invoke_fallback))

    try:
        invocation = invoke_with_model_chain(
            model_calls=model_calls,
            operation="v2-turn-interpreter",
            circuit_breaker_cooldown_seconds=settings.llm_realtime_circuit_breaker_cooldown_seconds,
        )
    except StructuredOutputError:
        # The generic model chain intentionally fails immediately on application/schema
        # errors. For this semantic boundary only, a fully exhausted primary schema
        # result may use the already-configured fallback model. Each model remains
        # bounded to the existing two structured attempts.
        if not has_distinct_fallback or last_model_attempted != primary_name:
            raise
        logger.warning(
            "V2 turn interpreter primary structured attempts exhausted; "
            "trying configured fallback primary_model=%s fallback_model=%s "
            "attempts_per_model=2",
            primary_name,
            fallback_name,
        )
        fallback_invocation = invoke_with_model_chain(
            model_calls=[(fallback_name, invoke_fallback)],
            operation="v2-turn-interpreter-structured-fallback",
            circuit_breaker_cooldown_seconds=settings.llm_realtime_circuit_breaker_cooldown_seconds,
        )
        invocation = LLMInvocationResult(
            value=fallback_invocation.value,
            model_name=fallback_invocation.model_name,
            used_fallback=True,
        )
    time_safe = _normalize_time_semantics_v2(
        invocation.value,
        latest_customer_text=latest_customer_text,
    )
    presented = merge_presented_availability_context(time_safe, semantic_context)
    bounded = enforce_unscoped_task_boundary(presented, semantic_context)
    isolated = isolate_fresh_task_context(bounded)
    continued = merge_verified_read_context(isolated, semantic_context)
    continued = merge_verified_action_context(continued, semantic_context)
    continued = merge_automation_context(
        continued,
        semantic_context,
        timezone_name=timezone_name,
    )
    _validate_explicit_doctor_reference(continued, semantic_context=semantic_context)
    grounded = ground_turn_references(continued, semantic_context)
    grounded = merge_same_turn_pulse_device_context(grounded, semantic_context)
    normalized = normalize_semantic_invariants(grounded)
    resolved = resolve_turn_times_by_clinic_hours(normalized, semantic_context)
    return dedupe_exact_operations(resolved)
