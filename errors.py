from datetime import datetime


class CheckInServiceError(Exception):
    """Base class for all domain errors."""


class EventAlreadyExistsError(CheckInServiceError):
    def __init__(self, event_id: str) -> None:
        super().__init__(f"Event '{event_id}' already exists.")
        self.event_id = event_id


class EventNotFoundError(CheckInServiceError):
    def __init__(self, event_id: str) -> None:
        super().__init__(f"Event '{event_id}' not found.")
        self.event_id = event_id


class AttendeeAlreadyCheckedInError(CheckInServiceError):
    def __init__(self, email: str, checked_in_at: datetime) -> None:
        super().__init__(f"Attendee '{email}' is already checked in.")
        self.email = email
        self.checked_in_at = checked_in_at  # UTC datetime of original check-in


class EventAtCapacityError(CheckInServiceError):
    def __init__(self, event_id: str) -> None:
        super().__init__(f"Event '{event_id}' is at full capacity.")
        self.event_id = event_id
