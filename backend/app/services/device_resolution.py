"""OD-08. Inventory is clinic-wide. Availability is evaluated per branch."""

from hashlib import sha256

from sqlalchemy import select

from app.models.clinic_inventory import ClinicLaserDevice, ServiceDevicePrice


def device_reference(device):
    return "device_" + sha256(device.id.bytes).hexdigest()[:16]


def compatible_devices(db, service, branch):
    if branch.workspace_id != service.workspace_id or not branch.is_active or not service.is_active:
        return []
    price, device = ServiceDevicePrice, ClinicLaserDevice
    with db.no_autoflush:
        return db.execute(
            select(device, price)
            .where(
                device.workspace_id == branch.workspace_id,
                price.workspace_id == branch.workspace_id,
                price.service_id == service.id,
                price.device_key == device.device_key,
                price.is_active,
                device.is_active,
                price.price_minor.is_not(None),
                price.duration_minutes > 0,
            )
            .order_by(device.device_key)
        ).all()


def choose_device(options, explicit=None, reference=None):
    keys = [device.device_key for device, _ in options]
    if explicit is not None:
        return explicit if explicit in keys else None
    if reference in keys:
        return reference
    return keys[0] if len(keys) == 1 else None
