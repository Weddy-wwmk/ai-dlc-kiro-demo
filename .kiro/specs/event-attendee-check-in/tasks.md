# Implementation Plan: Event Attendee Check-In

## Overview

Extend the existing FastAPI `main.py` with three REST endpoints for creating events, checking in attendees, and retrieving live attendance statistics. All state lives in a module-level in-memory dictionary. Business logic is isolated in a service layer; Pydantic models enforce input validation at the boundary; typed exceptions flow to global FastAPI exception handlers.

## Tasks

- [ ] 1. Set up project skeleton, shared types, and configuration
  - [ ] 1.1 Create `config.py` with `get_max_capacity()` reading `MAX_CAPACITY` from `os.environ`
    - Implement the function exactly as specified in the design: parse the env var, validate range [1, 100 000], return 50 as fallback
    - Do **not** cache the value at module import time — call `os.getenv` on each invocation so tests can monkeypatch freely
    - _Requirements: 1.1 (capacity defaulting)_
  - [ ] 1.2 Create `store.py` with the `EventRecord` dataclass and the module-level `events` dict
    - `EventRecord` fields: `event_id: str`, `capacity: int`, `check_ins: dict[str, datetime]` (default empty dict)
    - Add `@property` helpers: `attendees`, `attendee_count`, `remaining_capacity`
    - Expose `events: dict[str, EventRecord] = {}` as the shared store
    - _Requirements: 5.2, 5.3_
  - [ ] 1.3 Create `errors.py` with all custom exception classes
    - `CheckInServiceError` (base), `EventAlreadyExistsError`, `EventNotFoundError`, `EventAtCapacityError`
    - `AttendeeAlreadyCheckedInError(email, checked_in_at)` storing both attributes for use in the 409 response body
    - _Requirements: 4.3, 4.4_

- [ ] 2. Implement Pydantic request and response models
  - [ ] 2.1 Create `models/event.py` with `CreateEventRequest` and `EventResponse`
    - `event_id` validator: reject anything that does not match `^[A-Za-z0-9\-]{1,100}$`; raise `ValueError` with a clear message
    - `capacity: Optional[int] = None`; when not `None`, reject values outside [1, 100 000]
    - `EventResponse`: `event_id`, `capacity`, `attendee_count`
    - _Requirements: 1.1, 1.3, 1.4_
  - [ ] 2.2 Create `models/check_in.py` with `CheckInRequest` and `CheckInResponse`
    - `email` validator: reject blank/whitespace first, then validate RFC 5322 structure, then `return v.lower()` to normalise at validation time
    - `CheckInResponse`: `email` (normalised), `event_id`
    - _Requirements: 2.1, 2.5_
  - [ ] 2.3 Create `models/stats.py` with `StatsResponse`
    - Fields: `checked_in_count: int`, `remaining_capacity: int`, `attendees: list[str]`
    - _Requirements: 3.1_

- [ ] 3. Implement the service layer
  - [ ] 3.1 Create `services/check_in_service.py` with `CheckInService`
    - `create_event(event_id, capacity)`: check for duplicate → raise `EventAlreadyExistsError`; otherwise insert new `EventRecord` and return it
    - When `capacity` is `None`, call `get_max_capacity()` to resolve the value before inserting
    - _Requirements: 1.1, 1.2, 5.1_
  - [ ] 3.2 Implement `check_in_attendee(event_id, email)` on `CheckInService`
    - Look up event → raise `EventNotFoundError` if absent
    - Look up `email` (already normalised by Pydantic) in `check_ins` → raise `AttendeeAlreadyCheckedInError(email, original_timestamp)` if present
    - Check `attendee_count == capacity` → raise `EventAtCapacityError` if at limit
    - Record `check_ins[email] = datetime.utcnow()` and return a `CheckInResult` (or the `EventRecord`)
    - _Requirements: 2.1, 2.2, 2.3, 2.4_
  - [ ] 3.3 Implement `get_stats(event_id)` on `CheckInService`
    - Look up event → raise `EventNotFoundError` if absent
    - Build and return `AttendanceStats` derived from `EventRecord` properties: `checked_in_count`, `remaining_capacity`, `attendees`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 5.2, 5.3_

- [ ] 4. Implement route handlers
  - [ ] 4.1 Create `routers/events.py` with the `POST /events` route
    - Accept `CreateEventRequest`, call `service.create_event()`, return HTTP 201 `EventResponse`
    - Route handler contains no business logic — only parsing, service call, and response mapping
    - _Requirements: 1.1, 1.2_
  - [ ] 4.2 Add `POST /events/{event_id}/check-in` route to `routers/events.py`
    - Accept `CheckInRequest`, call `service.check_in_attendee()`, return HTTP 200 `CheckInResponse`
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_
  - [ ] 4.3 Add `GET /events/{event_id}/stats` route to `routers/events.py`
    - Call `service.get_stats()`, return HTTP 200 `StatsResponse`
    - _Requirements: 3.1, 3.2_

- [ ] 5. Wire up `main.py` with exception handlers and router registration
  - [ ] 5.1 Register all global exception handlers in `main.py`
    - One handler per typed exception; map to the HTTP status codes and JSON shapes defined in the design's error-handling table
    - `AttendeeAlreadyCheckedInError` handler must include `checked_in_at` as `exc.checked_in_at.isoformat() + "Z"` in the response body
    - Override FastAPI's `RequestValidationError` handler to ensure the `{"detail": ...}` shape is consistent
    - Add a catch-all `Exception` handler returning HTTP 500 with `{"detail": "An unexpected error occurred."}` — no stack traces
    - _Requirements: 4.2, 4.3, 4.4, 4.5_
  - [ ] 5.2 Register the events router and verify the `/ping` route is preserved
    - `app.include_router(router)` in `main.py`
    - _Requirements: 1.1, 2.1, 3.1_

- [ ] 6. Checkpoint — verify wiring before writing tests
  - Start the app with `uvicorn main:app --reload` (run manually in terminal) and confirm `/ping`, `POST /events`, `POST /events/{id}/check-in`, and `GET /events/{id}/stats` are all reachable. Ask the user if anything looks wrong before proceeding.

- [ ] 7. Write unit tests for event creation
  - [ ] 7.1 Create `tests/test_create_event.py` covering all Requirement 1 acceptance criteria
    - Happy path: explicit capacity → HTTP 201, body fields correct, `attendee_count == 0`
    - Duplicate `event_id` → HTTP 409; verify original event's `capacity` is unchanged
    - `capacity < 1` or `capacity > 100 000` → HTTP 422
    - Missing/empty `event_id` → HTTP 422
    - `capacity` omitted → HTTP 201, stored capacity equals default (monkeypatch `MAX_CAPACITY`)
    - _Requirements: 1.1, 1.2, 1.3, 1.4_
  - [ ]* 7.2 Write property test — Property 1: Event Creation Round-Trip
    - **Property 1: Event Creation Round-Trip**
    - **Validates: Requirements 1.1**
    - Use `@given(event_id=valid_event_id(), capacity=valid_capacity())`, `@settings(max_examples=200)`
    - Assert response status 201, `event_id` and `capacity` match inputs exactly, `attendee_count == 0`
    - Add to `tests/test_properties.py`
  - [ ]* 7.3 Write property test — Property 2: Duplicate Creation Is Rejected and Non-Destructive
    - **Property 2: Duplicate Creation Is Rejected and Non-Destructive**
    - **Validates: Requirements 1.2, 5.1**
    - `@given(event_id=valid_event_id(), capacity1=valid_capacity(), capacity2=valid_capacity())`
    - Assert second creation returns 409 and original capacity is unchanged in the store
    - Add to `tests/test_properties.py`

- [ ] 8. Write unit tests for check-in
  - [ ] 8.1 Create `tests/test_check_in.py` covering all Requirement 2 acceptance criteria
    - Happy path: valid email (mixed case) → HTTP 200, response `email` is lowercase, event `attendee_count` incremented
    - Unknown `event_id` → HTTP 404
    - Duplicate email (same case) → HTTP 409; body contains non-empty `detail` and valid ISO 8601 UTC `checked_in_at`
    - Duplicate email (different case variant) → HTTP 409
    - At-capacity event → HTTP 400
    - Invalid email format → HTTP 422
    - Blank/whitespace email → HTTP 422
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_
  - [ ]* 8.2 Write property test — Property 4: Check-In Normalises Email and Grows Attendee Set
    - **Property 4: Check-In Normalises Email and Grows Attendee Set by Exactly One**
    - **Validates: Requirements 2.1**
    - `@given(event_id=valid_event_id(), capacity=valid_capacity(), email=valid_email())`, `@settings(max_examples=200)`
    - Verify stored key is `email.lower()`, `attendee_count` increased by 1, `remaining_capacity` decreased by 1, response `email` is lowercase
    - Add to `tests/test_properties.py`
  - [ ]* 8.3 Write property test — Property 5: Non-Existent Event Returns 404
    - **Property 5: Non-Existent Event Returns 404**
    - **Validates: Requirements 2.2, 3.2**
    - `@given(event_id=valid_event_id())`
    - Call check-in and get-stats on the generated `event_id` without creating the event; both must return 404 with no store side-effects
    - Add to `tests/test_properties.py`
  - [ ]* 8.4 Write property test — Property 6: Duplicate Check-In Returns 409 with Original Timestamp
    - **Property 6: Duplicate Check-In Returns 409 with Original Timestamp**
    - **Validates: Requirements 2.3**
    - `@given(event_id=valid_event_id(), capacity=valid_capacity(), email=valid_email())`, `@settings(max_examples=200)`
    - First check-in succeeds; second returns 409 with `detail` (non-empty) and `checked_in_at` matching the stored timestamp
    - Add to `tests/test_properties.py`
  - [ ]* 8.5 Write property test — Property 7: Case-Insensitive Duplicate Detection
    - **Property 7: Case-Insensitive Duplicate Detection**
    - **Validates: Requirements 2.1, 2.3**
    - Check in with `email.lower()`; retry with `email.upper()`; expect 409; `attendees` list still has exactly one lowercase entry
    - Add to `tests/test_properties.py`
  - [ ]* 8.6 Write property test — Property 8: Full-Capacity Event Rejects Further Check-Ins
    - **Property 8: Full-Capacity Event Rejects Further Check-Ins**
    - **Validates: Requirements 2.4**
    - `@given(event_id=valid_event_id(), capacity=st.integers(min_value=1, max_value=10), emails=st.lists(valid_email(), min_size=1, max_size=10, unique=True))`
    - Fill event to capacity; attempt one more check-in with a fresh email; expect 400; `check_ins` mapping unchanged
    - Add to `tests/test_properties.py`
  - [ ]* 8.7 Write property test — Property 9: Invalid Email Rejected with 422
    - **Property 9: Invalid Email Rejected with 422**
    - **Validates: Requirements 2.5**
    - `@given(event_id=valid_event_id(), capacity=valid_capacity(), bad_email=invalid_email())`
    - Expect HTTP 422 before any business logic runs; store unchanged
    - Add to `tests/test_properties.py`

- [ ] 9. Write unit tests for stats and validation
  - [ ] 9.1 Create `tests/test_stats.py` covering all Requirement 3 acceptance criteria
    - Happy path with known emails: all entries in `attendees` are lowercase, counts correct
    - Unknown `event_id` → HTTP 404
    - Zero attendees: `checked_in_count == 0`, `remaining_capacity == capacity`, `attendees == []`
    - Stats reflect state immediately after a successful check-in (Requirement 3.4)
    - _Requirements: 3.1, 3.2, 3.3, 3.4_
  - [ ] 9.2 Create `tests/test_validation.py` covering Requirement 4 error-response shapes
    - Every 4xx and 5xx error type returns a JSON body with a non-empty `detail` string
    - 409 duplicate check-in body also contains `checked_in_at`
    - 500 path: mock service to raise an unhandled `Exception`; verify no stack trace leaks
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_
  - [ ]* 9.3 Write property test — Property 10: Stats Are Always Internally Consistent
    - **Property 10: Stats Are Always Internally Consistent**
    - **Validates: Requirements 3.1, 3.3, 3.4, 5.2, 5.3**
    - `@given(event_id=valid_event_id(), capacity=st.integers(min_value=1, max_value=20), emails=st.lists(valid_email(), max_size=20, unique=True))`, `@settings(max_examples=200)`
    - For each sub-set of emails that fits within capacity, check in all; then GET stats; assert `checked_in_count == len(attendees)`, `remaining_capacity == capacity - checked_in_count`, `remaining_capacity >= 0`, every entry in `attendees` is lowercase and unique
    - Add to `tests/test_properties.py`
  - [ ]* 9.4 Write property test — Property 11: All Error Responses Carry a Non-Empty `detail` Field
    - **Property 11: All Error Responses Carry a Non-Empty detail Field**
    - **Validates: Requirements 4.2, 4.3**
    - Trigger each error type (404, 409 duplicate event, 409 duplicate check-in, 400 at capacity, 422 bad event_id, 422 bad email) across generated inputs; assert every response body has `"detail"` with a non-empty string value
    - Add to `tests/test_properties.py`

- [ ] 10. Write unit tests for default capacity behaviour
  - [ ] 10.1 Create `tests/test_default_capacity.py` covering `MAX_CAPACITY` env var handling
    - `MAX_CAPACITY` set to a valid integer → stored capacity equals that value
    - `MAX_CAPACITY` absent → stored capacity equals 50
    - `MAX_CAPACITY` set to a non-integer string → stored capacity equals 50
    - `MAX_CAPACITY` set to 0 or negative → stored capacity equals 50
    - `MAX_CAPACITY` set to 100 001 (out of range) → stored capacity equals 50
    - Use `monkeypatch` to set/unset `os.environ["MAX_CAPACITY"]` for each case
    - _Requirements: 1.1 (default capacity)_
  - [ ]* 10.2 Write property test — Property 3: Default Capacity Resolves from MAX_CAPACITY
    - **Property 3: Default Capacity Resolves from MAX_CAPACITY**
    - **Validates: Requirements 1.1 (default capacity)**
    - `@given(max_cap=valid_max_capacity(), event_id=valid_event_id())`; monkeypatch `MAX_CAPACITY`; POST with no capacity; assert stored capacity equals `max_cap`
    - `@given(bad_val=invalid_max_capacity_string(), event_id=valid_event_id())`; assert stored capacity equals 50
    - Add to `tests/test_properties.py`

- [ ] 11. Final checkpoint — full test suite green
  - Run `pytest tests/ -v` (run manually in terminal). Ensure all unit tests pass and all property tests complete without counterexamples. Ask the user if any test failures need addressing before considering the feature complete.

## Notes

- Tasks marked with `*` are optional — skip them for a faster MVP, but they provide strong correctness guarantees via Hypothesis
- Each task references specific requirements for traceability
- Property tests in `tests/test_properties.py` each carry a comment in the form `# Feature: event-attendee-check-in, Property N: <title>` as specified in the design
- A `@pytest.fixture(autouse=True)` in `conftest.py` (or at the top of `test_properties.py`) must clear `store.events` before each test to guarantee Hypothesis iteration isolation
- The `email` field is normalised to lowercase by the Pydantic validator, so the service layer always receives a lowercase string — no secondary normalisation needed inside the service
- `remaining_capacity` can never go below zero because check-in is refused once `attendee_count == capacity` (Property 8 and Requirement 5.3)
- Do not start any long-running process from within tasks; run `uvicorn` and `pytest` manually in the terminal

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3"] },
    { "id": 2, "tasks": ["3.1", "3.2", "3.3"] },
    { "id": 3, "tasks": ["4.1", "4.2", "4.3"] },
    { "id": 4, "tasks": ["5.1", "5.2"] },
    { "id": 5, "tasks": ["7.1", "8.1", "9.1", "9.2", "10.1"] },
    { "id": 6, "tasks": ["7.2", "7.3", "8.2", "8.3", "8.4", "8.5", "8.6", "8.7", "9.3", "9.4", "10.2"] }
  ]
}
```
