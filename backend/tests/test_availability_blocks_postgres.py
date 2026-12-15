from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

import app.api.routes.booking as booking_routes
from app.api.dependencies.security import WorkspaceAccess, get_workspace_reader
from app.database.base import Base
from app.database.session import SessionLocal, engine
from app.models.appointment import Appointment
from app.models.availability_block import AvailabilityBlock
from app.models.availability_block_service import AvailabilityBlockService
from app.models.availability_block_target import AvailabilityBlockTarget
from app.models.booking_settings import BookingSettings
from app.models.branch import Branch
from app.models.clinic_integration import ClinicIntegration
from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice
from app.models.doctor import Doctor
from app.models.doctor_branch import DoctorBranch
from app.models.doctor_laser_weekday_exclusion import DoctorLaserWeekdayExclusion
from app.models.doctor_service import DoctorService
from app.models.patient import Patient
from app.models.service import Service
from app.models.staff import Staff
from app.models.user import User
from app.models.working_hours import BranchWorkingHour, DoctorWorkingHour
from app.models.workspace import Workspace
from app.models.workspace_member import WorkspaceMember
from app.schemas.booking import (
    AppointmentCreate,
    AppointmentReschedule,
    AvailabilityBlockCreate,
    QuickAppointmentCreate,
)
from app.services.availability_windows import find_availability_v3
from app.services.booking import calculate_availability


@dataclass(frozen=True)
class BlockFixture:
    workspace_id: UUID
    user_id: UUID
    membership_id: UUID
    branch_a_id: UUID
    branch_b_id: UUID
    other_branch_id: UUID
    other_block_id: UUID
    service_id: UUID
    other_service_id: UUID
    slimming_service_id: UUID
    laser_service_id: UUID
    device_a_key: str
    device_b_key: str
    doctor_id: UUID
    patient_id: UUID
    booking_date: date


def _require_postgres() -> None:
    if engine.dialect.name != "postgresql":
        pytest.fail("Availability-block behavior tests require PostgreSQL.")
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        if os.getenv("CI"):
            raise
        pytest.skip("PostgreSQL test service is not available locally.")


@pytest.fixture
def block_fixture() -> BlockFixture:
    _require_postgres()
    suffix = uuid4().hex
    booking_date = datetime.now(UTC).date() + timedelta(days=2)
    weekday = booking_date.weekday()
    with SessionLocal() as db:
        user = User(email=f"availability-member-{suffix}@example.test", auth_user_id=uuid4())
        workspace = Workspace(
            name="Availability Clinic",
            slug=f"availability-{suffix}",
            timezone="UTC",
            is_active=True,
        )
        other_workspace = Workspace(
            name="Other Clinic", slug=f"availability-other-{suffix}", timezone="UTC", is_active=True
        )
        db.add_all([user, workspace, other_workspace])
        db.flush()
        membership = WorkspaceMember(
            workspace_id=workspace.id, user_id=user.id, role="member", is_active=True
        )
        branch_a = Branch(
            workspace_id=workspace.id, name="Branch A", code=f"a-{suffix}", timezone="UTC"
        )
        branch_b = Branch(
            workspace_id=workspace.id, name="Branch B", code=f"b-{suffix}", timezone="UTC"
        )
        other_branch = Branch(
            workspace_id=other_workspace.id,
            name="Other Branch",
            code=f"other-{suffix}",
            timezone="UTC",
        )
        service = Service(
            workspace_id=workspace.id,
            name="Availability Service",
            slug=f"availability-service-{suffix}",
            category="dermatology",
            operational_category="dermatology",
            duration_minutes=60,
            price_minor=100_000,
            currency="EGP",
        )
        other_service = Service(
            workspace_id=workspace.id,
            name="Other Service",
            slug=f"other-service-{suffix}",
            category="dermatology",
            operational_category="dermatology",
            duration_minutes=30,
            price_minor=80_000,
            currency="EGP",
        )
        slimming_service = Service(
            workspace_id=workspace.id,
            name="Slimming Service",
            slug=f"slimming-service-{suffix}",
            category="slimming",
            operational_category="slimming",
            duration_minutes=30,
            price_minor=90_000,
            currency="EGP",
        )
        laser_service = Service(
            workspace_id=workspace.id,
            name="Laser Service",
            slug=f"laser-service-{suffix}",
            category="laser",
            operational_category="laser",
            duration_minutes=60,
            price_minor=120_000,
            currency="EGP",
            requires_laser_device=True,
        )
        device_a = ClinicLaserDevice(
            workspace_id=workspace.id, device_key=f"device-a-{suffix[:8]}", name="Device A"
        )
        device_b = ClinicLaserDevice(
            workspace_id=workspace.id, device_key=f"device-b-{suffix[:8]}", name="Device B"
        )
        staff = Staff(
            workspace_id=workspace.id,
            first_name="Member",
            last_name="Doctor",
            email=f"doctor-{suffix}@example.test",
        )
        patient = Patient(
            workspace_id=workspace.id,
            first_name="Availability",
            last_name="Patient",
            phone=f"+2010{suffix[:8]}",
            phone_normalized=f"2010{suffix[:8]}",
            source="other",
            status="active",
        )
        db.add_all(
            [
                membership,
                branch_a,
                branch_b,
                other_branch,
                service,
                other_service,
                slimming_service,
                laser_service,
                device_a,
                device_b,
                staff,
                patient,
            ]
        )
        db.flush()
        doctor = Doctor(
            workspace_id=workspace.id,
            staff_id=staff.id,
            specialization="Dermatology",
            booking_enabled=True,
        )
        db.add(doctor)
        db.flush()
        db.add_all(
            [
                DoctorBranch(
                    workspace_id=workspace.id,
                    doctor_id=doctor.id,
                    branch_id=branch_a.id,
                    is_primary=True,
                ),
                DoctorBranch(
                    workspace_id=workspace.id,
                    doctor_id=doctor.id,
                    branch_id=branch_b.id,
                    is_primary=False,
                ),
                DoctorService(
                    workspace_id=workspace.id, doctor_id=doctor.id, service_id=service.id
                ),
                DoctorService(
                    workspace_id=workspace.id, doctor_id=doctor.id, service_id=other_service.id
                ),
                DoctorService(
                    workspace_id=workspace.id, doctor_id=doctor.id, service_id=slimming_service.id
                ),
                DoctorService(
                    workspace_id=workspace.id, doctor_id=doctor.id, service_id=laser_service.id
                ),
                ServiceDevicePrice(
                    workspace_id=workspace.id,
                    service_id=laser_service.id,
                    device_key=device_a.device_key,
                    device_name=device_a.name,
                    price_minor=120_000,
                    duration_minutes=60,
                    currency="EGP",
                ),
                ServiceDevicePrice(
                    workspace_id=workspace.id,
                    service_id=laser_service.id,
                    device_key=device_b.device_key,
                    device_name=device_b.name,
                    price_minor=125_000,
                    duration_minutes=60,
                    currency="EGP",
                ),
                BranchWorkingHour(
                    workspace_id=workspace.id,
                    branch_id=branch_a.id,
                    weekday=weekday,
                    start_time=time(9),
                    end_time=time(18),
                ),
                BranchWorkingHour(
                    workspace_id=workspace.id,
                    branch_id=branch_b.id,
                    weekday=weekday,
                    start_time=time(9),
                    end_time=time(18),
                ),
                DoctorWorkingHour(
                    workspace_id=workspace.id,
                    doctor_id=doctor.id,
                    branch_id=branch_a.id,
                    weekday=weekday,
                    start_time=time(9),
                    end_time=time(18),
                ),
                DoctorWorkingHour(
                    workspace_id=workspace.id,
                    doctor_id=doctor.id,
                    branch_id=branch_b.id,
                    weekday=weekday,
                    start_time=time(9),
                    end_time=time(18),
                ),
                BookingSettings(
                    workspace_id=workspace.id,
                    slot_interval_minutes=30,
                    minimum_notice_minutes=0,
                    booking_horizon_days=90,
                    cancellation_notice_minutes=60,
                    allow_same_day_booking=True,
                    require_confirmation=False,
                ),
                ClinicIntegration(
                    workspace_id=workspace.id,
                    mode="tia_native",
                    adapter_key="tia_database",
                    status="active",
                    config_json={},
                ),
            ]
        )
        other_block = AvailabilityBlock(
            workspace_id=other_workspace.id,
            branch_id=other_branch.id,
            start_at=datetime.combine(booking_date, time(12), tzinfo=UTC),
            end_at=datetime.combine(booking_date, time(13), tzinfo=UTC),
            reason="other workspace",
        )
        db.add(other_block)
        db.commit()
        return BlockFixture(
            workspace_id=workspace.id,
            user_id=user.id,
            membership_id=membership.id,
            branch_a_id=branch_a.id,
            branch_b_id=branch_b.id,
            other_branch_id=other_branch.id,
            other_block_id=other_block.id,
            service_id=service.id,
            other_service_id=other_service.id,
            slimming_service_id=slimming_service.id,
            laser_service_id=laser_service.id,
            device_a_key=device_a.device_key,
            device_b_key=device_b.device_key,
            doctor_id=doctor.id,
            patient_id=patient.id,
            booking_date=booking_date,
        )


def _access(db, fixture: BlockFixture) -> WorkspaceAccess:
    return WorkspaceAccess(
        user=db.get(User, fixture.user_id),
        workspace=db.get(Workspace, fixture.workspace_id),
        membership=db.get(WorkspaceMember, fixture.membership_id),
    )


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=UTC)


def _starts(
    db,
    fixture: BlockFixture,
    branch_id: UUID,
    service_id: UUID | None = None,
    laser_device_key: str | None = None,
) -> set[datetime]:
    result = booking_routes.get_availability(
        branch_id=branch_id,
        service_id=service_id or fixture.service_id,
        booking_date=fixture.booking_date,
        access=_access(db, fixture),
        db=db,
        doctor_id=fixture.doctor_id,
        laser_device_key=laser_device_key,
        allow_immediate=True,
    )
    return {slot.start_at for slot in result.slots}


def _create_standard(
    db, fixture: BlockFixture, hour: int, minute: int = 0, service_id: UUID | None = None
) -> Appointment:
    return booking_routes.create_appointment(
        payload=AppointmentCreate(
            patient_id=fixture.patient_id,
            branch_id=fixture.branch_a_id,
            doctor_id=fixture.doctor_id,
            service_id=service_id or fixture.service_id,
            start_at=_at(fixture.booking_date, hour, minute),
            source="staff",
        ),
        access=_access(db, fixture),
        db=db,
        idempotency_key=None,
    )


def _create_block(db, fixture: BlockFixture, start_hour: int, end_hour: int):
    return booking_routes.create_availability_block(
        payload=AvailabilityBlockCreate(
            branch_id=fixture.branch_a_id,
            date=fixture.booking_date,
            start_time=time(start_hour),
            end_time=time(end_hour),
            reason="focused behavior test",
        ),
        access=_access(db, fixture),
        db=db,
    )


def test_member_appointment_role_can_create_and_reopen_blocks_but_not_cross_workspace(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        assert access.membership.role == "member"
        assert get_workspace_reader(access) is access

        appointment = _create_standard(db, block_fixture, 10)
        assert appointment.workspace_id == block_fixture.workspace_id

        block = _create_block(db, block_fixture, 12, 13)
        assert block.workspace_id == block_fixture.workspace_id
        booking_routes.delete_availability_block(block_id=block.id, access=access, db=db)
        assert db.get(AvailabilityBlock, block.id) is None

        with pytest.raises(HTTPException) as foreign_create:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.other_branch_id,
                    date=block_fixture.booking_date,
                    start_time=time(14),
                    end_time=time(15),
                ),
                access=access,
                db=db,
            )
        assert foreign_create.value.status_code == 404

        with pytest.raises(HTTPException) as foreign_delete:
            booking_routes.delete_availability_block(
                block_id=block_fixture.other_block_id, access=access, db=db
            )
        assert foreign_delete.value.status_code == 404


def test_block_removes_availability_reopen_restores_it_and_other_branch_is_unaffected(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        target = _at(block_fixture.booking_date, 14)
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id)
        assert target in _starts(db, block_fixture, block_fixture.branch_b_id)

        block = _create_block(db, block_fixture, 14, 15)
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id)
        assert target not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )
        assert target in _starts(db, block_fixture, block_fixture.branch_b_id)

        booking_routes.delete_availability_block(
            block_id=block.id, access=_access(db, block_fixture), db=db
        )
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id)


def test_standard_and_reschedule_reject_block_but_quick_booking_ignores_it(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        target = _at(block_fixture.booking_date, 14)
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id)
        current = _create_standard(db, block_fixture, 10)
        _create_block(db, block_fixture, 14, 15)

        with pytest.raises(HTTPException) as standard_error:
            _create_standard(db, block_fixture, 14)
        assert standard_error.value.status_code == 409
        assert "no longer available" in str(standard_error.value.detail)

        quick = booking_routes.create_quick_appointment(
            payload=QuickAppointmentCreate(
                patient_id=block_fixture.patient_id,
                branch_id=block_fixture.branch_a_id,
                doctor_id=block_fixture.doctor_id,
                service_id=block_fixture.service_id,
                start_at=target,
            ),
            access=_access(db, block_fixture),
            db=db,
            idempotency_key=None,
        )
        assert quick.is_quick_booking is True

        with pytest.raises(HTTPException) as reschedule_error:
            booking_routes.reschedule_appointment(
                appointment_id=current.id,
                payload=AppointmentReschedule(start_at=target),
                access=_access(db, block_fixture),
                db=db,
                idempotency_key=None,
            )
        assert reschedule_error.value.status_code == 409
        assert "no longer available" in str(reschedule_error.value.detail)


def test_existing_appointment_inside_new_block_is_unchanged(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        appointment = _create_standard(db, block_fixture, 11)
        original = (appointment.id, appointment.start_at, appointment.end_at, appointment.status)
        block = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(10, 30),
                end_time=time(11, 30),
                reason="clinic meeting",
            ),
            access=_access(db, block_fixture),
            db=db,
        )
        assert block.overlapping_appointments == 1
        db.refresh(appointment)
        assert (
            appointment.id,
            appointment.start_at,
            appointment.end_at,
            appointment.status,
        ) == original


def test_selected_service_scope_filters_canonical_availability_and_partial_overlap(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        block = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(15),
                scope="selected_services",
                service_ids=[block_fixture.service_id],
            ),
            access=access,
            db=db,
        )
        assert block.scope == "selected_services"
        assert block.service_ids == [block_fixture.service_id]
        assert _at(block_fixture.booking_date, 14) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )
        assert _at(block_fixture.booking_date, 14) in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )
        # 60-minute service starting 13:30 overlaps the 14:00 block.
        assert _at(block_fixture.booking_date, 13, 30) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )


def test_selected_block_quick_booking_ignores_block(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(15),
                end_time=time(16),
                scope="selected_services",
                service_ids=[block_fixture.service_id],
            ),
            access=access,
            db=db,
        )
        quick = booking_routes.create_quick_appointment(
            payload=QuickAppointmentCreate(
                patient_id=block_fixture.patient_id,
                branch_id=block_fixture.branch_a_id,
                doctor_id=block_fixture.doctor_id,
                service_id=block_fixture.service_id,
                start_at=_at(block_fixture.booking_date, 15),
            ),
            access=access,
            db=db,
            idempotency_key=None,
        )
        assert quick.is_quick_booking is True


def test_block_time_rules_and_empty_selected_scope(block_fixture: BlockFixture) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        AvailabilityBlockCreate(
            branch_id=block_fixture.branch_a_id,
            date=block_fixture.booking_date,
            start_time=time(10, 17),
            end_time=time(11),
            scope="all_services",
        )
    with pytest.raises(ValidationError):
        AvailabilityBlockCreate(
            branch_id=block_fixture.branch_a_id,
            date=block_fixture.booking_date,
            start_time=time(10),
            end_time=time(11),
            scope="selected_services",
            service_ids=[],
        )
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as past:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=date.today() - timedelta(days=1),
                    start_time=time(10),
                    end_time=time(11),
                ),
                access=_access(db, block_fixture),
                db=db,
            )
        assert past.value.status_code == 422


def test_block_less_than_one_hour_from_now_is_accepted(
    block_fixture: BlockFixture, monkeypatch
) -> None:
    frozen_now = datetime.combine(block_fixture.booking_date, time(10, 42), tzinfo=UTC)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen_now if tz is not None else frozen_now.replace(tzinfo=None)

    monkeypatch.setattr(booking_routes, "datetime", FrozenDateTime)
    with SessionLocal() as db:
        result = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(11),
                end_time=time(11, 30),
            ),
            access=_access(db, block_fixture),
            db=db,
        )
        assert result.start_at == _at(block_fixture.booking_date, 11)
        assert result.start_at - frozen_now == timedelta(minutes=18)


def test_legacy_default_scope_is_all_services_and_overlap_count_is_scope_aware(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        legacy = AvailabilityBlock(
            workspace_id=block_fixture.workspace_id,
            branch_id=block_fixture.branch_a_id,
            start_at=_at(block_fixture.booking_date, 16),
            end_at=_at(block_fixture.booking_date, 17),
        )
        db.add(legacy)
        db.commit()
        db.refresh(legacy)
        assert legacy.scope == "all_services"
        assert _at(block_fixture.booking_date, 16) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )

        _create_standard(db, block_fixture, 12, service_id=block_fixture.other_service_id)
        selected = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(12),
                end_time=time(13),
                scope="selected_services",
                service_ids=[block_fixture.service_id],
            ),
            access=_access(db, block_fixture),
            db=db,
        )
        assert selected.overlapping_appointments == 0


def test_selected_service_must_belong_to_workspace(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        foreign_service = Service(
            workspace_id=db.get(Branch, block_fixture.other_branch_id).workspace_id,
            name="Foreign Service",
            slug=f"foreign-{uuid4().hex}",
            category="dermatology",
            duration_minutes=30,
            price_minor=10_000,
            currency="EGP",
        )
        db.add(foreign_service)
        db.commit()
        with pytest.raises(HTTPException) as error:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=block_fixture.booking_date,
                    start_time=time(13),
                    end_time=time(13, 30),
                    scope="selected_services",
                    service_ids=[foreign_service.id],
                ),
                access=_access(db, block_fixture),
                db=db,
            )
        assert error.value.status_code == 422


def test_exact_duplicate_is_rejected_but_overlapping_service_scopes_are_allowed(
    block_fixture: BlockFixture,
) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        first = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(16),
                scope="selected_services",
                service_ids=[block_fixture.service_id],
            ),
            access=access,
            db=db,
        )
        assert first.service_ids == [block_fixture.service_id]
        with pytest.raises(HTTPException) as duplicate:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=block_fixture.booking_date,
                    start_time=time(14),
                    end_time=time(16),
                    scope="selected_services",
                    service_ids=[block_fixture.service_id],
                ),
                access=access,
                db=db,
            )
        assert duplicate.value.status_code == 409

        second = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(15),
                end_time=time(17),
                scope="selected_services",
                service_ids=[block_fixture.other_service_id],
            ),
            access=access,
            db=db,
        )
        assert second.service_ids == [block_fixture.other_service_id]
        assert _at(block_fixture.booking_date, 14) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )
        assert _at(block_fixture.booking_date, 16) in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )
        assert _at(block_fixture.booking_date, 14) in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )
        assert _at(block_fixture.booking_date, 15) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )

        booking_routes.delete_availability_block(
            block_id=first.id, access=access, db=db
        )
        assert _at(block_fixture.booking_date, 15) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )
        assert _at(block_fixture.booking_date, 14) in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )

        all_services = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(18),
                scope="all_services",
            ),
            access=access,
            db=db,
        )
        assert all_services.scope == "all_services"
        assert _at(block_fixture.booking_date, 15) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id
        )
        assert _at(block_fixture.booking_date, 15) not in _starts(
            db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id
        )



def test_resource_scope_dermatology_and_slimming_are_independent(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        target = _at(block_fixture.booking_date, 14)
        derm = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(15),
                scope="selected_resources",
                target_keys=["dermatology"],
            ),
            access=access,
            db=db,
        )
        assert derm.target_keys == ["dermatology"]
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id)
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.other_service_id)
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.slimming_service_id)
        booking_routes.delete_availability_block(block_id=derm.id, access=access, db=db)

        slimming = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(15),
                scope="selected_resources",
                target_keys=["slimming"],
            ),
            access=access,
            db=db,
        )
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.slimming_service_id)
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id)
        booking_routes.delete_availability_block(block_id=slimming.id, access=access, db=db)


def test_resource_scope_laser_device_is_device_specific(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        target = _at(block_fixture.booking_date, 14)
        block = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(15),
                scope="selected_resources",
                target_keys=[f"device:{block_fixture.device_a_key}"],
            ),
            access=access,
            db=db,
        )
        assert target not in _starts(
            db,
            block_fixture,
            block_fixture.branch_a_id,
            block_fixture.laser_service_id,
            block_fixture.device_a_key,
        )
        assert target in _starts(
            db,
            block_fixture,
            block_fixture.branch_a_id,
            block_fixture.laser_service_id,
            block_fixture.device_b_key,
        )
        booking_routes.delete_availability_block(block_id=block.id, access=access, db=db)


def test_resource_scope_multiple_targets_form_union(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        target = _at(block_fixture.booking_date, 15)
        block = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(15),
                end_time=time(16),
                scope="selected_resources",
                target_keys=[f"device:{block_fixture.device_a_key}", "slimming"],
            ),
            access=access,
            db=db,
        )
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.slimming_service_id)
        assert target not in _starts(
            db,
            block_fixture,
            block_fixture.branch_a_id,
            block_fixture.laser_service_id,
            block_fixture.device_a_key,
        )
        assert target in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id)
        booking_routes.delete_availability_block(block_id=block.id, access=access, db=db)


def test_resource_scope_rejects_quick_random_and_inactive_device_targets(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        inactive = ClinicLaserDevice(
            workspace_id=block_fixture.workspace_id,
            device_key=f"inactive-{uuid4().hex[:8]}",
            name="Inactive Device",
            is_active=False,
        )
        db.add(inactive)
        db.commit()
        access = _access(db, block_fixture)
        for target_key in ("quick", "random-value", "device:nonexistent", f"device:{inactive.device_key}"):
            with pytest.raises(HTTPException) as error:
                booking_routes.create_availability_block(
                    payload=AvailabilityBlockCreate(
                        branch_id=block_fixture.branch_a_id,
                        date=block_fixture.booking_date,
                        start_time=time(13),
                        end_time=time(13, 30),
                        scope="selected_resources",
                        target_keys=[target_key],
                    ),
                    access=access,
                    db=db,
                )
            assert error.value.status_code == 422


def test_reopening_one_overlapping_block_keeps_other_active(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        access = _access(db, block_fixture)
        target = _at(block_fixture.booking_date, 14, 30)
        first = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14),
                end_time=time(15),
                scope="selected_resources",
                target_keys=["dermatology"],
            ), access=access, db=db,
        )
        second = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(14, 30),
                end_time=time(15, 30),
                scope="selected_resources",
                target_keys=["dermatology"],
            ), access=access, db=db,
        )
        booking_routes.delete_availability_block(block_id=first.id, access=access, db=db)
        assert db.get(AvailabilityBlock, second.id) is not None
        assert target not in _starts(db, block_fixture, block_fixture.branch_a_id, block_fixture.service_id)


def test_block_must_fit_inside_one_branch_working_interval(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        db.query(BranchWorkingHour).filter(
            BranchWorkingHour.workspace_id == block_fixture.workspace_id,
            BranchWorkingHour.branch_id == block_fixture.branch_a_id,
            BranchWorkingHour.weekday == block_fixture.booking_date.weekday(),
        ).delete(synchronize_session=False)
        db.add_all([
            BranchWorkingHour(
                workspace_id=block_fixture.workspace_id,
                branch_id=block_fixture.branch_a_id,
                weekday=block_fixture.booking_date.weekday(),
                start_time=time(10),
                end_time=time(14),
            ),
            BranchWorkingHour(
                workspace_id=block_fixture.workspace_id,
                branch_id=block_fixture.branch_a_id,
                weekday=block_fixture.booking_date.weekday(),
                start_time=time(17),
                end_time=time(22),
            ),
        ])
        db.commit()
        access = _access(db, block_fixture)
        with pytest.raises(HTTPException) as outside:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=block_fixture.booking_date,
                    start_time=time(9),
                    end_time=time(10),
                ), access=access, db=db,
            )
        assert outside.value.status_code == 422
        with pytest.raises(HTTPException) as gap:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=block_fixture.booking_date,
                    start_time=time(13),
                    end_time=time(18),
                ), access=access, db=db,
            )
        assert gap.value.status_code == 422
        valid = booking_routes.create_availability_block(
            payload=AvailabilityBlockCreate(
                branch_id=block_fixture.branch_a_id,
                date=block_fixture.booking_date,
                start_time=time(17),
                end_time=time(18),
            ), access=access, db=db,
        )
        assert valid.start_at == _at(block_fixture.booking_date, 17)



def test_closed_branch_day_rejects_direct_block_creation(block_fixture: BlockFixture) -> None:
    with SessionLocal() as db:
        db.query(BranchWorkingHour).filter(
            BranchWorkingHour.workspace_id == block_fixture.workspace_id,
            BranchWorkingHour.branch_id == block_fixture.branch_a_id,
            BranchWorkingHour.weekday == block_fixture.booking_date.weekday(),
        ).delete(synchronize_session=False)
        db.commit()
        access = _access(db, block_fixture)
        with pytest.raises(HTTPException) as error:
            booking_routes.create_availability_block(
                payload=AvailabilityBlockCreate(
                    branch_id=block_fixture.branch_a_id,
                    date=block_fixture.booking_date,
                    start_time=time(10),
                    end_time=time(11),
                ),
                access=access,
                db=db,
            )
        assert error.value.status_code == 422
        assert "working-hours interval" in str(error.value.detail)


def _all_table_counts(db) -> dict[str, int]:
    """Count every mapped table before/after a read-only adapter call.

    Counts include every tenant and global row, so an accidental write anywhere
    in the synthetic PostgreSQL database is detected.
    """
    return {
        table.name: db.execute(select(func.count()).select_from(table)).scalar_one()
        for table in Base.metadata.tables.values()
    }


def _ensure_branch_and_doctor_hours(
    db, fixture: BlockFixture, branch_id: UUID, days: list[date], start: time, end: time
) -> None:
    for day in days:
        branch_exists = db.scalar(
            select(BranchWorkingHour.id).where(
                BranchWorkingHour.workspace_id == fixture.workspace_id,
                BranchWorkingHour.branch_id == branch_id,
                BranchWorkingHour.weekday == day.weekday(),
                BranchWorkingHour.start_time == start,
                BranchWorkingHour.end_time == end,
            )
        )
        if branch_exists is None:
            db.add(
                BranchWorkingHour(
                    workspace_id=fixture.workspace_id,
                    branch_id=branch_id,
                    weekday=day.weekday(),
                    start_time=start,
                    end_time=end,
                )
            )
        doctor_exists = db.scalar(
            select(DoctorWorkingHour.id).where(
                DoctorWorkingHour.workspace_id == fixture.workspace_id,
                DoctorWorkingHour.doctor_id == fixture.doctor_id,
                DoctorWorkingHour.branch_id == branch_id,
                DoctorWorkingHour.weekday == day.weekday(),
                DoctorWorkingHour.start_time == start,
                DoctorWorkingHour.end_time == end,
            )
        )
        if doctor_exists is None:
            db.add(
                DoctorWorkingHour(
                    workspace_id=fixture.workspace_id,
                    doctor_id=fixture.doctor_id,
                    branch_id=branch_id,
                    weekday=day.weekday(),
                    start_time=start,
                    end_time=end,
                )
            )


def _v3_availability(
    db,
    fixture: BlockFixture,
    *,
    branch_id: UUID | None,
    service_id: UUID,
    requested_date: date | None = None,
    requested_time=None,
    date_range=None,
    doctor_id: UUID | None = None,
    laser_device_key: str | None = None,
    reference_device_key: str | None = None,
    device_ref: str | None = None,
    branch_ref_override: str | None = None,
    service_ref_override: str | None = None,
    doctor_ref_override: str | None = None,
    active_reschedule: bool = False,
    active_reschedule_reference_date: date | None = None,
    active_reschedule_reference_kind: str | None = None,
    now: datetime | None = None,
):
    workspace = db.get(Workspace, fixture.workspace_id)
    branch_refs = {
        fixture.branch_a_id: "branch_fixture_a",
        fixture.branch_b_id: "branch_fixture_b",
    }
    service_refs = {
        fixture.service_id: "service_fixture",
        fixture.other_service_id: "other_service_fixture",
        fixture.slimming_service_id: "slimming_service_fixture",
        fixture.laser_service_id: "laser_service_fixture",
    }
    branch_ref = branch_ref_override or branch_refs.get(branch_id)
    service_ref = service_ref_override or service_refs.get(service_id, "service_fixture")
    return find_availability_v3(
        db,
        workspace,
        service_id=service_id,
        service_ref=service_ref,
        branch_id=branch_id,
        branch_ref=branch_ref,
        branch_ref_by_id=branch_refs,
        service_ref_by_id=service_refs,
        requested_date=requested_date,
        requested_time=requested_time,
        date_range=date_range,
        now=now or datetime.combine(fixture.booking_date - timedelta(days=1), time(8), tzinfo=UTC),
        doctor_id=doctor_id,
        doctor_ref=doctor_ref_override,
        doctor_ref_by_id={fixture.doctor_id: "doctor_fixture"},
        laser_device_key=laser_device_key,
        reference_device_key=reference_device_key,
        device_ref=device_ref,
        device_key_by_ref=({device_ref: laser_device_key} if device_ref and laser_device_key else None),
        active_reschedule=active_reschedule,
        active_reschedule_reference_date=active_reschedule_reference_date,
        active_reschedule_reference_kind=active_reschedule_reference_kind,
    )


def test_LT_01_postgres_branch_hours_resolve_eight_before_exact_slot_check(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        branch = db.get(Branch, block_fixture.branch_a_id)
        doctor_hours = db.scalars(
            select(DoctorWorkingHour).where(
                DoctorWorkingHour.workspace_id == block_fixture.workspace_id,
                DoctorWorkingHour.doctor_id == block_fixture.doctor_id,
                DoctorWorkingHour.branch_id == block_fixture.branch_a_id,
                DoctorWorkingHour.weekday == day.weekday(),
            )
        ).all()
        branch_hours = db.scalars(
            select(BranchWorkingHour).where(
                BranchWorkingHour.workspace_id == block_fixture.workspace_id,
                BranchWorkingHour.branch_id == block_fixture.branch_a_id,
                BranchWorkingHour.weekday == day.weekday(),
            )
        ).all()
        for row in [*doctor_hours, *branch_hours]:
            row.start_time = time(10)
            row.end_time = time(22)
        db.commit()

        before = _all_table_counts(db)
        exact = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time={"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"},
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert exact["outcome"] == "ok"
        assert exact["data"]["resolution"] == {
            "status": "resolved",
            "candidate_times": ["20:00"],
            "resolved_time": "20:00",
        }
        assert exact["data"]["exact_slot_available"] is True
        assert exact["data"]["exact_slot"]["local_start"] == "20:00"
        assert exact["data"]["dynamic_windows"] == []

        # Open both periods, but block the morning slot. The resolver must ask
        # AM/PM before consulting inventory; one free period cannot disambiguate.
        for row in [*doctor_hours, *branch_hours]:
            row.start_time = time(8)
            row.end_time = time(21)
        morning_block = AvailabilityBlock(
            workspace_id=block_fixture.workspace_id,
            branch_id=block_fixture.branch_a_id,
            start_at=_at(day, 8),
            end_at=_at(day, 9),
            scope="selected_services",
            reason="synthetic morning capacity control",
        )
        db.add(morning_block)
        db.flush()
        db.add(
            AvailabilityBlockService(
                workspace_id=block_fixture.workspace_id,
                availability_block_id=morning_block.id,
                service_id=block_fixture.service_id,
            )
        )
        db.commit()
        _tz, remaining = calculate_availability(
            db=db,
            workspace=db.get(Workspace, block_fixture.workspace_id),
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            booking_date=day,
            doctor_id=block_fixture.doctor_id,
            now=datetime.combine(day - timedelta(days=1), time(8), tzinfo=UTC),
            preloaded_branch=branch,
            preloaded_service=db.get(Service, block_fixture.service_id),
        )
        assert all(slot.start_at != _at(day, 8) for slot in remaining)
        assert any(slot.start_at == _at(day, 20) for slot in remaining)
        before = _all_table_counts(db)
        clarified = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time={"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"},
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert clarified["outcome"] == "needs_clarification"
        assert clarified["data"]["resolution"]["status"] == "clarify_period"
        assert clarified["data"]["resolution"]["candidate_times"] == ["08:00", "20:00"]

        # Explicit AM is not silently changed to PM. The result includes this
        # branch/date's hours and does not run a slot lookup.
        for row in [*doctor_hours, *branch_hours]:
            row.start_time = time(10)
            row.end_time = time(22)
        db.commit()
        before = _all_table_counts(db)
        morning = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time={"kind": "exact", "hour": 8, "minute": 0, "period": "am"},
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert morning["outcome"] == "not_available"
        assert morning["data"]["resolution"]["status"] == "outside_hours"
        assert morning["data"]["branch_hours"] == [
            {"start_local": "10:00", "end_local": "22:00"}
        ]

        # An occupied explicit PM slot returns other windows for the same date;
        # it never switches the requested clock to 08:00.
        appointment = Appointment(
            workspace_id=block_fixture.workspace_id,
            patient_id=block_fixture.patient_id,
            branch_id=block_fixture.branch_a_id,
            doctor_id=block_fixture.doctor_id,
            doctor_assignment_known=True,
            is_quick_booking=False,
            service_id=block_fixture.service_id,
            status="confirmed",
            source="staff",
            start_at=_at(day, 20),
            end_at=_at(day, 21),
            busy_start_at=_at(day, 20),
            busy_end_at=_at(day, 21),
            duration_minutes=60,
            price_minor=100_000,
            currency="EGP",
        )
        db.add(appointment)
        db.commit()
        before = _all_table_counts(db)
        busy_pm = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time={"kind": "exact", "hour": 8, "minute": 0, "period": "pm"},
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert busy_pm["outcome"] == "ok"
        assert busy_pm["data"]["resolution"]["resolved_time"] == "20:00"
        assert busy_pm["data"]["exact_slot_available"] is False
        assert busy_pm["data"]["exact_slot"] is None
        assert all(window["start_local"] != "08:00" for window in busy_pm["data"]["dynamic_windows"])


def test_I15_2b_postgres_three_day_windows_are_merged_and_grouped(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        days = [block_fixture.booking_date + timedelta(days=offset) for offset in range(3)]
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, days, time(9), time(18)
        )
        db.commit()
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": days[0].isoformat(),
                "end_date": days[-1].isoformat(),
                "max_days": 3,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        windows = result["data"]["dynamic_windows"]
        assert len({row["local_date"] for row in windows}) == 3
        assert [row["local_date"] for row in windows] == [day.isoformat() for day in days]
        assert all(row["start_local"] == "09:00" and row["end_local"] == "19:00" for row in windows)
        assert all(row["available_slot_count"] > 1 for row in windows)
        assert result["data"]["next_cursor"] is None
        assert "nearest" not in result["data"]


def test_I15_2b_postgres_empty_date_range_returns_explicit_none(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        empty_day = block_fixture.booking_date + timedelta(days=1)
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": empty_day.isoformat(),
                "end_date": empty_day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "not_available"
        assert result["data"]["dynamic_windows"] == []
        assert result["error"]["code"] == "no_availability"
        assert result["customer_visible"]["next_question"] == "Would you like me to widen the date range?"


def test_I15_2c_postgres_service_buffers_and_existing_appointments_remove_slots(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        service = db.get(Service, block_fixture.service_id)
        service.buffer_before_minutes = 30
        service.buffer_after_minutes = 30
        day = block_fixture.booking_date
        appointment = Appointment(
            workspace_id=block_fixture.workspace_id,
            patient_id=block_fixture.patient_id,
            branch_id=block_fixture.branch_a_id,
            doctor_id=block_fixture.doctor_id,
            doctor_assignment_known=True,
            is_quick_booking=False,
            service_id=block_fixture.service_id,
            status="confirmed",
            source="staff",
            start_at=_at(day, 12),
            end_at=_at(day, 13),
            busy_start_at=_at(day, 12),
            busy_end_at=_at(day, 13),
            duration_minutes=60,
            price_minor=100_000,
            currency="EGP",
        )
        db.add(appointment)
        db.commit()
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        windows = result["data"]["dynamic_windows"]
        assert all(
            window["end_local"] <= "11:30" or window["start_local"] >= "13:30"
            for window in windows
        )


def test_I15_2c_postgres_device_resource_block_is_respected(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        device_block = AvailabilityBlock(
            workspace_id=block_fixture.workspace_id,
            branch_id=block_fixture.branch_a_id,
            start_at=_at(day, 13),
            end_at=_at(day, 14),
            scope="selected_resources",
            reason="synthetic device maintenance",
        )
        db.add(device_block)
        db.flush()
        db.add(
            AvailabilityBlockTarget(
                workspace_id=block_fixture.workspace_id,
                availability_block_id=device_block.id,
                target_key=f"device:{block_fixture.device_a_key}",
            )
        )
        db.commit()
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.laser_service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
            laser_device_key=block_fixture.device_a_key,
            device_ref="device_fixture_a",
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        assert all(
            not (window["start_local"] <= "13:00" < window["end_local"])
            for window in result["data"]["dynamic_windows"]
        )


def test_I15_2c_postgres_tenant_isolation_rejects_crossed_branch_service_and_doctor_refs(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        other_workspace_id = db.get(Branch, block_fixture.other_branch_id).workspace_id
        other_service = Service(
            workspace_id=other_workspace_id,
            name="Other tenant service",
            slug=f"other-tenant-service-{uuid4().hex}",
            category="dermatology",
            operational_category="dermatology",
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
        )
        other_staff = Staff(
            workspace_id=other_workspace_id,
            first_name="Other",
            last_name="Doctor",
            email=f"other-doctor-{uuid4().hex}@example.test",
        )
        db.add_all([other_service, other_staff])
        db.flush()
        other_doctor = Doctor(
            workspace_id=other_workspace_id,
            staff_id=other_staff.id,
            specialization="Dermatology",
            booking_enabled=True,
        )
        db.add(other_doctor)
        db.commit()

        before = _all_table_counts(db)
        crossed_branch = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.other_branch_id,
            service_id=block_fixture.service_id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
        )
        crossed_service = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=other_service.id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
        )
        crossed_doctor = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
            doctor_id=other_doctor.id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert crossed_branch["outcome"] == "not_found"
        assert crossed_service["outcome"] == "not_found"
        assert crossed_doctor["outcome"] == "not_found"


def test_LT_03_postgres_multiple_branches_without_selection_never_merge_hours(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        branch_a_hours = db.scalars(
            select(BranchWorkingHour).where(
                BranchWorkingHour.workspace_id == block_fixture.workspace_id,
                BranchWorkingHour.branch_id == block_fixture.branch_a_id,
                BranchWorkingHour.weekday == day.weekday(),
            )
        ).all()
        branch_b_hours = db.scalars(
            select(BranchWorkingHour).where(
                BranchWorkingHour.workspace_id == block_fixture.workspace_id,
                BranchWorkingHour.branch_id == block_fixture.branch_b_id,
                BranchWorkingHour.weekday == day.weekday(),
            )
        ).all()
        for row in branch_a_hours:
            row.start_time, row.end_time = time(10), time(22)
        for row in branch_b_hours:
            row.start_time, row.end_time = time(8), time(21)
        db.commit()
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=None,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time={"kind": "exact", "hour": 8, "minute": 0, "period": "unspecified"},
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "needs_clarification"
        assert result["data"]["resolution"]["status"] == "needs_branch"
        assert result["data"]["resolution"]["candidate_times"] == ["08:00", "20:00"]


def test_LT_11_postgres_relative_date_in_active_reschedule_uses_appointment_reference(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        reference_day = block_fixture.booking_date
        target_day = reference_day + timedelta(days=1)
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, [target_day], time(9), time(18)
        )
        db.commit()
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date={
                "kind": "relative",
                "offset_days": 1,
            },
            active_reschedule=True,
            active_reschedule_reference_date=reference_day,
            active_reschedule_reference_kind="appointment",
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        assert {window["local_date"] for window in result["data"]["dynamic_windows"]} == {
            target_day.isoformat()
        }

        before = _all_table_counts(db)
        missing_reference = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date={
                "kind": "relative",
                "offset_days": 1,
            },
            doctor_id=block_fixture.doctor_id,
            active_reschedule=True,
            active_reschedule_reference_kind="appointment",
        )
        after = _all_table_counts(db)
        assert after == before
        assert missing_reference["outcome"] == "needs_clarification"
        assert missing_reference["data"]["resolution"]["status"] == "needs_date"
        assert missing_reference["error"]["code"] == "relative_date_needs_reference"


def test_I15_2b_postgres_window_pagination_advances_by_three_dates(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        days = [block_fixture.booking_date + timedelta(days=offset) for offset in range(4)]
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, days, time(9), time(18)
        )
        db.commit()
        fixed_now = datetime.combine(days[0] - timedelta(days=1), time(8), tzinfo=UTC)
        date_range = {
            "start_date": days[0].isoformat(),
            "end_date": days[-1].isoformat(),
            "max_days": 4,
            "cursor": None,
        }
        before = _all_table_counts(db)
        first = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range=date_range,
            doctor_id=block_fixture.doctor_id,
            now=fixed_now,
        )
        after = _all_table_counts(db)
        assert after == before
        assert [row["local_date"] for row in first["data"]["dynamic_windows"]] == [
            day.isoformat() for day in days[:3]
        ]
        cursor = first["data"]["next_cursor"]
        assert cursor is not None

        before = _all_table_counts(db)
        second = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={**date_range, "cursor": cursor},
            doctor_id=block_fixture.doctor_id,
            now=fixed_now + timedelta(minutes=1),
        )
        after = _all_table_counts(db)
        assert after == before
        assert [row["local_date"] for row in second["data"]["dynamic_windows"]] == [
            days[3].isoformat()
        ]
        assert second["data"]["next_cursor"] is None


def test_I15_2c_postgres_crossed_branch_service_and_doctor_refs_are_rejected(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        before = _all_table_counts(db)
        crossed_branch = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
            branch_ref_override="branch_fixture_b",
        )
        crossed_service = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
            service_ref_override="other_service_fixture",
        )
        crossed_doctor = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=block_fixture.booking_date,
            requested_time="18:00",
            doctor_id=block_fixture.doctor_id,
            doctor_ref_override="doctor_other",
        )
        after = _all_table_counts(db)
        assert after == before
        assert crossed_branch["outcome"] == "not_found"
        assert crossed_branch["error"]["code"] == "branch_ref_mismatch"
        assert crossed_service["outcome"] == "not_found"
        assert crossed_service["error"]["code"] == "service_ref_mismatch"
        assert crossed_doctor["outcome"] == "not_found"
        assert crossed_doctor["error"]["code"] == "doctor_ref_mismatch"


@pytest.mark.skip(reason="not applicable: no source in product — docs/agent-v3/DELIVERY_PLAN.md#resource-backlog")
def test_I15_2c_postgres_ad_hoc_doctor_leave_removes_slots(block_fixture):
    _require_postgres()
    raise AssertionError("Owner must identify the authoritative doctor-leave source before this test is enabled.")


@pytest.mark.skip(reason="not applicable: no source in product — docs/agent-v3/DELIVERY_PLAN.md#resource-backlog")
def test_I15_2c_postgres_room_occupancy_conflicts_remove_slots(block_fixture):
    _require_postgres()
    raise AssertionError("Owner must identify the authoritative room-occupancy source before this test is enabled.")


def test_I15_2c_postgres_read_only_adapter_never_autoflushes_pending_session_rows(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        workspace = db.get(Workspace, block_fixture.workspace_id)
        pending_service = Service(
            workspace_id=block_fixture.workspace_id,
            name="Uncommitted synthetic service",
            slug=f"uncommitted-{uuid4().hex}",
            category="dermatology",
            operational_category="dermatology",
            duration_minutes=30,
            price_minor=50_000,
            currency="EGP",
        )
        db.add(pending_service)
        assert pending_service in db.new

        result = find_availability_v3(
            db,
            workspace,
            service_id=block_fixture.service_id,
            service_ref="service_fixture",
            service_ref_by_id={block_fixture.service_id: "service_fixture"},
            branch_id=block_fixture.branch_a_id,
            branch_ref="branch_fixture_a",
            branch_ref_by_id={block_fixture.branch_a_id: "branch_fixture_a"},
            requested_date=block_fixture.booking_date,
            requested_time=None,
            date_range=None,
            now=datetime.combine(block_fixture.booking_date - timedelta(days=1), time(8), tzinfo=UTC),
            doctor_ref_by_id={block_fixture.doctor_id: "doctor_fixture"},
        )
        assert result["outcome"] in {"ok", "not_available"}
        assert pending_service in db.new
        db.rollback()


def test_I15_2c_postgres_doctor_working_hours_constrain_branch_windows(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, [day], time(9), time(18)
        )
        doctor_hours = db.scalars(
            select(DoctorWorkingHour).where(
                DoctorWorkingHour.workspace_id == block_fixture.workspace_id,
                DoctorWorkingHour.doctor_id == block_fixture.doctor_id,
                DoctorWorkingHour.branch_id == block_fixture.branch_a_id,
                DoctorWorkingHour.weekday == day.weekday(),
            )
        ).all()
        for row in doctor_hours:
            row.start_time, row.end_time = time(10), time(16)
        db.commit()

        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        assert result["data"]["dynamic_windows"]
        assert all(
            window["start_local"] >= "10:00" and window["end_local"] <= "17:00"
            for window in result["data"]["dynamic_windows"]
        )


def test_I15_2b_postgres_branch_timezone_controls_window_local_dates(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        workspace = db.get(Workspace, block_fixture.workspace_id)
        branch = db.get(Branch, block_fixture.branch_a_id)
        workspace.timezone = "Africa/Cairo"
        branch.timezone = "Asia/Riyadh"
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, [day], time(9), time(18)
        )
        db.commit()

        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
            now=datetime.combine(day, time(5), tzinfo=UTC),
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        assert result["data"]["timezone"] == "Asia/Riyadh"
        assert result["data"]["dynamic_windows"]
        assert {window["local_date"] for window in result["data"]["dynamic_windows"]} == {
            day.isoformat()
        }


def test_I15_2c_postgres_doctor_without_service_eligibility_has_no_windows(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, [day], time(9), time(18)
        )
        staff = Staff(
            workspace_id=block_fixture.workspace_id,
            first_name="Unassigned",
            last_name="Doctor",
            email=f"unassigned-doctor-{uuid4().hex}@example.test",
        )
        db.add(staff)
        db.flush()
        doctor = Doctor(
            workspace_id=block_fixture.workspace_id,
            staff_id=staff.id,
            specialization="Dermatology",
            booking_enabled=True,
        )
        db.add(doctor)
        db.flush()
        db.add(
            DoctorBranch(
                workspace_id=block_fixture.workspace_id,
                doctor_id=doctor.id,
                branch_id=block_fixture.branch_a_id,
            )
        )
        db.add(
            DoctorWorkingHour(
                workspace_id=block_fixture.workspace_id,
                doctor_id=doctor.id,
                branch_id=block_fixture.branch_a_id,
                weekday=day.weekday(),
                start_time=time(9),
                end_time=time(18),
            )
        )
        db.commit()

        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=doctor.id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "not_available"
        assert result["data"]["dynamic_windows"] == []
        assert result["error"]["code"] == "resource_incompatible"


def test_I15_2c_postgres_incompatible_device_service_pair_is_rejected(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            requested_date=day,
            requested_time=None,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            laser_device_key=block_fixture.device_a_key,
            device_ref="device_fixture_a",
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "not_available"
        assert result["error"]["code"] == "availability_rejected"


def test_I15_2c_postgres_doctor_device_weekday_exclusion_removes_candidate(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        _ensure_branch_and_doctor_hours(
            db, block_fixture, block_fixture.branch_a_id, [day], time(9), time(18)
        )
        db.add(
            DoctorLaserWeekdayExclusion(
                workspace_id=block_fixture.workspace_id,
                doctor_id=block_fixture.doctor_id,
                branch_id=block_fixture.branch_a_id,
                weekday=day.weekday(),
                device_key=block_fixture.device_a_key,
            )
        )
        db.commit()

        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.laser_service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
            laser_device_key=block_fixture.device_a_key,
            device_ref="device_fixture_a",
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "not_available"
        assert result["data"]["dynamic_windows"] == []
        assert result["error"]["code"] == "resource_incompatible"


def test_I15_2c_postgres_shared_service_category_resource_block_removes_slots(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        category_block = AvailabilityBlock(
            workspace_id=block_fixture.workspace_id,
            branch_id=block_fixture.branch_a_id,
            start_at=_at(day, 13),
            end_at=_at(day, 14),
            scope="selected_resources",
            reason="synthetic shared dermatology resource",
        )
        db.add(category_block)
        db.flush()
        db.add(
            AvailabilityBlockTarget(
                workspace_id=block_fixture.workspace_id,
                availability_block_id=category_block.id,
                target_key="dermatology",
            )
        )
        db.commit()

        before = _all_table_counts(db)
        result = _v3_availability(
            db,
            block_fixture,
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            doctor_id=block_fixture.doctor_id,
        )
        after = _all_table_counts(db)
        assert after == before
        assert result["outcome"] == "ok"
        assert all(
            not (window["start_local"] <= "13:00" < window["end_local"])
            for window in result["data"]["dynamic_windows"]
        )



def test_relative_range_uses_branch_midnight(block_fixture):
    _require_postgres()
    with SessionLocal() as db:
        day = block_fixture.booking_date
        db.get(Branch, block_fixture.branch_a_id).timezone = "Africa/Cairo"
        db.flush()
        args = dict(
            branch_id=block_fixture.branch_a_id,
            service_id=block_fixture.service_id,
            now=datetime.combine(day - timedelta(days=1), time(23), tzinfo=UTC),
        )
        relative = _v3_availability(
            db, block_fixture, **args, date_range={"kind": "from_today", "days": 1}
        )
        assert relative["data"]["dynamic_windows"]
        assert relative == _v3_availability(
            db,
            block_fixture,
            **args,
            date_range={"start_date": day, "end_date": day, "max_days": 1, "cursor": None},
        )
        for count in (0, 8, True):
            assert (
                _v3_availability(
                    db, block_fixture, **args, date_range={"kind": "from_today", "days": count}
                )["error"]["code"]
                == "invalid_relative_range"
            )


@pytest.mark.parametrize("count", [0, 1, 2])
def test_device_selection(block_fixture, count):
    _require_postgres()
    f = block_fixture
    with SessionLocal() as db:
        devices = db.scalars(
            select(ClinicLaserDevice)
            .where(ClinicLaserDevice.workspace_id == f.workspace_id)
            .order_by(ClinicLaserDevice.device_key)
        ).all()
        for device in devices[count:]:
            device.is_active = False
        db.flush()
        args = dict(
            branch_id=f.branch_a_id,
            service_id=f.laser_service_id,
            requested_date=f.booking_date,
            doctor_id=f.doctor_id,
        )
        before = _all_table_counts(db)
        result = _v3_availability(db, f, **args)
        if count == 0:
            assert result["error"]["code"] == "no_compatible_device"
        elif count == 1:
            assert result["outcome"] == "ok"
        else:
            assert result["outcome"] == "needs_choice"
            options = result["data"]["device_options"]
            assert [o["price_minor"] for o in options] == [120000, 125000]
            assert all(o["availability"]["dynamic_windows"] for o in options)
            inherited = _v3_availability(db, f, **args, reference_device_key=f.device_a_key)
            assert inherited["data"] == options[0]["availability"]
            explicit = _v3_availability(
                db, f, **args, laser_device_key=f.device_b_key, reference_device_key=f.device_a_key
            )
            assert explicit["data"] == options[1]["availability"]
        assert before == _all_table_counts(db)


@pytest.mark.parametrize("limit", [BranchWorkingHour, DoctorWorkingHour])
def test_I15_T16_postgres_v3_matches_legacy_start_window_semantics(block_fixture, limit):
    _require_postgres()
    with SessionLocal() as db:
        fixture = block_fixture
        day = fixture.booking_date
        service = db.get(Service, fixture.service_id)
        service.buffer_before_minutes = 10
        service.buffer_after_minutes = 10
        hours = db.scalars(
            select(limit).filter_by(
                branch_id=fixture.branch_a_id,
                weekday=day.weekday(),
            )
        ).one()
        hours.start_time = time(10)
        hours.end_time = time(17)
        db.flush()

        workspace = db.get(Workspace, fixture.workspace_id)
        branch = db.get(Branch, fixture.branch_a_id)
        now = _at(day - timedelta(days=1), 8)
        _legacy_timezone, legacy_slots = calculate_availability(
            db=db,
            workspace=workspace,
            branch_id=fixture.branch_a_id,
            service_id=fixture.service_id,
            booking_date=day,
            doctor_id=fixture.doctor_id,
            now=now,
            preloaded_branch=branch,
            preloaded_service=service,
            busy_before_override=timedelta(minutes=10),
            busy_after_override=timedelta(minutes=10),
        )
        legacy_starts = [slot.start_at.strftime("%H:%M") for slot in legacy_slots]
        assert legacy_starts
        assert legacy_starts[0] == "10:00"
        assert legacy_starts[-1] == "17:00"

        before = _all_table_counts(db)
        windows = _v3_availability(
            db,
            fixture,
            branch_id=fixture.branch_a_id,
            service_id=fixture.service_id,
            doctor_id=fixture.doctor_id,
            date_range={
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "max_days": 1,
                "cursor": None,
            },
            now=now,
        )
        assert windows["outcome"] == "ok"
        rows = windows["data"]["dynamic_windows"]
        assert len(rows) == 1
        assert rows[0]["start_local"] == legacy_starts[0]
        assert rows[0]["end_local"] == "18:00"
        assert rows[0]["available_slot_count"] == len(legacy_starts)

        for clock in legacy_starts:
            exact = _v3_availability(
                db,
                fixture,
                branch_id=fixture.branch_a_id,
                service_id=fixture.service_id,
                doctor_id=fixture.doctor_id,
                requested_date=day,
                requested_time=clock,
                now=now,
            )
            assert exact["outcome"] == "ok"
            assert exact["data"]["exact_slot_available"] is True
            assert exact["data"]["exact_slot"]["local_start"] == clock

        closing = _v3_availability(
            db,
            fixture,
            branch_id=fixture.branch_a_id,
            service_id=fixture.service_id,
            doctor_id=fixture.doctor_id,
            requested_date=day,
            requested_time="17:00",
            now=now,
        )
        assert closing["data"]["exact_slot_available"] is True
        assert closing["data"]["exact_slot"]["local_start"] == "17:00"
        assert before == _all_table_counts(db)
