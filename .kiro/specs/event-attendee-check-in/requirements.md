# Requirements Document

## Introduction

This feature adds event attendee check-in capabilities to the FastAPI application. It allows event organizers to register events with a maximum capacity, check in attendees by ID, prevent duplicate check-ins, enforce capacity limits, and retrieve live attendance statistics — all backed by an in-memory dictionary store with no external database.

## Glossary

- **CheckIn_Service**: The FastAPI application component responsible for processing all check-in related requests.
- **Event**: A scheduled occurrence identified by a unique `event_id`, created with a defined maximum attendee capacity.
- **Attendee**: A person identified by a unique `attendee_id` who may be checked in to an Event.
- **Check-In**: The act of recording an Attendee's presence at an Event.
- **Capacity**: The maximum number of Attendees that may be checked in to a given Event.
- **Attendance_Stats**: A live summary including total checked-in count, remaining capacity, and the list of checked-in attendee IDs for an Event.
- **In_Memory_Store**: A Python dictionary held in process memory used as the sole data store; it does not persist across application restarts.

---

## Requirements

### Requirement 1: Create an Event

**User Story:** As an event organizer, I want to create an event with a maximum capacity, so that the system can enforce attendance limits during check-in.

#### Acceptance Criteria

1. WHEN a `POST /events` request is received with a non-empty `event_id` (1–100 alphanumeric or hyphen characters) and a `capacity` integer in the range 1–100,000, THE CheckIn_Service SHALL store the event in the In_Memory_Store and return HTTP 201 with a JSON body containing `event_id`, `capacity`, and `attendee_count` set to `0`.
2. IF a `POST /events` request is received with an `event_id` that already exists in the In_Memory_Store, THEN THE CheckIn_Service SHALL return HTTP 409 with a JSON error message indicating the event already exists.
3. IF a `POST /events` request is received with a `capacity` value less than 1 or greater than 100,000, THEN THE CheckIn_Service SHALL return HTTP 422 with a JSON error message indicating the capacity must be a positive integer no greater than 100,000.
4. IF a `POST /events` request is received with a missing or empty `event_id`, THEN THE CheckIn_Service SHALL return HTTP 422 with a JSON error message indicating the event ID is required.

---

### Requirement 2: Check In an Attendee

**User Story:** As an event attendee, I want to check in to an event using my attendee ID, so that my presence is recorded and counted toward the event capacity.

#### Acceptance Criteria

1. WHEN a `POST /events/{event_id}/check-in` request is received with a non-empty, non-whitespace `attendee_id` for an existing Event that has remaining capacity, THE CheckIn_Service SHALL record the Check-In in the In_Memory_Store, increment the checked-in count for the Event by one, and return HTTP 200 with a JSON body containing `attendee_id` and `event_id`.
2. IF a `POST /events/{event_id}/check-in` request references an `event_id` that does not exist in the In_Memory_Store, THEN THE CheckIn_Service SHALL return HTTP 404 with a JSON error message indicating the event was not found.
3. IF a `POST /events/{event_id}/check-in` request is received with an `attendee_id` that is already checked in to the specified Event, THEN THE CheckIn_Service SHALL return HTTP 409 with a JSON error message indicating the attendee is already checked in.
4. IF the number of checked-in Attendees for an Event equals the Event's Capacity, THEN THE CheckIn_Service SHALL return HTTP 400 with a JSON error message indicating the event is at full capacity.
5. IF a `POST /events/{event_id}/check-in` request is received with a missing, empty, or whitespace-only `attendee_id`, THEN THE CheckIn_Service SHALL return HTTP 422 with a JSON error message indicating the attendee ID is required.

---

### Requirement 3: Retrieve Live Attendance Statistics

**User Story:** As an event organizer, I want to retrieve live attendance statistics for an event, so that I can monitor check-in progress and remaining capacity in real time.

#### Acceptance Criteria

1. WHEN a `GET /events/{event_id}/stats` request is received for an existing Event, THE CheckIn_Service SHALL return HTTP 200 with a JSON body containing: a non-negative integer `checked_in_count`, a non-negative integer `remaining_capacity`, and a list `attendees` of string attendee IDs matching those recorded at check-in.
2. IF a `GET /events/{event_id}/stats` request references an `event_id` that does not exist in the In_Memory_Store, THEN THE CheckIn_Service SHALL return HTTP 404 with a JSON error message indicating the event was not found.
3. WHILE zero Attendees have been checked in to an Event, THE CheckIn_Service SHALL return a `checked_in_count` of `0`, a `remaining_capacity` equal to the Event's full Capacity, and an empty `attendees` list in the stats response.
4. THE CheckIn_Service SHALL return stats that reflect the state of the In_Memory_Store as of the moment the check-in was committed — the stats response for any `GET /events/{event_id}/stats` call made after a successful check-in SHALL include that attendee's ID in `attendees` and the updated `checked_in_count`.

---

### Requirement 4: Input Validation and Error Responses

**User Story:** As an API consumer, I want all invalid inputs to return descriptive JSON error messages with standard HTTP status codes, so that I can handle errors programmatically without ambiguity.

#### Acceptance Criteria

1. THE CheckIn_Service SHALL validate all request bodies using Pydantic models before processing any business logic.
2. WHEN a Pydantic validation error occurs, THE CheckIn_Service SHALL return HTTP 422 with a JSON body that includes a `detail` field containing a non-empty string describing which field failed validation and why.
3. THE CheckIn_Service SHALL return all error responses (4xx and 5xx) as JSON objects with at minimum a `detail` field containing a string description of the error.
4. THE CheckIn_Service SHALL use HTTP 400 for business rule violations (e.g., capacity exceeded), HTTP 404 for missing resources, HTTP 409 for conflict conditions (e.g., duplicate event or duplicate check-in), and HTTP 422 for input validation failures.
5. IF an unexpected server error occurs during request processing, THEN THE CheckIn_Service SHALL return HTTP 500 with a JSON body containing a `detail` field with a generic error message, without exposing internal stack traces or implementation details.

---

### Requirement 5: In-Memory Data Integrity

**User Story:** As a system operator, I want the in-memory store to maintain consistent state across concurrent requests within a single process lifetime, so that capacity counts and duplicate checks are always accurate.

#### Acceptance Criteria

1. IF a `POST /events` request is received with an `event_id` that already exists in the In_Memory_Store, THEN THE CheckIn_Service SHALL return HTTP 409 and SHALL NOT overwrite or modify the existing Event's data.
2. THE CheckIn_Service SHALL derive the checked-in count for an Event directly from the number of distinct `attendee_id` entries recorded in the In_Memory_Store for that Event; this count SHALL equal the size of the attendee collection and no separate counter variable SHALL be maintained.
3. THE CheckIn_Service SHALL derive remaining capacity as the Event's Capacity minus the current checked-in count at the time of each request; this value SHALL never be less than zero.
