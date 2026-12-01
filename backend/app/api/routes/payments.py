from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.dependencies.section_access import require_section_access
from app.api.dependencies.security import (
    WorkspaceAccess,
    get_workspace_access,
)
from app.database.session import get_db
from app.models.appointment import Appointment
from app.models.payment_transaction import PaymentTransaction
from app.schemas.payments import (
    AppointmentCheckoutCreate,
    AppointmentDiscountUpdate,
    AppointmentPaymentSummaryRead,
    PaymentCreate,
    RefundCreate,
)
from app.services.appointment_checkout import (
    AppointmentCheckoutError,
    FinancialReviewStale,
    checkout_appointment,
    checkout_intent,
    checkout_receipt_matches,
)
from app.services.payments import (
    PaymentOperationError,
    PaymentOperationNotFound,
    _assert_same_refund_replay,
    _locked_appointment,
    get_appointment_payment_summary,
    record_payment,
    record_refund,
    set_appointment_discount,
)
from app.services.section_access import section_access_allows

router = APIRouter()


def _can_refund_appointment(access: WorkspaceAccess) -> bool:
    return section_access_allows(
        access.membership,
        workspace_id=access.workspace.id,
        user_id=access.user.id,
        section="administration",
    )


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _vault_refund_conflict(exc: DBAPIError) -> HTTPException | None:
    message = str(exc.orig)
    if "VAULT_REFUND_REQUIRES_APPROVED_FUNDING" in message:
        return _conflict(
            "رصيد الكاش في خزنة الريسبشن غير كافٍ لتنفيذ المرتجع بعد التوريد. "
            "لم يُسجّل المرتجع؛ يلزم توفر كاش كافٍ أو قرار من المدير بشأن تمويله."
        )
    if "VAULT_REFUND_SOURCE_MISMATCH" in message:
        return _conflict("تعذر إثبات مصدر تمويل المرتجع. لم يُسجّل أي مرتجع نقدي.")
    return None


# Recovery is deliberately a read-only POST (intent stays out of URL/logs).
# Absence means unknown, never proof of failure. Mutations recheck under the
# appointment lock before any write, including a retry with a missing receipt.
def _receipt(db: Session, workspace_id: UUID, appointment_id: UUID,
             key: str, payload: AppointmentCheckoutCreate | RefundCreate) -> bool:
    appointment = db.scalar(select(Appointment.id).where(
        Appointment.workspace_id == workspace_id, Appointment.id == appointment_id,
    ))
    if appointment is None:
        raise _not_found("Appointment not found.")
    try:
        if isinstance(payload, AppointmentCheckoutCreate):
            return checkout_receipt_matches(
                db, workspace_id=workspace_id, appointment_id=appointment_id,
                idempotency_key=key, intent=checkout_intent(**payload.model_dump(exclude={"reviewed_pulse"})),
            )
        previous = db.scalar(select(PaymentTransaction).where(
            PaymentTransaction.workspace_id == workspace_id, PaymentTransaction.idempotency_key == key,
        ))
        if previous is None:
            return False
        _assert_same_refund_replay(
            db, workspace_id=workspace_id, appointment_id=appointment_id, existing=previous,
            original_appointment=True, **payload.model_dump(),
        )
        return True
    except (AppointmentCheckoutError, PaymentOperationError) as exc:
        raise _conflict(str(exc)) from exc


def _stale_review() -> HTTPException:
    return HTTPException(status_code=409, detail={
        "code": "financial_review_stale", "message": "Account changed; review before submitting.",
    })


def _check_review(db: Session, workspace_id: UUID, appointment_id: UUID,
                  review: str, key: str | None,
                  payload: AppointmentCheckoutCreate | RefundCreate) -> bool:
    # No new lock/table/ACL: serialize against the same appointment write boundary.
    if not key:
        raise HTTPException(status_code=422, detail="Idempotency-Key is required with Financial-Review.")
    _locked_appointment(db, workspace_id=workspace_id, appointment_id=appointment_id)
    if _receipt(db, workspace_id, appointment_id, key, payload):
        return True
    current = get_appointment_payment_summary(
        db, workspace_id=workspace_id, appointment_id=appointment_id, include_review=True,
    )
    if current.financial_review != review:
        raise _stale_review()
    return False


@router.post("/appointments/{appointment_id}/checkout/recovery")
def recover_checkout(
    appointment_id: UUID, payload: AppointmentCheckoutCreate,
    access: Annotated[WorkspaceAccess, Depends(require_section_access("clinic_operations"))],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
) -> dict[str, str]:
    found = _receipt(db, access.workspace.id, appointment_id, idempotency_key, payload)
    return {"status": "committed" if found else "unknown"}


@router.post("/appointments/{appointment_id}/refunds/recovery")
def recover_refund(
    appointment_id: UUID, payload: RefundCreate,
    access: Annotated[WorkspaceAccess, Depends(require_section_access("administration"))],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
) -> dict[str, str]:
    found = _receipt(db, access.workspace.id, appointment_id, idempotency_key, payload)
    return {"status": "committed" if found else "unknown"}


@router.get("/appointments/{appointment_id}", response_model=AppointmentPaymentSummaryRead)
def appointment_payment_summary(
    appointment_id: UUID,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
) -> AppointmentPaymentSummaryRead:
    try:
        return get_appointment_payment_summary(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            can_refund=_can_refund_appointment(access),
            include_review=True,
        )
    except PaymentOperationNotFound as exc:
        raise _not_found(str(exc)) from exc


@router.post(
    "/appointments/{appointment_id}/payments",
    response_model=AppointmentPaymentSummaryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_payment(
    appointment_id: UUID,
    payload: PaymentCreate,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
) -> AppointmentPaymentSummaryRead:
    try:
        record_payment(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            amount_minor=payload.amount_minor,
            payment_method=payload.payment_method,
            discount_minor=payload.discount_minor,
            external_reference=payload.external_reference,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
    except PaymentOperationNotFound as exc:
        db.rollback()
        raise _not_found(str(exc)) from exc
    except PaymentOperationError as exc:
        db.rollback()
        raise _conflict(str(exc)) from exc
    except DBAPIError as exc:
        db.rollback()
        vault_conflict = _vault_refund_conflict(exc)
        if vault_conflict is not None:
            raise vault_conflict from exc
        raise

    return get_appointment_payment_summary(
        db,
        workspace_id=access.workspace.id,
        appointment_id=appointment_id,
        can_refund=_can_refund_appointment(access),
    )


@router.post(
    "/appointments/{appointment_id}/checkout",
    response_model=AppointmentPaymentSummaryRead,
)
def checkout_appointment_payment(
    appointment_id: UUID,
    payload: AppointmentCheckoutCreate,
    access: Annotated[WorkspaceAccess, Depends(require_section_access("clinic_operations"))],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
    financial_review: Annotated[str | None, Header(alias="Financial-Review", max_length=64)] = None,
) -> AppointmentPaymentSummaryRead:
    try:
        if financial_review is not None and _check_review(
            db, access.workspace.id, appointment_id, financial_review, idempotency_key, payload,
        ):
            return get_appointment_payment_summary(db, workspace_id=access.workspace.id,
                appointment_id=appointment_id, can_refund=_can_refund_appointment(access))
        checkout_appointment(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            amount_minor=payload.amount_minor,
            payment_method=payload.payment_method,
            discount_minor=payload.discount_minor,
            external_reference=payload.external_reference,
            pulse_mode=payload.pulse_mode,
            pulse_pack_offer_id=payload.pulse_pack_offer_id,
            reviewed_pulse=payload.reviewed_pulse,
            reviewed_at=financial_review,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except PaymentOperationNotFound as exc:
        db.rollback()
        raise _not_found(str(exc)) from exc
    except FinancialReviewStale as exc:
        db.rollback()
        raise _stale_review() from exc
    except AppointmentCheckoutError as exc:
        db.rollback()
        detail = str(exc)
        if detail == "Appointment not found.":
            raise _not_found(detail) from exc
        raise _conflict(detail) from exc
    except Exception:
        # No partial payment, pulse purchase, usage, history or appointment
        # status survives a failed flush/commit.
        db.rollback()
        raise

    return get_appointment_payment_summary(
        db,
        workspace_id=access.workspace.id,
        appointment_id=appointment_id,
        can_refund=_can_refund_appointment(access),
    )


@router.put(
    "/appointments/{appointment_id}/discount",
    response_model=AppointmentPaymentSummaryRead,
)
def update_appointment_discount(
    appointment_id: UUID,
    payload: AppointmentDiscountUpdate,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
) -> AppointmentPaymentSummaryRead:
    try:
        set_appointment_discount(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            discount_minor=payload.discount_minor,
            created_by_user_id=access.user.id,
        )
        db.commit()
    except PaymentOperationNotFound as exc:
        db.rollback()
        raise _not_found(str(exc)) from exc
    except PaymentOperationError as exc:
        db.rollback()
        raise _conflict(str(exc)) from exc
    return get_appointment_payment_summary(
        db,
        workspace_id=access.workspace.id,
        appointment_id=appointment_id,
        can_refund=_can_refund_appointment(access),
    )


@router.post(
    "/appointments/{appointment_id}/refunds",
    response_model=AppointmentPaymentSummaryRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_section_access("administration"))],
)
def create_refund(
    appointment_id: UUID,
    payload: RefundCreate,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
    financial_review: Annotated[str | None, Header(alias="Financial-Review", max_length=64)] = None,
) -> AppointmentPaymentSummaryRead:
    try:
        if financial_review is not None and _check_review(
            db, access.workspace.id, appointment_id, financial_review, idempotency_key, payload,
        ):
            return get_appointment_payment_summary(db, workspace_id=access.workspace.id,
                appointment_id=appointment_id, can_refund=_can_refund_appointment(access))
        record_refund(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            payment_transaction_id=payload.payment_transaction_id,
            amount_minor=payload.amount_minor,
            reason=payload.reason,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except PaymentOperationNotFound as exc:
        db.rollback()
        raise _not_found(str(exc)) from exc
    except PaymentOperationError as exc:
        db.rollback()
        raise _conflict(str(exc)) from exc
    except DBAPIError as exc:
        db.rollback()
        vault_conflict = _vault_refund_conflict(exc)
        if vault_conflict is not None:
            raise vault_conflict from exc
        raise

    return get_appointment_payment_summary(
        db,
        workspace_id=access.workspace.id,
        appointment_id=appointment_id,
        can_refund=_can_refund_appointment(access),
    )
