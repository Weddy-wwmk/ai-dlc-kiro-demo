# Design Document — Event Attendee Check-In

## Overview

This feature extends the existing FastAPI application (`main.py`) with three REST endpoints that let organizers create events, check attendees in, and retrieve live attendance statistics. All state lives in a single in-memory Python dictionary; no external database, cache, or message broker is involved.

The design keeps every piece of business logic in a dedicated service layer, keeping the route handlers thin. Pydantic models handle input validation at the boundary; the service layer enforces business rules (duplicate detection, capacity enforcement, derived-count arithmetic).

**Key design decisions for this revision:**

- **Email-based attendee identification**: The `attendee_id` field is replaced by `email`. All emails are validated as RFC 5322 addresses by Pydantic, stored and compared in lowercase (normalised form). The `attendees` list in stats responses always contains normalised (lowercase) emails.
- **Configurable default capacity**: A `MAX_CAPACITY` environment variable is read at startup via `os.getenv`. When a `POST /events` request omits `capacity`, the service uses `MAX_CAPACITY` (falling back to `50` if the variable is absent or non-integer). `capacity` is therefore an optional field on `CreateEventRequest`.
- **Timestamp in duplicate 409 response**: When a duplicate check-in is detected, the HTTP 409 body includes both a `detail` string and a `checked_in_at` field containing the ISO 8601 UTC timestamp of the *original* check-in. `EventRecord` stores a `dict[str, datetime]` mapping normalised email → check-in timestamp.

---

## Architecture

```mermaid
flowchart TD
    Client -->|HTTP| Router[FastAPI Router\n/events, /events/{id}/check-in, /events/{id}/stats]
    Router -->|validated models| Service[CheckInService]
    Service -->|read / write| Store[In-Memory Store\ndict in process memory]
    Router -->|JSONResponse| Client
```

The application is a single-process FastAPI app. There are no background threads, workers, or external I/O paths. The in-memory store is a module-level dictionary shared by all requests within the process lifetime. All reads and writes go through `CheckInService` — route handlers never touch the store directly.

**Layers:**

| Layer | Responsibility |
|---|---|
| **Routes** (`routers/events.py`) | Parse HTTP requests, call service, map results to HTTP responses |
| **Service** (`services/check_in_service.py`) | Business rules, store reads/writes |
| **Models** (`models/`) | Pydantic request/response schemas and validation |
| **Store** (`store.py`) | Module-level in-memory dict initialisation |
| **Errors** (`errors.py`) | Custom exception classes and global exception handlers |
| **Config** (`config.py`) | `MAX_CAPACITY` read from environment at startup |

---

## Components and Interfaces

### Store (`store.py`)

```python
# Single shared in-memory store
events: dict[str, EventRecord] = {}
```

`EventRecord` is a dataclass holding:
- `event_id: str`
- `capacity: int`
- `check_ins: dict[str, datetime]`  — maps **normalised** (lowercase) email → UTC check-in timestamp

`attendees` (the set of checked-in emails) and all count values are derived at query time from `check_ins`.

---

### Config (`config.py`)

```python
import os

_DEFAULT_CAPACITY = 50
_MAX_CAPACITY_UPPER = 100_000

def get_max_capacity() -> int:
    raw = os.getenv("MAX_CAPACITY")
    if raw is None:
        return _DEFAULT_CAPACITY
    try:
        value = int(raw)
        if 1 <= value <= _MAX_CAPACITY_UPPER:
            return value
    except ValueError:
        pass
    return _DEFAULT_CAPACITY
```

`get_max_capacity()` is called once per `POST /events` request where `capacity` is `None`. It is not cached at module import time so that tests can monkeypatch `os.environ` freely.

---

### Service Interface (`CheckInService`)

```python
class CheckInService:
    def create_event(self, event_id: str, capacity: int) -> EventRecord
    def check_in_attendee(self, event_id: str, email: str) -> CheckInResult
    def get_stats(self, event_id: str) -> AttendanceStats
```

`check_in_attendee` normalises `email` to lowercase before any lookup or write. It raises `AttendeeAlreadyCheckedInError(email, checked_in_at)` when a duplicate is detected, carrying the original check-in timestamp so the exception handler can include it in the 409 body.

Each method raises a typed exception (`EventAlreadyExistsError`, `EventNotFoundError`, `AttendeeAlreadyCheckedInError`, `EventAtCapacityError`) that the global exception handler converts to the correct HTTP status code and JSON body.

---

### REST API

#### `POST /events`

- **Request body**: `CreateEventRequest { event_id: str, capacity: int | None = None }`
  - When `capacity` is omitted, the service substitutes the value returned by `get_max_capacity()`.
- **Success**: HTTP 201, `EventResponse { event_id, capacity, attendee_count: 0 }`
- **Errors**: 409 (duplicate), 422 (validation)

#### `POST /events/{event_id}/check-in`

- **Request body**: `CheckInRequest { email: str }`
  - `email` must be a valid RFC 5322 address; blank and whitespace inputs are rejected at the Pydantic layer with 422.
- **Success**: HTTP 200, `CheckInResponse { email, event_id }` — `email` in the response is the **normalised** (lowercase) form.
- **Errors**: 404 (event not found), 409 (already checked in — body includes `detail` and `checked_in_at`), 400 (at capacity), 422 (validation)

#### `GET /events/{event_id}/stats`

- **Path param**: `event_id`
- **Success**: HTTP 200, `StatsResponse { checked_in_count, remaining_capacity, attendees: list[str] }` — `attendees` contains normalised (lowercase) emails.
- **Errors**: 404 (event not found)

---

### Error Handling Mapping

| Exception | HTTP Status | Response body |
|---|---|---|
| `EventAlreadyExistsError` | 409 | `{"detail": "Event '{event_id}' already exists."}` |
| `EventNotFoundError` | 404 | `{"detail": "Event '{event_id}' not found."}` |
| `AttendeeAlreadyCheckedInError` | 409 | `{"detail": "Attendee '{email}' is already checked in.", "checked_in_at": "<ISO 8601 UTC>"}` |
| `EventAtCapacityError` | 400 | `{"detail": "Event '{event_id}' is at full capacity."}` |
| `RequestValidationError` (Pydantic) | 422 | FastAPI default detail array, field-level messages |
| Unhandled `Exception` | 500 | `{"detail": "An unexpected error occurred."}` |

---

## Data Models

### In-Memory Store Type

```python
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
```

`remaining_capacity` is always derived — it cannot drift below zero because check-in is refused once `attendee_count == capacity`.

---

### Pydantic Request Models

```python
import re
from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional

EVENT_ID_PATTERN = re.compile(r'^[A-Za-z0-9\-]{1,100}$')

class CreateEventRequest(BaseModel):
    event_id: str
    capacity: Optional[int] = None   # None → resolved from MAX_CAPACITY at request time

    @field_validator('event_id')
    @classmethod
    def event_id_must_be_valid(cls, v: str) -> str:
        if not EVENT_ID_PATTERN.match(v):
            raise ValueError('event_id must be 1–100 alphanumeric or hyphen characters')
        return v

    @field_validator('capacity')
    @classmethod
    def capacity_must_be_in_range(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and not (1 <= v <= 100_000):
            raise ValueError('capacity must be a positive integer no greater than 100,000')
        return v

class CheckInRequest(BaseModel):
    email: str

    @field_validator('email')
    @classmethod
    def email_must_be_valid(cls, v: str) -> str:
        # Blank / whitespace check first so the error message is unambiguous.
        if not v or not v.strip():
            raise ValueError('email is required and must not be blank')
        # RFC 5322 validation via a well-known regex or pydantic-email-validator.
        # Using pydantic[email] (email-validator package) for RFC 5322 compliance.
        # If email-validator is installed, replace the field type with EmailStr.
        # Fallback inline regex covers the common structural check.
        import re
        RFC5322 = re.compile(
            r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
        )
        if not RFC5322.match(v):
            raise ValueError('email must be a valid RFC 5322 address')
        return v.lower()   # normalise to lowercase at validation time
```

> **Note**: For full RFC 5322 compliance, install `pydantic[email]` and use `email: EmailStr` as the field type. `EmailStr` automatically lowercases and validates. The inline regex above covers the structural minimum when the optional dependency is absent.

---

### Pydantic Response Models

```python
class EventResponse(BaseModel):
    event_id: str
    capacity: int
    attendee_count: int

class CheckInResponse(BaseModel):
    email: str        # normalised (lowercase)
    event_id: str

class StatsResponse(BaseModel):
    checked_in_count: int
    remaining_capacity: int
    attendees: list[str]   # normalised (lowercase) emails
```

---

### File Layout

```
main.py                          # FastAPI app + router registration + exception handlers
config.py                        # get_max_capacity() reads MAX_CAPACITY env var
store.py                         # Module-level in-memory dict
errors.py                        # Exception classes
models/
    event.py                     # CreateEventRequest, EventResponse
    check_in.py                  # CheckInRequest, CheckInResponse
    stats.py                     # StatsResponse
routers/
    events.py                    # Route handlers
services/
    check_in_service.py          # Business logic
tests/
    test_create_event.py
    test_check_in.py
    test_stats.py
    test_validation.py
    test_default_capacity.py     # MAX_CAPACITY env var behaviour
    test_properties.py           # Property-based tests (Hypothesis)
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

This feature's core logic consists of pure dictionary operations, arithmetic derivations, set-membership checks, string normalisation, and timestamp recording — all well-suited to property-based testing with [Hypothesis](https://hypothesis.readthedocs.io/). Properties below cover every testable acceptance criterion; redundant criteria are consolidated.

---

### Property 1: Event Creation Round-Trip

*For any* valid `event_id` (1–100 alphanumeric/hyphen characters) and any `capacity` integer in [1, 100 000], calling `create_event` SHALL return a record where `event_id` and `capacity` match the inputs exactly and `attendee_count` is 0.

**Validates: Requirements 1.1**

---

### Property 2: Duplicate Creation Is Rejected and Non-Destructive

*For any* existing event, attempting to create a second event with the same `event_id` (even with a different `capacity`) SHALL raise `EventAlreadyExistsError` (HTTP 409) AND the original event's `capacity` and `check_ins` mapping SHALL remain unchanged.

**Validates: Requirements 1.2, 5.1**

---

### Property 3: Default Capacity Resolves from MAX_CAPACITY

*For any* valid integer value of the `MAX_CAPACITY` environment variable (in [1, 100 000]), a `POST /events` request that omits `capacity` SHALL create an event whose stored `capacity` equals that environment variable value. When `MAX_CAPACITY` is absent or set to a non-integer or out-of-range value, the stored capacity SHALL equal 50.

**Validates: Requirements 1.5**

---

### Property 4: Check-In Normalises Email and Grows the Attendee Set by Exactly One

*For any* event with remaining capacity and any valid email address (in any mix of letter casing) not already present in that event's `check_ins` mapping, a successful check-in SHALL: (a) store the email in lowercase form, (b) increase `attendee_count` by exactly 1, (c) decrease `remaining_capacity` by exactly 1, and (d) return the normalised (lowercase) email in the `CheckInResponse`.

**Validates: Requirements 2.1**

---

### Property 5: Non-Existent Event Returns 404

*For any* `event_id` string not present in the store, both `check_in_attendee` and `get_stats` SHALL raise `EventNotFoundError` (HTTP 404). No other side-effects on the store SHALL occur.

**Validates: Requirements 2.2, 3.2**

---

### Property 6: Duplicate Check-In Returns 409 with Original Timestamp

*For any* event and any valid email already checked in to that event, a second `check_in_attendee` call (regardless of the casing of the email supplied) SHALL raise `AttendeeAlreadyCheckedInError` (HTTP 409), the HTTP 409 response body SHALL contain both a non-empty `detail` string and a `checked_in_at` field that is a valid ISO 8601 UTC timestamp equal to the timestamp recorded at the *original* check-in, and the `check_ins` mapping SHALL remain unchanged.

**Validates: Requirements 2.3**

---

### Property 7: Case-Insensitive Duplicate Detection

*For any* event and any valid email `e`, if `e` has been successfully checked in, then any casing variant of `e` (e.g., uppercased, mixed-case) submitted to `check_in_attendee` SHALL be treated as a duplicate: the system SHALL return HTTP 409 and the `check_ins` mapping SHALL still contain exactly the one lowercase normalised entry for `e`.

**Validates: Requirements 2.1, 2.3**

---

### Property 8: Full-Capacity Event Rejects Further Check-Ins

*For any* event whose `attendee_count` equals its `capacity`, any attempt to check in a new (previously-unseen) email SHALL raise `EventAtCapacityError` (HTTP 400), and the `check_ins` mapping SHALL remain unchanged.

**Validates: Requirements 2.4**

---

### Property 9: Invalid Email Is Rejected with 422

*For any* string that is not a valid RFC 5322 email address (including blank strings, whitespace-only strings, and structurally malformed addresses), passing it as `email` in a check-in request SHALL be rejected by Pydantic validation with HTTP 422 before any business logic executes, and the response body SHALL contain a non-empty `detail` field.

**Validates: Requirements 2.5**

---

### Property 10: Stats Are Always Internally Consistent

*For any* event in any state (zero or more check-ins), the stats response SHALL satisfy all of the following simultaneously:

- `checked_in_count == len(attendees)`
- `remaining_capacity == capacity - checked_in_count`
- `remaining_capacity >= 0`
- Every email in `attendees` is a lowercase string matching one previously passed to a successful `check_in_attendee` call, and no email appears more than once.

**Validates: Requirements 3.1, 3.3, 3.4, 5.2, 5.3**

---

### Property 11: All Error Responses Carry a Non-Empty `detail` Field

*For any* request that triggers a 4xx or 5xx response (validation failure, missing resource, conflict, capacity violation, or unexpected error), the JSON response body SHALL contain a `detail` key whose value is a non-empty string.

**Validates: Requirements 4.2, 4.3**

---

## Error Handling

All exceptions are caught at a single point — a set of FastAPI exception handlers registered in `main.py`. Route handlers and service methods never return raw error dicts; they raise typed exceptions.

```python
# errors.py

class CheckInServiceError(Exception):
    """Base class for all domain errors."""

class EventAlreadyExistsError(CheckInServiceError): ...
class EventNotFoundError(CheckInServiceError): ...

class AttendeeAlreadyCheckedInError(CheckInServiceError):
    def __init__(self, email: str, checked_in_at: datetime) -> None:
        super().__init__(f"Attendee '{email}' is already checked in.")
        self.email = email
        self.checked_in_at = checked_in_at   # UTC datetime of original check-in

class EventAtCapacityError(CheckInServiceError): ...
```

**Global handler registration** (`main.py`):

```python
@app.exception_handler(EventAlreadyExistsError)
async def event_exists_handler(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})

@app.exception_handler(EventNotFoundError)
async def not_found_handler(request, exc):
    return JSONResponse(status_code=404, content={"detail": str(exc)})

@app.exception_handler(AttendeeAlreadyCheckedInError)
async def already_checked_in_handler(request, exc):
    return JSONResponse(
        status_code=409,
        content={
            "detail": str(exc),
            "checked_in_at": exc.checked_in_at.isoformat() + "Z",
        },
    )

@app.exception_handler(EventAtCapacityError)
async def at_capacity_handler(request, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})

@app.exception_handler(Exception)
async def generic_handler(request, exc):
    return JSONResponse(status_code=500, content={"detail": "An unexpected error occurred."})
```

FastAPI's built-in `RequestValidationError` handler is overridden to ensure it also returns the standard `{"detail": ...}` shape with HTTP 422.

**Ordering guarantee**: Pydantic validation runs before the route handler body is entered, so invalid inputs always produce 422 without touching the store.

---

## Testing Strategy

### Tools

| Concern | Tool |
|---|---|
| Unit / example tests | `pytest` + `httpx` with FastAPI `TestClient` |
| Property-based tests | [`hypothesis`](https://hypothesis.readthedocs.io/) |
| Mocking (500 path, env vars) | `unittest.mock.patch` / `monkeypatch` |

Install: `pip install pytest httpx hypothesis pydantic[email]`

---

### Unit Tests

Unit tests cover concrete examples, boundary values, and error paths. They complement property tests rather than duplicate them.

**`tests/test_create_event.py`** — happy path with explicit capacity, 409 duplicate, 422 invalid capacity, 422 invalid event_id, 201 with capacity omitted (default capacity used)

**`tests/test_check_in.py`** — happy path (lowercase email stored), 404 no event, 409 duplicate (verify `checked_in_at` in body), 409 duplicate with different-cased email, 400 at capacity, 422 invalid email format, 422 blank email

**`tests/test_stats.py`** — happy path with known emails (all lowercase in `attendees`), 404 no event, zero-attendee initial state

**`tests/test_default_capacity.py`** — `MAX_CAPACITY` set to valid value, `MAX_CAPACITY` absent (expect 50), `MAX_CAPACITY` set to non-integer string (expect 50), `MAX_CAPACITY` out of range (expect 50)

**`tests/test_validation.py`** — 500 handler (mocked), `detail` field present on every error type including the `checked_in_at` field on 409 duplicate responses

---

### Property-Based Tests (`tests/test_properties.py`)

Each property test corresponds directly to a Correctness Property in this document. Tests run a minimum of 100 iterations (`@settings(max_examples=200)` for higher confidence on key properties).

Each test is tagged with a comment in the format:
```
# Feature: event-attendee-check-in, Property N: <property title>
```

**Hypothesis strategies to define:**

```python
import string
from hypothesis import strategies as st

def valid_event_id():
    return st.text(
        alphabet=string.ascii_letters + string.digits + '-',
        min_size=1, max_size=100
    )

def valid_capacity():
    return st.integers(min_value=1, max_value=100_000)

def valid_email():
    # Generate structurally valid email addresses including mixed-case local parts.
    local = st.text(alphabet=string.ascii_letters + string.digits + '._%+-', min_size=1, max_size=30)
    domain = st.text(alphabet=string.ascii_letters + string.digits + '-', min_size=2, max_size=20)
    tld = st.text(alphabet=string.ascii_letters, min_size=2, max_size=6)
    return st.builds(lambda l, d, t: f"{l}@{d}.{t}", local, domain, tld)

def mixed_case_variant():
    # Given an email string, return a strategy that randomises letter casing.
    return valid_email().flatmap(
        lambda e: st.builds(
            lambda mask: ''.join(
                c.upper() if m else c.lower() for c, m in zip(e, mask)
            ),
            st.lists(st.booleans(), min_size=len(e), max_size=len(e))
        )
    )

def invalid_email():
    # Strings that are not valid RFC 5322 email addresses.
    return st.one_of(
        st.text(alphabet=' \t\n\r', min_size=1),              # whitespace-only
        st.just(''),                                           # empty string
        st.text(min_size=1, max_size=50).filter(
            lambda s: '@' not in s or s.strip() == ''
        ),
    )

def valid_max_capacity():
    return st.integers(min_value=1, max_value=100_000)

def invalid_max_capacity_string():
    # Env var values that should cause fallback to 50.
    return st.one_of(
        st.text(min_size=1).filter(lambda s: not s.strip().lstrip('-').isdigit()),
        st.integers(max_value=0).map(str),
        st.integers(min_value=100_001).map(str),
    )
```

**Property test outline:**

```python
# Property 1 — Event Creation Round-Trip
@given(event_id=valid_event_id(), capacity=valid_capacity())
@settings(max_examples=200)
def test_event_creation_round_trip(event_id, capacity):
    # Feature: event-attendee-check-in, Property 1: Event creation round-trip
    ...

# Property 2 — Duplicate Creation Non-Destructive
@given(event_id=valid_event_id(), capacity1=valid_capacity(), capacity2=valid_capacity())
def test_duplicate_creation_rejected(event_id, capacity1, capacity2):
    # Feature: event-attendee-check-in, Property 2: Duplicate creation non-destructive
    ...

# Property 3 — Default Capacity from MAX_CAPACITY
@given(max_cap=valid_max_capacity(), event_id=valid_event_id())
def test_default_capacity_from_env(max_cap, event_id, monkeypatch):
    # Feature: event-attendee-check-in, Property 3: Default capacity resolves from MAX_CAPACITY
    # monkeypatch os.environ["MAX_CAPACITY"] = str(max_cap)
    # POST /events with no capacity field; assert stored capacity == max_cap
    ...

@given(bad_val=invalid_max_capacity_string(), event_id=valid_event_id())
def test_default_capacity_fallback(bad_val, event_id, monkeypatch):
    # Feature: event-attendee-check-in, Property 3 (fallback): MAX_CAPACITY invalid → 50
    ...

# Property 4 — Check-In Normalises Email and Grows Attendee Set
@given(event_id=valid_event_id(), capacity=valid_capacity(), email=valid_email())
@settings(max_examples=200)
def test_checkin_normalises_and_grows(event_id, capacity, email):
    # Feature: event-attendee-check-in, Property 4: Check-in normalises email and grows attendee set
    # Verify stored key is email.lower(), attendee_count +1, remaining_capacity -1
    ...

# Property 5 — Non-Existent Event Returns 404
@given(event_id=valid_event_id())
def test_unknown_event_returns_404(event_id):
    # Feature: event-attendee-check-in, Property 5: Non-existent event returns 404
    ...

# Property 6 — Duplicate Check-In Returns 409 with Timestamp
@given(event_id=valid_event_id(), capacity=valid_capacity(), email=valid_email())
@settings(max_examples=200)
def test_duplicate_checkin_returns_409_with_timestamp(event_id, capacity, email):
    # Feature: event-attendee-check-in, Property 6: Duplicate check-in returns 409 with timestamp
    # First check-in succeeds; record wall time before/after.
    # Second check-in returns 409; verify body has "detail" (non-empty str) and
    # "checked_in_at" that parses as ISO 8601 UTC and matches stored timestamp.
    ...

# Property 7 — Case-Insensitive Duplicate Detection
@given(event_id=valid_event_id(), capacity=valid_capacity(), email=valid_email())
def test_case_insensitive_duplicate_detection(event_id, capacity, email):
    # Feature: event-attendee-check-in, Property 7: Case-insensitive duplicate detection
    # Check in with email.lower(); then attempt with email.upper(); verify 409.
    # Verify attendees list still contains exactly one entry == email.lower().
    ...

# Property 8 — Full-Capacity Rejects Check-In
@given(
    event_id=valid_event_id(),
    capacity=st.integers(min_value=1, max_value=10),
    emails=st.lists(valid_email(), min_size=1, max_size=10, unique=True),
)
def test_full_capacity_rejects_checkin(event_id, capacity, emails):
    # Feature: event-attendee-check-in, Property 8: Full-capacity event rejects check-in
    ...

# Property 9 — Invalid Email Rejected with 422
@given(event_id=valid_event_id(), capacity=valid_capacity(), bad_email=invalid_email())
def test_invalid_email_rejected(event_id, capacity, bad_email):
    # Feature: event-attendee-check-in, Property 9: Invalid email rejected with 422
    ...

# Property 10 — Stats Consistency Invariant
@given(
    event_id=valid_event_id(),
    capacity=st.integers(min_value=1, max_value=20),
    emails=st.lists(valid_email(), max_size=20, unique=True),
)
@settings(max_examples=200)
def test_stats_consistency(event_id, capacity, emails):
    # Feature: event-attendee-check-in, Property 10: Stats are always internally consistent
    # All emails in attendees list are lowercase; counts are consistent; remaining >= 0.
    ...

# Property 11 — All Errors Have detail Field
@given(...)
def test_all_errors_have_detail_field(...):
    # Feature: event-attendee-check-in, Property 11: All error responses carry a non-empty detail field
    ...
```

Each property test resets the store using a `@pytest.fixture(autouse=True)` that clears the in-memory dict before each test, ensuring full isolation between Hypothesis iterations.

---

### Coverage Targets

- All 11 Correctness Properties covered by at least one property-based test
- Every endpoint's happy path covered by at least one unit test
- Every distinct HTTP error code (400, 404, 409, 422, 500) covered by at least one unit test
- 409 duplicate check-in response verified to contain both `detail` and `checked_in_at` (valid ISO 8601 UTC)
- `MAX_CAPACITY` fallback to 50 covered for absent, non-integer, and out-of-range env var values
- `remaining_capacity >= 0` invariant verified in Property 10 across all generated states
- All `attendees` values in stats responses verified to be lowercase strings
