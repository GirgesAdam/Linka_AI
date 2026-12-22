from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.security import WorkspaceAccess, get_workspace_access
from app.database.session import get_db
from app.integrations.clinic.authority import (
    ClinicIntegrationAuthorityError,
    require_tia_workspace_domain_write,
)
from app.models.appointment_additional_service import AppointmentAdditionalService
from app.models.patient_package import PatientPackage
from app.schemas.patient_packages import PatientPackageRead
from app.services.appointment_commerce import (
    AppointmentCommerceError,
    AppointmentCommerceNotFound,
    add_additional_service,
    link_existing_package_to_additional_service,
    link_existing_package_to_appointment,
    list_additional_services,
    list_linkable_packages,
    purchase_package_for_additional_service,
    purchase_package_for_appointment,
    remove_additional_service,
)
from app.services.patient_packages import package_read

router = APIRouter()


class AdditionalServiceCreate(BaseModel):
    service_id: UUID
    laser_device_key: str | None = Field(default=None, min_length=1, max_length=40)
    pulse_mode: Literal["none", "use_balance", "purchase_pack", "overage"] = "none"
    pulses_used: int | None = Field(default=None, gt=0, le=10_000_000)
    pulse_pack_offer_id: UUID | None = None
    patient_package_id: UUID | None = None
    package_offer_id: UUID | None = None

    @model_validator(mode="after")
    def validate_pulse_billing(self) -> AdditionalServiceCreate:
        if self.patient_package_id is not None and self.package_offer_id is not None:
            raise ValueError("Choose an existing package or a new package offer, not both.")
        if self.package_offer_id is not None and (
            self.pulse_mode != "none"
            or self.pulses_used is not None
            or self.pulse_pack_offer_id is not None
        ):
            raise ValueError("A new package offer cannot be combined with pulse billing.")
        if self.patient_package_id is not None:
            if (
                self.pulse_mode != "none"
                or self.pulses_used is not None
                or self.pulse_pack_offer_id is not None
            ):
                raise ValueError("An existing package cannot be combined with pulse billing.")
        if self.pulse_mode == "none":
            if self.pulse_pack_offer_id is not None:
                raise ValueError("pulse_pack_offer_id requires pulse billing.")
            return self
        if self.pulses_used is None:
            raise ValueError("pulses_used is required when using pulse billing.")
        if self.pulse_mode == "purchase_pack" and self.pulse_pack_offer_id is None:
            raise ValueError("Select a pulse pack for purchase_pack billing.")
        if self.pulse_mode != "purchase_pack" and self.pulse_pack_offer_id is not None:
            raise ValueError("pulse_pack_offer_id is only valid with purchase_pack billing.")
        return self


class AdditionalServiceRead(BaseModel):
    id: UUID
    appointment_id: UUID
    service_id: UUID
    service_name: str
    unit_price_minor: int
    currency: str
    laser_device_key: str | None
    laser_device_name: str | None
    patient_package_id: UUID | None
    billing_context: str
    laser_pulses_used: int | None
    pulse_resolution: str | None
    pulse_resolution_pulse_pack_id: UUID | None
    pulse_overage_unit_price_minor: int | None
    pulse_overage_charge_minor: int

    model_config = ConfigDict(from_attributes=True)


class AppointmentPackagePurchase(BaseModel):
    offer_id: UUID


class ExistingPackageLink(BaseModel):
    patient_package_id: UUID


class ExistingPackageLinkRead(BaseModel):
    appointment_id: UUID
    line_id: UUID | None
    patient_package_id: UUID
    usage_id: UUID
    usage_status: str
    package: PatientPackageRead


class LinkablePackageTarget(BaseModel):
    target: Literal["primary", "additional_service"]
    line_id: UUID | None
    service_id: UUID
    laser_device_key: str | None
    payment_block: str | None
    packages: list[PatientPackageRead]


def _require_local_write(db: Session, workspace_id: UUID) -> None:
    try:
        require_tia_workspace_domain_write(
            db, workspace_id=workspace_id, domain="appointments"
        )
    except ClinicIntegrationAuthorityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc


def _raise(exc: Exception) -> None:
    code = (
        status.HTTP_404_NOT_FOUND
        if isinstance(exc, AppointmentCommerceNotFound)
        else status.HTTP_409_CONFLICT
    )
    raise HTTPException(status_code=code, detail=str(exc)) from exc


@router.get(
    "/appointments/{appointment_id}/additional-services",
    response_model=list[AdditionalServiceRead],
)
def get_additional_services(
    appointment_id: UUID,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
) -> list[AppointmentAdditionalService]:
    try:
        return list_additional_services(
            db, workspace_id=access.workspace.id, appointment_id=appointment_id
        )
    except AppointmentCommerceError as exc:
        _raise(exc)


@router.post(
    "/appointments/{appointment_id}/additional-services",
    response_model=AdditionalServiceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_additional_service(
    appointment_id: UUID,
    payload: AdditionalServiceCreate,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> AppointmentAdditionalService:
    _require_local_write(db, access.workspace.id)
    try:
        line = add_additional_service(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            service_id=payload.service_id,
            created_by_user_id=access.user.id,
            laser_device_key=payload.laser_device_key,
            pulse_mode=payload.pulse_mode,
            pulses_used=payload.pulses_used,
            pulse_pack_offer_id=payload.pulse_pack_offer_id,
            patient_package_id=payload.patient_package_id,
            package_offer_id=payload.package_offer_id,
            idempotency_key=idempotency_key,
        )
        db.commit()
        db.refresh(line)
        return line
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)


@router.delete(
    "/appointments/{appointment_id}/additional-services/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_additional_service(
    appointment_id: UUID,
    line_id: UUID,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _require_local_write(db, access.workspace.id)
    try:
        remove_additional_service(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            line_id=line_id,
            changed_by_user_id=access.user.id,
        )
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)


@router.post(
    "/appointments/{appointment_id}/package-offer",
    response_model=PatientPackageRead,
    status_code=status.HTTP_201_CREATED,
)
def buy_package_from_appointment(
    appointment_id: UUID,
    payload: AppointmentPackagePurchase,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> PatientPackageRead:
    _require_local_write(db, access.workspace.id)
    try:
        package = purchase_package_for_appointment(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            offer_id=payload.offer_id,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
        db.refresh(package)
        return package_read(db, package, include_financials=True)
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)


@router.post(
    "/appointments/{appointment_id}/additional-services/{line_id}/package-offer",
    response_model=PatientPackageRead,
    status_code=status.HTTP_201_CREATED,
)
def buy_package_for_additional_service(
    appointment_id: UUID,
    line_id: UUID,
    payload: AppointmentPackagePurchase,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> PatientPackageRead:
    _require_local_write(db, access.workspace.id)
    try:
        package = purchase_package_for_additional_service(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            line_id=line_id,
            offer_id=payload.offer_id,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
        db.refresh(package)
        return package_read(db, package, include_financials=True)
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)


@router.get(
    "/appointments/{appointment_id}/linkable-packages",
    response_model=list[LinkablePackageTarget],
)
def get_linkable_packages(
    appointment_id: UUID,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
) -> list[LinkablePackageTarget]:
    try:
        targets = list_linkable_packages(
            db, workspace_id=access.workspace.id, appointment_id=appointment_id
        )
        return [
            LinkablePackageTarget(
                target=item["target"],
                line_id=item["line_id"],
                service_id=item["service_id"],
                laser_device_key=item["laser_device_key"],
                payment_block=item["payment_block"],
                packages=[package_read(db, package) for package in item["packages"]],
            )
            for item in targets
        ]
    except AppointmentCommerceError as exc:
        _raise(exc)


@router.post(
    "/appointments/{appointment_id}/existing-package",
    response_model=ExistingPackageLinkRead,
)
def link_existing_package_to_primary_service(
    appointment_id: UUID,
    payload: ExistingPackageLink,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> ExistingPackageLinkRead:
    _require_local_write(db, access.workspace.id)
    try:
        appointment, usage = link_existing_package_to_appointment(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            patient_package_id=payload.patient_package_id,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)
    package = _committed_package(db, access.workspace.id, usage.patient_package_id)
    return ExistingPackageLinkRead(
        appointment_id=appointment.id,
        line_id=None,
        patient_package_id=usage.patient_package_id,
        usage_id=usage.id,
        usage_status=usage.status,
        package=package_read(db, package),
    )


@router.post(
    "/appointments/{appointment_id}/additional-services/{line_id}/existing-package",
    response_model=ExistingPackageLinkRead,
)
def link_existing_package_to_additional_line(
    appointment_id: UUID,
    line_id: UUID,
    payload: ExistingPackageLink,
    access: Annotated[WorkspaceAccess, Depends(get_workspace_access)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128)
    ] = None,
) -> ExistingPackageLinkRead:
    _require_local_write(db, access.workspace.id)
    try:
        line, usage = link_existing_package_to_additional_service(
            db,
            workspace_id=access.workspace.id,
            appointment_id=appointment_id,
            line_id=line_id,
            patient_package_id=payload.patient_package_id,
            created_by_user_id=access.user.id,
            idempotency_key=idempotency_key,
        )
        db.commit()
    except AppointmentCommerceError as exc:
        db.rollback()
        _raise(exc)
    package = _committed_package(db, access.workspace.id, usage.patient_package_id)
    return ExistingPackageLinkRead(
        appointment_id=line.appointment_id,
        line_id=line.id,
        patient_package_id=usage.patient_package_id,
        usage_id=usage.id,
        usage_status=usage.status,
        package=package_read(db, package),
    )


def _committed_package(db: Session, workspace_id: UUID, package_id: UUID) -> PatientPackage:
    package = db.scalar(
        select(PatientPackage).where(
            PatientPackage.workspace_id == workspace_id,
            PatientPackage.id == package_id,
        )
    )
    if package is None:  # pragma: no cover - FK guarantees existence
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Package not found.")
    return package
