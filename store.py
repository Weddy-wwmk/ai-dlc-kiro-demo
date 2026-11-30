from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class EventRecord:
    event_id: str
    capacity: int
    check_ins: dict[str, datetime] = field(default_factory=dict)
    # Keys are normalised (lowercase) email addresses.
    # Values are the UTC datetime of the original check-in.

    @property
    def attendees(self) -> list[str]:
        return list(self.check_ins.keys())

    @property
    def attendee_count(self) -> int:
        return len(self.check_ins)

    @property
    def remaining_capacity(self) -> int:
        return self.capacity - len(self.check_ins)


# Single shared in-memory store
events: dict[str, EventRecord] = {}
