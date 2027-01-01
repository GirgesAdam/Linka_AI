"""One clock for a clinic that lives three months inside one run.

The product's services read the real clock in many places. Inside `clinic_time` every module of the
product reads this clock instead, and so does every row that the database would date itself. Only the
evaluation uses it, and nothing of the product changes.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from app.database.base import Base
from sqlalchemy import DateTime, event, inspect
from sqlalchemy.orm import object_session


class ClinicClock:
    """Never goes back, and no two readings are equal, so the order of the rows is the order of the events."""

    def __init__(self, now: datetime) -> None:
        self.now = now.astimezone(UTC)

    def read(self) -> datetime:
        self.now += timedelta(microseconds=1)
        return self.now

    def move_to(self, moment: datetime) -> None:
        self.now = max(self.now, moment.astimezone(UTC))

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _LikeTheRealOne(type):
    def __instancecheck__(cls, value: object) -> bool:
        return isinstance(value, cls.__mro__[1])

    def __subclasscheck__(cls, other: type) -> bool:
        return issubclass(other, cls.__mro__[1])


def _readers(clock: ClinicClock) -> dict[type, type]:
    """`datetime` and `date` as the product sees them. What they build is always the real type."""

    class ClinicDatetime(datetime, metaclass=_LikeTheRealOne):
        def __new__(cls, *values, **named):
            return datetime(*values, **named)  # noqa: DTZ001 - the product names its own zone

        @classmethod
        def now(cls, tz=None):
            moment = clock.read()
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

        @classmethod
        def utcnow(cls):
            return clock.read().replace(tzinfo=None)

    class ClinicDate(date, metaclass=_LikeTheRealOne):
        def __new__(cls, *values, **named):
            return date(*values, **named)

        @classmethod
        def today(cls):
            return clock.read().date()

    return {datetime: ClinicDatetime, date: ClinicDate}


def _dated_by_the_database(mapper, argument: str) -> list[str]:
    return [
        prop.key
        for prop in mapper.column_attrs
        if isinstance(prop.columns[0].type, DateTime) and getattr(prop.columns[0], argument) is not None
    ]


@contextmanager
def clinic_time(clock: ClinicClock) -> Iterator[ClinicClock]:
    readers = _readers(clock)
    replaced = []
    for name, module in list(sys.modules.items()):
        if module is None or name.split(".")[0] != "app":
            continue
        for key, value in list(vars(module).items()):
            if value is datetime or value is date:
                replaced.append((module, key, value))
                setattr(module, key, readers[value])

    def added(mapper, _connection, row) -> None:
        moment = clock.read()
        for key in _dated_by_the_database(mapper, "server_default"):
            if getattr(row, key) is None:
                setattr(row, key, moment)

    def changed(mapper, _connection, row) -> None:
        if not object_session(row).is_modified(row, include_collections=False):
            return
        for key in _dated_by_the_database(mapper, "onupdate"):
            if not inspect(row).attrs[key].history.has_changes():
                setattr(row, key, clock.read())

    event.listen(Base, "before_insert", added, propagate=True)
    event.listen(Base, "before_update", changed, propagate=True)
    try:
        yield clock
    finally:
        event.remove(Base, "before_insert", added)
        event.remove(Base, "before_update", changed)
        for module, key, value in replaced:
            setattr(module, key, value)
