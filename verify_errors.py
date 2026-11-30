from datetime import datetime, timezone
from errors import (
    CheckInServiceError,
    EventAlreadyExistsError,
    EventNotFoundError,
    AttendeeAlreadyCheckedInError,
    EventAtCapacityError,
)

e1 = EventAlreadyExistsError('conf-2025')
assert str(e1) == "Event 'conf-2025' already exists.", repr(str(e1))
assert e1.event_id == 'conf-2025'

e2 = EventNotFoundError('conf-2025')
assert str(e2) == "Event 'conf-2025' not found.", repr(str(e2))
assert e2.event_id == 'conf-2025'

now = datetime(2025, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
e3 = AttendeeAlreadyCheckedInError('Alice@Example.COM', now)
assert str(e3) == "Attendee 'Alice@Example.COM' is already checked in.", repr(str(e3))
assert e3.email == 'Alice@Example.COM'
assert e3.checked_in_at == now

e4 = EventAtCapacityError('conf-2025')
assert str(e4) == "Event 'conf-2025' is at full capacity.", repr(str(e4))
assert e4.event_id == 'conf-2025'

assert isinstance(e1, CheckInServiceError) and isinstance(e1, Exception)
assert isinstance(e2, CheckInServiceError)
assert isinstance(e3, CheckInServiceError)
assert isinstance(e4, CheckInServiceError)

print("All assertions passed.")
