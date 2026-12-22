from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.activity_event import ActivityEvent
from app.models.appointment import Appointment
from app.models.appointment_additional_service import AppointmentAdditionalService
from app.models.branch import Branch
from app.models.clinic_inventory import AppointmentProductLine
from app.models.doctor_service import DoctorService
from app.models.patient_package import PackageUsage, PatientPackage
from app.models.pulse_billing import PulseUsage
from app.models.service import Service
from app.services.activity import ActivityActorType, record_activity_event
from app.services.device_resolution import choose_device, compatible_devices
from app.services.inventory import InventoryOperationError, configured_device_price
from app.services.package_offers import (
    PackageOfferError,
    get_active_package_offer,
    purchase_package_offer,
)
from app.services.patient_packages import (
    PackageOperationError,
    consume_package_usage,
    consume_visit_package_usages,
    package_booking_rejection,
    reserve_additional_service_package_usage,
    reserve_package_usage,
    validate_package_for_booking,
)
from app.services.payments import (
    get_appointment_payment_summary,
    refresh_appointment_payment_snapshots,
)
from app.services.pulse_billing import (
    PulseBillingError,
    apply_additional_service_pulse_billing,
)

_EDITABLE_VISIT_STATUSES = frozenset(
    {"pending", "confirmed", "checked_in", "in_progress", "completed"}
)


class AppointmentCommerceError(ValueError):
    pass


class AppointmentCommerceNotFound(AppointmentCommerceError):
    pass


def _locked_appointment(
    db: Session, *, workspace_id: UUID, appointment_id: UUID
) -> Appointment:
    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.workspace_id == workspace_id,
            Appointment.id == appointment_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if appointment is None:
        raise AppointmentCommerceNotFound("Appointment not found.")
    return appointment


def _require_editable_visit(appointment: Appointment) -> None:
    if appointment.status not in _EDITABLE_VISIT_STATUSES:
        raise AppointmentCommerceError(
            "Services and packages cannot be changed on a cancelled, no-show, "
            "or rescheduled appointment."
        )


def _active_service(
    db: Session, *, workspace_id: UUID, service_id: UUID
) -> Service:
    service = db.scalar(
        select(Service).where(
            Service.workspace_id == workspace_id,
            Service.id == service_id,
            Service.is_active.is_(True),
        )
    )
    if service is None:
        raise AppointmentCommerceNotFound("Service not found or inactive.")
    return service


def _require_same_operational_category(
    db: Session,
    *,
    workspace_id: UUID,
    appointment: Appointment,
    candidate: Service,
) -> str:
    primary = _active_service(
        db, workspace_id=workspace_id, service_id=appointment.service_id
    )
    primary_category = (primary.operational_category or "").strip().casefold()
    candidate_category = (candidate.operational_category or "").strip().casefold()
    if (
        not primary_category
        or not candidate_category
        or primary_category != candidate_category
    ):
        raise AppointmentCommerceError(
            "Cross-category services require separate appointments."
        )
    return primary_category


def validate_additional_services_for_primary_change(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    primary_service_id: UUID,
    doctor_id: UUID,
    laser_device_key: str | None,
    currency: str,
) -> None:
    """Validate existing additional-service snapshots against a proposed primary visit.

    This is deliberately read-only: callers must run it before releasing package
    reservations or changing appointment fields.
    """
    lines = list(
        db.scalars(
            select(AppointmentAdditionalService)
            .where(
                AppointmentAdditionalService.workspace_id == workspace_id,
                AppointmentAdditionalService.appointment_id == appointment_id,
            )
            .order_by(AppointmentAdditionalService.id)
        ).all()
    )
    if not lines:
        return

    if any(line.service_id == primary_service_id for line in lines):
        raise AppointmentCommerceError(
            "The proposed primary service is already attached as an additional service."
        )

    primary = _active_service(
        db, workspace_id=workspace_id, service_id=primary_service_id
    )
    primary_category = (primary.operational_category or "").strip().casefold()
    primary_currency = (currency or "").strip().upper()

    for line in lines:
        additional = db.scalar(
            select(Service).where(
                Service.workspace_id == workspace_id,
                Service.id == line.service_id,
            )
        )
        if additional is None:
            raise AppointmentCommerceError(
                "An existing additional service is missing and requires staff review."
            )
        additional_category = (additional.operational_category or "").strip().casefold()
        if not primary_category or additional_category != primary_category:
            raise AppointmentCommerceError(
                "The proposed primary service is incompatible with an existing additional service category."
            )

        doctor_service = db.scalar(
            select(DoctorService.id).where(
                DoctorService.workspace_id == workspace_id,
                DoctorService.doctor_id == doctor_id,
                DoctorService.service_id == additional.id,
                DoctorService.is_active.is_(True),
            )
        )
        if doctor_service is None:
            raise AppointmentCommerceError(
                "The selected doctor cannot perform an existing additional service."
            )

        if additional.requires_laser_device:
            line_device = (line.laser_device_key or "").strip() or None
            # Existing line devices are independent historical snapshots. Do not
            # reprice or revalidate their current catalog activation on a primary edit.
            if line_device is None:
                raise AppointmentCommerceError(
                    "An existing additional laser service is missing its laser device; staff review is required."
                )
        if (line.currency or "").strip().upper() != primary_currency:
            raise AppointmentCommerceError(
                "The proposed primary service currency is incompatible with an existing additional service."
            )


def ensure_no_appointment_product_lines_before_rescheduling(
    db: Session, *, workspace_id: UUID, appointment_id: UUID
) -> None:
    """Fail closed when product rows need staff review before a visit is moved."""
    product_line_id = db.scalar(
        select(AppointmentProductLine.id)
        .where(
            AppointmentProductLine.workspace_id == workspace_id,
            AppointmentProductLine.appointment_id == appointment_id,
        )
        .limit(1)
    )
    if product_line_id is not None:
        raise AppointmentCommerceError(
            "This appointment contains product line items that require staff review before rescheduling."
        )


def transfer_additional_service_records_on_reschedule(
    db: Session,
    *,
    workspace_id: UUID,
    from_appointment_id: UUID,
    to_appointment_id: UUID,
) -> None:
    """Move add-on visit rows and their usage links without rewriting ledger facts.

    The appointment row must already be locked by the caller. Lock children in a
    stable order and preserve PackageUsage/PulseUsage identity, status, and timestamps.
    """
    lines = list(
        db.scalars(
            select(AppointmentAdditionalService)
            .where(
                AppointmentAdditionalService.workspace_id == workspace_id,
                AppointmentAdditionalService.appointment_id == from_appointment_id,
            )
            .order_by(AppointmentAdditionalService.id)
            .with_for_update()
        ).all()
    )
    line_ids = {line.id for line in lines}
    usage_stmt = select(PackageUsage).where(
        PackageUsage.workspace_id == workspace_id,
        PackageUsage.appointment_additional_service_id.is_not(None),
        or_(
            PackageUsage.appointment_id == from_appointment_id,
            PackageUsage.appointment_additional_service_id.in_(line_ids),
        ),
    )
    usages = list(
        db.scalars(usage_stmt.order_by(PackageUsage.id).with_for_update()).all()
    )
    pulse_usage_stmt = select(PulseUsage).where(
        PulseUsage.workspace_id == workspace_id,
        PulseUsage.appointment_additional_service_id.is_not(None),
        or_(
            PulseUsage.appointment_id == from_appointment_id,
            PulseUsage.appointment_additional_service_id.in_(line_ids),
        ),
    )
    pulse_usages = list(
        db.scalars(
            pulse_usage_stmt.order_by(PulseUsage.id).with_for_update()
        ).all()
    )
    lines_by_id = {line.id: line for line in lines}
    usages_by_line: dict[UUID, list[PackageUsage]] = {}
    for usage in usages:
        line = lines_by_id.get(usage.appointment_additional_service_id)
        if (
            line is None
            or usage.appointment_id != from_appointment_id
            or line.appointment_id != from_appointment_id
            or line.billing_context != "package_prepaid"
            or line.patient_package_id is None
            or usage.patient_package_id != line.patient_package_id
        ):
            raise AppointmentCommerceError(
                "Additional-service package usage does not match its appointment, "
                "service line, and patient package; staff review is required."
            )
        usages_by_line.setdefault(line.id, []).append(usage)

    for line in lines:
        linked_usages = usages_by_line.get(line.id, [])
        if line.billing_context == "package_prepaid":
            if line.patient_package_id is None or len(linked_usages) != 1:
                raise AppointmentCommerceError(
                    "Each package-prepaid additional service must have exactly one "
                    "matching package usage; staff review is required."
                )
        elif linked_usages:
            raise AppointmentCommerceError(
                "Package usage is linked to an additional service that is not package-prepaid."
            )

    for usage in pulse_usages:
        line = lines_by_id.get(usage.appointment_additional_service_id)
        if (
            line is None
            or usage.appointment_id != from_appointment_id
            or line.appointment_id != from_appointment_id
        ):
            raise AppointmentCommerceError(
                "Additional-service pulse usage does not match its appointment and service line; "
                "staff review is required."
            )

    # Validate every child relationship before changing any source or target FK.
    for line in lines:
        line.appointment_id = to_appointment_id
    for usage in usages:
        usage.appointment_id = to_appointment_id
    for usage in pulse_usages:
        usage.appointment_id = to_appointment_id
    db.flush()


def list_additional_services(
    db: Session, *, workspace_id: UUID, appointment_id: UUID
) -> list[AppointmentAdditionalService]:
    appointment = db.scalar(
        select(Appointment.id).where(
            Appointment.workspace_id == workspace_id,
            Appointment.id == appointment_id,
        )
    )
    if appointment is None:
        raise AppointmentCommerceNotFound("Appointment not found.")
    return list(
        db.scalars(
            select(AppointmentAdditionalService)
            .where(
                AppointmentAdditionalService.workspace_id == workspace_id,
                AppointmentAdditionalService.appointment_id == appointment_id,
            )
            .order_by(
                AppointmentAdditionalService.created_at,
                AppointmentAdditionalService.id,
            )
        ).all()
    )


def _default_additional_device(db, appointment, service):
    branch = db.get(Branch, appointment.branch_id)
    if branch is None:
        return None
    return choose_device(
        compatible_devices(db, service, branch), reference=appointment.laser_device_key,
    )


def add_additional_service(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    service_id: UUID,
    created_by_user_id: UUID | None,
    laser_device_key: str | None = None,
    actor_type: ActivityActorType = "staff",
    pulse_mode: str = "none",
    pulses_used: int | None = None,
    pulse_pack_offer_id: UUID | None = None,
    patient_package_id: UUID | None = None,
    package_offer_id: UUID | None = None,
    idempotency_key: str | None = None,
) -> AppointmentAdditionalService:
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)

    # The appointment lock serializes all intents using this operation key.
    # The existing activity event is the transactional receipt for every billing
    # mode (standard, pulse, existing packages, and new package purchases).
    billing_intent = (
        "package_purchase" if package_offer_id is not None
        else "package" if patient_package_id is not None
        else "standard" if pulse_mode == "none"
        else "pulse"
    )
    explicit_device = laser_device_key.strip() if laser_device_key is not None else None
    if explicit_device == "":
        raise AppointmentCommerceError("Select a valid additional service laser device.")
    request_identity = {
        "service_id": str(service_id),
        "patient_package_id": str(patient_package_id) if patient_package_id else None,
        "package_offer_id": str(package_offer_id) if package_offer_id else None,
        "laser_device_key": explicit_device,
        "laser_device_selection_explicit": explicit_device is not None,
        "billing_intent": billing_intent,
        "pulse_mode": pulse_mode,
        "pulses_used": pulses_used,
        "pulse_pack_offer_id": str(pulse_pack_offer_id) if pulse_pack_offer_id else None,
    }
    if idempotency_key:
        previous = db.scalar(
            select(ActivityEvent).where(
                ActivityEvent.workspace_id == workspace_id,
                ActivityEvent.action == "appointment.additional_service_added",
                ActivityEvent.entity_type == "appointment",
                ActivityEvent.entity_id == appointment.id,
                ActivityEvent.metadata_json["idempotency_key"].astext == idempotency_key,
            )
        )
        if previous is not None:
            info = previous.metadata_json or {}
            legacy_device_identity = "laser_device_selection_explicit" not in info
            if any(
                info.get(key) != value
                for key, value in request_identity.items()
                if not (
                    legacy_device_identity
                    and key in {"laser_device_key", "laser_device_selection_explicit"}
                )
            ):
                raise AppointmentCommerceError(
                    "Idempotency key was already used for a different additional service."
                )
            line_id = info.get("line_id")
            replay_stmt = (
                select(AppointmentAdditionalService)
                .where(
                    AppointmentAdditionalService.workspace_id == workspace_id,
                    AppointmentAdditionalService.appointment_id == appointment.id,
                    AppointmentAdditionalService.id == UUID(str(line_id)),
                    AppointmentAdditionalService.service_id == service_id,
                    AppointmentAdditionalService.billing_context == (
                        "package_prepaid" if billing_intent in {"package", "package_purchase"}
                        else "pulse_prepaid" if billing_intent == "pulse"
                        else "standard"
                    ),
                )
                if line_id
                else None
            )
            if replay_stmt is not None:
                if billing_intent == "package_purchase":
                    stored_package_id = info.get("package_id")
                    try:
                        stored_package_id = UUID(str(stored_package_id))
                    except (TypeError, ValueError):
                        stored_package_id = None
                    if stored_package_id is None:
                        raise AppointmentCommerceError(
                            "Additional service package operation cannot be safely replayed."
                        )
                    replay_stmt = replay_stmt.where(
                        AppointmentAdditionalService.patient_package_id == stored_package_id
                    )
                elif patient_package_id is not None:
                    replay_stmt = replay_stmt.where(
                        AppointmentAdditionalService.patient_package_id == patient_package_id
                    )
                else:
                    replay_stmt = replay_stmt.where(
                        AppointmentAdditionalService.patient_package_id.is_(None)
                    )
            replay_line = db.scalar(replay_stmt) if replay_stmt is not None else None
            if replay_line is None:
                raise AppointmentCommerceError(
                    "Additional service operation cannot be safely replayed."
                )
            # Old receipts stored the primary device as request identity, even for
            # non-laser lines. An explicit choice must also match the persisted line.
            if explicit_device is not None and replay_line.laser_device_key != explicit_device:
                raise AppointmentCommerceError(
                    "Idempotency key was already used for a different additional service."
                )
            return replay_line
    if patient_package_id is not None and package_offer_id is not None:
        raise AppointmentCommerceError(
            "Choose an existing package or a new package offer, not both."
        )
    if (patient_package_id is not None or package_offer_id is not None) and (
        pulse_mode != "none" or pulses_used is not None or pulse_pack_offer_id is not None
    ):
        raise AppointmentCommerceError(
            "Package billing cannot be combined with pulse billing."
        )
    if appointment.service_id == service_id:
        raise AppointmentCommerceError(
            "The primary appointment service is already included in this visit."
        )

    service = _active_service(
        db, workspace_id=workspace_id, service_id=service_id
    )
    _require_same_operational_category(
        db,
        workspace_id=workspace_id,
        appointment=appointment,
        candidate=service,
    )
    doctor_service = db.scalar(
        select(DoctorService).where(
            DoctorService.workspace_id == workspace_id,
            DoctorService.doctor_id == appointment.doctor_id,
            DoctorService.service_id == service_id,
            DoctorService.is_active.is_(True),
        )
    )
    if doctor_service is None:
        raise AppointmentCommerceError(
            "The appointment doctor cannot perform this additional service."
        )
    duplicate = db.scalar(
        select(AppointmentAdditionalService.id).where(
            AppointmentAdditionalService.workspace_id == workspace_id,
            AppointmentAdditionalService.appointment_id == appointment_id,
            AppointmentAdditionalService.service_id == service_id,
        )
    )
    if duplicate is not None:
        raise AppointmentCommerceError(
            "This additional service is already attached to the appointment."
        )

    # OD-08a: inherit only if compatible. A line never reserves another slot.
    if explicit_device is not None and not service.requires_laser_device:
        raise AppointmentCommerceError("A non-laser additional service cannot select a laser device.")
    device_key = None
    device_name = None
    if service.requires_laser_device:
        normalized_device = explicit_device or _default_additional_device(db, appointment, service)
        if normalized_device is None:
            raise AppointmentCommerceError(
                "Select a laser device for the additional service."
            )
        try:
            device_price = configured_device_price(
                db,
                workspace_id=workspace_id,
                service_id=service.id,
                device_key=normalized_device,
            )
        except InventoryOperationError as exc:
            raise AppointmentCommerceError(str(exc)) from exc
        price_minor = int(device_price.price_minor or 0)
        currency = device_price.currency
        device_key = device_price.device_key
        device_name = device_price.device_name
    else:
        price_minor = int(
            doctor_service.custom_price_minor
            if doctor_service is not None and doctor_service.custom_price_minor is not None
            else service.price_minor
        )
        currency = service.currency or appointment.currency

    if currency != appointment.currency:
        raise AppointmentCommerceError(
            "The additional service currency must match the appointment currency."
        )
    package_offer = None
    if package_offer_id is not None:
        try:
            package_offer = get_active_package_offer(
                db,
                workspace_id=workspace_id,
                offer_id=package_offer_id,
                for_update=True,
            )
        except PackageOfferError as exc:
            raise AppointmentCommerceError(str(exc)) from exc
        if package_offer.service_id != service.id:
            raise AppointmentCommerceError(
                "The selected package is for a different service."
            )
        if package_offer.device_key != device_key:
            raise AppointmentCommerceError(
                "The selected package is for a different laser device."
            )
        if str(package_offer.currency).upper() != str(currency).upper():
            raise AppointmentCommerceError(
                "The selected package currency does not match the additional service."
            )


    package = None
    if patient_package_id is not None:
        try:
            package = validate_package_for_booking(
                db,
                workspace_id=workspace_id,
                package_id=patient_package_id,
                patient_id=appointment.patient_id,
                service_id=service.id,
                appointment_start_at=appointment.start_at,
                laser_device_key=device_key,
            )
        except PackageOperationError as exc:
            raise AppointmentCommerceError(str(exc)) from exc
        if package.currency != currency:
            raise AppointmentCommerceError(
                "Selected package currency does not match the additional service."
            )
    elif package_offer is not None:
        try:
            package = purchase_package_offer(
                db,
                workspace_id=workspace_id,
                patient_id=appointment.patient_id,
                offer_id=package_offer.id,
                amount_paid_minor=0,
                payment_method="unknown",
                created_by_user_id=created_by_user_id,
                idempotency_key=idempotency_key,
                actor_type=actor_type,
                origin_appointment_id=appointment.id,
            )
        except (PackageOfferError, PackageOperationError) as exc:
            raise AppointmentCommerceError(str(exc)) from exc

    line = AppointmentAdditionalService(
        workspace_id=workspace_id,
        appointment_id=appointment.id,
        service_id=service.id,
        service_name=service.name,
        unit_price_minor=price_minor,
        currency=currency,
        laser_device_key=device_key,
        laser_device_name=device_name,
        created_by_user_id=created_by_user_id,
    )
    db.add(line)
    db.flush()

    if package is not None:
        try:
            usage = reserve_additional_service_package_usage(
                db,
                appointment=appointment,
                line=line,
                package=package,
                actor_type=actor_type,
                actor_user_id=created_by_user_id,
            )
        except PackageOperationError as exc:
            raise AppointmentCommerceError(str(exc)) from exc
        if appointment.status == "completed":
            # Consume *only* the new line, not old or unrelated visit usages.
            usage.status = "consumed"
            usage.used_at = datetime.now(UTC)
            record_activity_event(
                db,
                workspace_id=workspace_id,
                actor_type=actor_type,
                actor_user_id=created_by_user_id,
                action="package.session_consumed",
                entity_type="patient_package",
                entity_id=package.id,
                summary="Additional package session consumed for completed appointment",
                metadata={
                    "appointment_id": appointment.id,
                    "appointment_additional_service_id": line.id,
                    "sessions": 1,
                },
            )
    elif pulse_mode != "none":
        try:
            apply_additional_service_pulse_billing(
                db,
                appointment=appointment,
                line=line,
                pulses_used=int(pulses_used or 0),
                mode=pulse_mode,
                offer_id=pulse_pack_offer_id,
                changed_by_user_id=created_by_user_id,
                idempotency_key=idempotency_key,
            )
        except PulseBillingError as exc:
            raise AppointmentCommerceError(str(exc)) from exc

    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type=actor_type,
        actor_user_id=created_by_user_id,
        action="appointment.additional_service_added",
        entity_type="appointment",
        entity_id=appointment.id,
        summary="Additional visit service added",
        metadata={
            **request_identity,
            "idempotency_key": idempotency_key,
            "line_id": line.id,
            "price_minor": price_minor,
            "device_key": device_key,
            "package_id": package.id if package is not None else None,
        },
    )
    return line


def remove_additional_service(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    line_id: UUID,
    changed_by_user_id: UUID | None,
) -> None:
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)
    line = db.scalar(
        select(AppointmentAdditionalService)
        .where(
            AppointmentAdditionalService.workspace_id == workspace_id,
            AppointmentAdditionalService.appointment_id == appointment_id,
            AppointmentAdditionalService.id == line_id,
        )
        .with_for_update()
    )
    if line is None:
        raise AppointmentCommerceNotFound("Additional service not found.")
    if line.patient_package_id is not None:
        raise AppointmentCommerceError(
            "A package-backed additional service cannot be removed from the visit."
        )
    if line.billing_context == "pulse_prepaid":
        raise AppointmentCommerceError(
            "A pulse-billed additional service cannot be removed until its billing is corrected."
        )
    service_id = line.service_id
    db.delete(line)
    db.flush()
    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type="staff",
        actor_user_id=changed_by_user_id,
        action="appointment.additional_service_removed",
        entity_type="appointment",
        entity_id=appointment.id,
        summary="Additional visit service removed",
        metadata={"service_id": service_id},
    )


def purchase_package_for_appointment(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    offer_id: UUID,
    created_by_user_id: UUID | None,
    idempotency_key: str | None,
) -> PatientPackage:
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)

    if appointment.patient_package_id is not None:
        if idempotency_key:
            existing = db.scalar(
                select(PatientPackage).where(
                    PatientPackage.workspace_id == workspace_id,
                    PatientPackage.id == appointment.patient_package_id,
                    PatientPackage.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return existing
        raise AppointmentCommerceError(
            "This appointment is already linked to a package."
        )

    try:
        offer = get_active_package_offer(
            db, workspace_id=workspace_id, offer_id=offer_id, for_update=True
        )
    except PackageOfferError as exc:
        raise AppointmentCommerceError(str(exc)) from exc
    if offer.service_id != appointment.service_id:
        raise AppointmentCommerceError(
            "The selected package is for a different service."
        )
    if offer.device_key != appointment.laser_device_key:
        raise AppointmentCommerceError(
            "The selected package is for a different laser device."
        )

    payment_summary = get_appointment_payment_summary(
        db, workspace_id=workspace_id, appointment_id=appointment.id
    )
    other_visit_due = max(
        int(payment_summary.price_minor) - int(appointment.price_minor),
        0,
    )
    if int(payment_summary.net_paid_minor) > other_visit_due:
        raise AppointmentCommerceError(
            "Refund or reconcile the payment already applied to this service before "
            "converting this session to a package."
        )

    try:
        package = purchase_package_offer(
            db,
            workspace_id=workspace_id,
            patient_id=appointment.patient_id,
            offer_id=offer.id,
            amount_paid_minor=0,
            payment_method="unknown",
            created_by_user_id=created_by_user_id,
            external_reference=None,
            idempotency_key=idempotency_key,
            actor_type="staff",
            origin_appointment_id=appointment.id,
        )
        reserve_package_usage(
            db,
            appointment=appointment,
            package=package,
            actor_type="staff",
            actor_user_id=created_by_user_id,
        )
        if appointment.status == "completed":
            consume_package_usage(
                db,
                appointment=appointment,
                actor_type="staff",
                actor_user_id=created_by_user_id,
            )
    except (PackageOfferError, PackageOperationError) as exc:
        raise AppointmentCommerceError(str(exc)) from exc

    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type="staff",
        actor_user_id=created_by_user_id,
        action="appointment.converted_to_package",
        entity_type="appointment",
        entity_id=appointment.id,
        summary="Appointment converted to package usage",
        metadata={"package_id": package.id, "offer_id": offer.id},
    )
    return package


def purchase_package_for_additional_service(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    line_id: UUID,
    offer_id: UUID,
    created_by_user_id: UUID | None,
    idempotency_key: str | None,
) -> PatientPackage:
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)
    line = db.scalar(
        select(AppointmentAdditionalService)
        .where(
            AppointmentAdditionalService.workspace_id == workspace_id,
            AppointmentAdditionalService.appointment_id == appointment.id,
            AppointmentAdditionalService.id == line_id,
        )
        .with_for_update()
    )
    if line is None:
        raise AppointmentCommerceNotFound("Additional service not found.")

    if line.billing_context == "pulse_prepaid":
        raise AppointmentCommerceError(
            "A pulse-billed additional service cannot be converted to a package."
        )
    if line.patient_package_id is not None:
        if idempotency_key:
            existing = db.scalar(
                select(PatientPackage).where(
                    PatientPackage.workspace_id == workspace_id,
                    PatientPackage.id == line.patient_package_id,
                    PatientPackage.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return existing
        raise AppointmentCommerceError(
            "This additional service is already linked to a package."
        )

    payment_summary = get_appointment_payment_summary(
        db, workspace_id=workspace_id, appointment_id=appointment.id
    )
    other_visit_due = max(
        int(payment_summary.price_minor) - int(line.unit_price_minor),
        0,
    )
    if int(payment_summary.net_paid_minor) > other_visit_due:
        raise AppointmentCommerceError(
            "Refund or reconcile the payment already applied to this additional "
            "service before converting it to a package."
        )

    try:
        offer = get_active_package_offer(
            db, workspace_id=workspace_id, offer_id=offer_id, for_update=True
        )
    except PackageOfferError as exc:
        raise AppointmentCommerceError(str(exc)) from exc
    if offer.service_id != line.service_id:
        raise AppointmentCommerceError(
            "The selected package is for a different service."
        )
    if offer.device_key != line.laser_device_key:
        raise AppointmentCommerceError(
            "The selected package is for a different laser device."
        )

    try:
        package = purchase_package_offer(
            db,
            workspace_id=workspace_id,
            patient_id=appointment.patient_id,
            offer_id=offer.id,
            amount_paid_minor=0,
            payment_method="unknown",
            created_by_user_id=created_by_user_id,
            external_reference=None,
            idempotency_key=idempotency_key,
            actor_type="staff",
            origin_appointment_id=appointment.id,
        )
        reserve_additional_service_package_usage(
            db,
            appointment=appointment,
            line=line,
            package=package,
            actor_type="staff",
            actor_user_id=created_by_user_id,
        )
        if appointment.status == "completed":
            consume_visit_package_usages(
                db,
                appointment=appointment,
                actor_type="staff",
                actor_user_id=created_by_user_id,
            )
    except (PackageOfferError, PackageOperationError) as exc:
        raise AppointmentCommerceError(str(exc)) from exc

    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type="staff",
        actor_user_id=created_by_user_id,
        action="appointment.additional_service_converted_to_package",
        entity_type="appointment_additional_service",
        entity_id=line.id,
        summary="Additional visit service converted to package usage",
        metadata={"package_id": package.id, "offer_id": offer.id},
    )
    return package


# ---------------------------------------------------------------------------
# Reception: link a package the patient already owns to an existing visit item
# ---------------------------------------------------------------------------

_LINK_PRIMARY_ACTION = "appointment.existing_package_linked"
_LINK_ADDITIONAL_ACTION = "appointment.additional_service_existing_package_linked"
_ACTIVE_USAGE_STATUSES = frozenset({"reserved", "consumed"})


def _service_payment_block(
    db: Session, *, workspace_id: UUID, appointment_id: UUID, service_price_minor: int
) -> str | None:
    """Refuse when money already posted to the visit would cover this service.

    Linking a package removes the service price from the visit due. If the net
    amount collected is larger than what would remain due, staff must refund or
    reconcile first; payment history is never edited here.
    """
    summary = get_appointment_payment_summary(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    remaining_due = max(int(summary.price_minor) - int(service_price_minor), 0)
    if int(summary.net_paid_minor) > remaining_due:
        return (
            "Refund or reconcile the payment already applied to this service before "
            "linking an existing package."
        )
    return None


def _link_receipt(
    db: Session, *, workspace_id: UUID, action: str, idempotency_key: str
) -> ActivityEvent | None:
    return db.scalar(
        select(ActivityEvent).where(
            ActivityEvent.workspace_id == workspace_id,
            ActivityEvent.action == action,
            ActivityEvent.metadata_json["idempotency_key"].astext == idempotency_key,
        )
    )


def _usage_for_target(
    db: Session, *, appointment: Appointment, line_id: UUID | None
) -> PackageUsage | None:
    stmt = select(PackageUsage).where(
        PackageUsage.workspace_id == appointment.workspace_id,
        PackageUsage.appointment_id == appointment.id,
    )
    stmt = (
        stmt.where(PackageUsage.appointment_additional_service_id == line_id)
        if line_id is not None
        else stmt.where(PackageUsage.appointment_additional_service_id.is_(None))
    )
    return db.scalar(stmt.with_for_update())


def _check_link_replay(
    db: Session,
    *,
    appointment: Appointment,
    action: str,
    idempotency_key: str | None,
    line_id: UUID | None,
    patient_package_id: UUID,
    current_package_id: UUID | None,
) -> bool:
    """Return True when this request is a replay of a completed link."""
    if not idempotency_key:
        return False
    receipt = _link_receipt(
        db,
        workspace_id=appointment.workspace_id,
        action=action,
        idempotency_key=idempotency_key,
    )
    if receipt is None:
        return False
    info = receipt.metadata_json or {}
    expected = {
        "appointment_id": str(appointment.id),
        "line_id": str(line_id) if line_id else None,
        "package_id": str(patient_package_id),
    }
    if any(info.get(key) != value for key, value in expected.items()):
        raise AppointmentCommerceError(
            "Idempotency key was already used for a different package link."
        )
    usage = _usage_for_target(db, appointment=appointment, line_id=line_id)
    if (
        current_package_id != patient_package_id
        or usage is None
        or usage.patient_package_id != patient_package_id
        or usage.status not in _ACTIVE_USAGE_STATUSES
    ):
        raise AppointmentCommerceError(
            "Package link operation cannot be safely replayed."
        )
    return True


def _reuse_released_usage(
    usage: PackageUsage | None, *, package: PatientPackage
) -> UUID | None:
    """A released row keeps the one-usage-per-target slot; point it at ``package``.

    Released usage never counts against any package, so re-pointing it changes no
    balance. The previous package id is returned for the activity receipt.
    """
    if usage is None:
        return None
    if usage.status in _ACTIVE_USAGE_STATUSES:
        # The target is unlinked but still holds a live entitlement: the ledger
        # and the visit disagree, so refuse rather than guess.
        raise AppointmentCommerceError("This service is already linked to a package.")
    previous = usage.patient_package_id
    if previous == package.id:
        return None
    usage.patient_package_id = package.id
    return previous


def link_existing_package_to_appointment(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    patient_package_id: UUID,
    created_by_user_id: UUID | None,
    idempotency_key: str | None = None,
) -> tuple[Appointment, PackageUsage]:
    """Cover the primary service of an existing visit with an owned package."""
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)
    if _check_link_replay(
        db,
        appointment=appointment,
        action=_LINK_PRIMARY_ACTION,
        idempotency_key=idempotency_key,
        line_id=None,
        patient_package_id=patient_package_id,
        current_package_id=appointment.patient_package_id,
    ):
        usage = _usage_for_target(db, appointment=appointment, line_id=None)
        assert usage is not None
        return appointment, usage

    if appointment.billing_context == "pulse_prepaid":
        raise AppointmentCommerceError(
            "A pulse-billed appointment cannot be linked to a package. "
            "Switch billing back to a standard visit first."
        )
    if appointment.patient_package_id is not None:
        if appointment.patient_package_id == patient_package_id:
            usage = _usage_for_target(db, appointment=appointment, line_id=None)
            if usage is not None and usage.status in _ACTIVE_USAGE_STATUSES:
                return appointment, usage
        raise AppointmentCommerceError("This appointment is already linked to a package.")
    if appointment.billing_context != "standard" or appointment.package_external_id:
        raise AppointmentCommerceError("This appointment is already linked to a package.")

    payment_block = _service_payment_block(
        db,
        workspace_id=workspace_id,
        appointment_id=appointment.id,
        service_price_minor=int(appointment.price_minor),
    )
    if payment_block:
        raise AppointmentCommerceError(payment_block)

    try:
        package = validate_package_for_booking(
            db,
            workspace_id=workspace_id,
            package_id=patient_package_id,
            patient_id=appointment.patient_id,
            service_id=appointment.service_id,
            appointment_start_at=appointment.start_at,
            laser_device_key=appointment.laser_device_key,
        )
    except PackageOperationError as exc:
        raise AppointmentCommerceError(str(exc)) from exc
    if str(package.currency).upper() != str(appointment.currency).upper():
        raise AppointmentCommerceError(
            "Selected package currency does not match the appointment."
        )

    previous_package_id = _reuse_released_usage(
        _usage_for_target(db, appointment=appointment, line_id=None), package=package
    )
    try:
        usage = reserve_package_usage(
            db,
            appointment=appointment,
            package=package,
            actor_type="staff",
            actor_user_id=created_by_user_id,
        )
        # A reactivated released row returns early from the primitive; set the
        # appointment billing fields explicitly so both paths end identical.
        appointment.patient_package_id = package.id
        appointment.billing_context = "package_prepaid"
        appointment.package_external_id = package.external_id or str(package.id)
        if appointment.status == "completed":
            consume_package_usage(
                db,
                appointment=appointment,
                actor_type="staff",
                actor_user_id=created_by_user_id,
            )
    except PackageOperationError as exc:
        raise AppointmentCommerceError(str(exc)) from exc

    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type="staff",
        actor_user_id=created_by_user_id,
        action=_LINK_PRIMARY_ACTION,
        entity_type="appointment",
        entity_id=appointment.id,
        summary="Existing patient package linked to the appointment service",
        metadata={
            "idempotency_key": idempotency_key,
            "appointment_id": str(appointment.id),
            "line_id": None,
            "package_id": str(package.id),
            "usage_id": str(usage.id),
            "usage_status": usage.status,
            "service_id": str(appointment.service_id),
            "laser_device_key": appointment.laser_device_key,
            "previous_released_package_id": (
                str(previous_package_id) if previous_package_id else None
            ),
        },
    )
    return appointment, usage


def link_existing_package_to_additional_service(
    db: Session,
    *,
    workspace_id: UUID,
    appointment_id: UUID,
    line_id: UUID,
    patient_package_id: UUID,
    created_by_user_id: UUID | None,
    idempotency_key: str | None = None,
) -> tuple[AppointmentAdditionalService, PackageUsage]:
    """Cover one existing additional service line with an owned package."""
    appointment = _locked_appointment(
        db, workspace_id=workspace_id, appointment_id=appointment_id
    )
    _require_editable_visit(appointment)
    line = db.scalar(
        select(AppointmentAdditionalService)
        .where(
            AppointmentAdditionalService.workspace_id == workspace_id,
            AppointmentAdditionalService.appointment_id == appointment.id,
            AppointmentAdditionalService.id == line_id,
        )
        .with_for_update()
    )
    if line is None:
        raise AppointmentCommerceNotFound("Additional service not found.")
    if _check_link_replay(
        db,
        appointment=appointment,
        action=_LINK_ADDITIONAL_ACTION,
        idempotency_key=idempotency_key,
        line_id=line.id,
        patient_package_id=patient_package_id,
        current_package_id=line.patient_package_id,
    ):
        usage = _usage_for_target(db, appointment=appointment, line_id=line.id)
        assert usage is not None
        return line, usage

    if line.billing_context == "pulse_prepaid":
        raise AppointmentCommerceError(
            "A pulse-billed additional service cannot be linked to a package."
        )
    if line.patient_package_id is not None:
        if line.patient_package_id == patient_package_id:
            usage = _usage_for_target(db, appointment=appointment, line_id=line.id)
            if usage is not None and usage.status in _ACTIVE_USAGE_STATUSES:
                return line, usage
        raise AppointmentCommerceError(
            "This additional service is already linked to a package."
        )
    if line.billing_context != "standard":
        raise AppointmentCommerceError(
            "This additional service is already linked to a package."
        )

    payment_block = _service_payment_block(
        db,
        workspace_id=workspace_id,
        appointment_id=appointment.id,
        service_price_minor=int(line.unit_price_minor),
    )
    if payment_block:
        raise AppointmentCommerceError(payment_block)

    try:
        package = validate_package_for_booking(
            db,
            workspace_id=workspace_id,
            package_id=patient_package_id,
            patient_id=appointment.patient_id,
            service_id=line.service_id,
            appointment_start_at=appointment.start_at,
            laser_device_key=line.laser_device_key,
        )
    except PackageOperationError as exc:
        raise AppointmentCommerceError(str(exc)) from exc
    if str(package.currency).upper() != str(line.currency).upper():
        raise AppointmentCommerceError(
            "Selected package currency does not match the additional service."
        )

    previous_package_id = _reuse_released_usage(
        _usage_for_target(db, appointment=appointment, line_id=line.id), package=package
    )
    try:
        usage = reserve_additional_service_package_usage(
            db,
            appointment=appointment,
            line=line,
            package=package,
            actor_type="staff",
            actor_user_id=created_by_user_id,
        )
    except PackageOperationError as exc:
        raise AppointmentCommerceError(str(exc)) from exc
    line.patient_package_id = package.id
    line.billing_context = "package_prepaid"
    if appointment.status == "completed" and usage.status == "reserved":
        # Consume only this line's usage; other visit items are left untouched.
        usage.status = "consumed"
        usage.used_at = datetime.now(UTC)
        record_activity_event(
            db,
            workspace_id=workspace_id,
            actor_type="staff",
            actor_user_id=created_by_user_id,
            action="package.session_consumed",
            entity_type="patient_package",
            entity_id=package.id,
            summary="Additional package session consumed for completed appointment",
            metadata={
                "appointment_id": appointment.id,
                "appointment_additional_service_id": line.id,
                "sessions": usage.sessions_used,
            },
        )
    db.flush()

    refresh_appointment_payment_snapshots(
        db, workspace_id=workspace_id, appointment_ids={appointment.id}
    )
    record_activity_event(
        db,
        workspace_id=workspace_id,
        actor_type="staff",
        actor_user_id=created_by_user_id,
        action=_LINK_ADDITIONAL_ACTION,
        entity_type="appointment_additional_service",
        entity_id=line.id,
        summary="Existing patient package linked to an additional visit service",
        metadata={
            "idempotency_key": idempotency_key,
            "appointment_id": str(appointment.id),
            "line_id": str(line.id),
            "package_id": str(package.id),
            "usage_id": str(usage.id),
            "usage_status": usage.status,
            "service_id": str(line.service_id),
            "laser_device_key": line.laser_device_key,
            "previous_released_package_id": (
                str(previous_package_id) if previous_package_id else None
            ),
        },
    )
    return line, usage


def list_linkable_packages(
    db: Session, *, workspace_id: UUID, appointment_id: UUID
) -> list[dict]:
    """Read-only: for each visit item that can still take a package, list the
    patient's own packages that pass the shared booking eligibility rule."""
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.workspace_id == workspace_id,
            Appointment.id == appointment_id,
        )
    )
    if appointment is None:
        raise AppointmentCommerceNotFound("Appointment not found.")
    if appointment.status not in _EDITABLE_VISIT_STATUSES:
        return []

    targets: list[dict] = []
    if (
        appointment.billing_context == "standard"
        and appointment.patient_package_id is None
        and not appointment.package_external_id
    ):
        targets.append(
            {
                "target": "primary",
                "line_id": None,
                "service_id": appointment.service_id,
                "laser_device_key": appointment.laser_device_key,
                "currency": appointment.currency,
                "price_minor": int(appointment.price_minor),
            }
        )
    lines = db.scalars(
        select(AppointmentAdditionalService)
        .where(
            AppointmentAdditionalService.workspace_id == workspace_id,
            AppointmentAdditionalService.appointment_id == appointment.id,
            AppointmentAdditionalService.patient_package_id.is_(None),
            AppointmentAdditionalService.billing_context == "standard",
        )
        .order_by(AppointmentAdditionalService.created_at, AppointmentAdditionalService.id)
    ).all()
    for line in lines:
        targets.append(
            {
                "target": "additional_service",
                "line_id": line.id,
                "service_id": line.service_id,
                "laser_device_key": line.laser_device_key,
                "currency": line.currency,
                "price_minor": int(line.unit_price_minor),
            }
        )
    if not targets:
        return []

    owned = db.scalars(
        select(PatientPackage)
        .where(
            PatientPackage.workspace_id == workspace_id,
            PatientPackage.patient_id == appointment.patient_id,
            PatientPackage.service_id.in_({t["service_id"] for t in targets}),
        )
        .order_by(PatientPackage.purchased_at, PatientPackage.id)
    ).all()
    results: list[dict] = []
    for target in targets:
        eligible = [
            package
            for package in owned
            if package.service_id == target["service_id"]
            and str(package.currency).upper() == str(target["currency"]).upper()
            and package_booking_rejection(
                db,
                package,
                patient_id=appointment.patient_id,
                service_id=target["service_id"],
                appointment_start_at=appointment.start_at,
                laser_device_key=target["laser_device_key"],
            )
            is None
        ]
        if not eligible:
            continue
        results.append(
            {
                **target,
                "payment_block": _service_payment_block(
                    db,
                    workspace_id=workspace_id,
                    appointment_id=appointment.id,
                    service_price_minor=target["price_minor"],
                ),
                "packages": eligible,
            }
        )
    return results
