# Booking platform integration

Proposed production boundary for a fictional repair service. Dashed connections below require a booking adapter and a telephony provider. The demo works by text. As an option, [backend/phone.py](../backend/phone.py) connects an Exotel test number to the call routes. It rings one allowed test number when an operator presses Call, and can answer calls from that number. It never dials the fictional customers.

```mermaid
flowchart LR
    P[Booking platform] -. visit and availability events .-> A[Booking adapter]
    A -. versioned upserts .-> F[FastAPI]
    T[Telephony provider] -. keypad, speech or timeout .-> A
    F --> G[LangGraph]
    G --> B[Scheduling policy]
    B --> D[(PostgreSQL)]
    D --> O[Outbox worker]
    O --> M[(MongoDB)]
    O -. booking decisions .-> A
    A -. conditional reservation .-> P
    F --> W[Dashboard via WebSocket]
```

| Boundary | Contract and recovery |
| --- | --- |
| Import | A nightly adapter reads visits for tomorrow and the day after, technician availability and waiting list in Asia/Kolkata. Proposed `POST /webhooks/bookings` receives changes. Verify the sender signature and timestamp, persist a unique event ID before acknowledging, ignore old versions and reconcile gaps against the platform. |
| Conversation | Check consent and opt-out before dialing. Map the provider call ID to a visit. Proposed `POST /webhooks/calls` translates keypad, consented transcripts or timeout into the existing `/api/calls/start` and `/api/calls/respond` requests. Use the saved version. On 409, reread the call and discard duplicates. |
| Reservation | The platform owns final availability. Submit a conditional `PUT /reservations/{visit_id}` with the platform version and a visit/version idempotency key. Acknowledge confirmation and promote a waiter only after acceptance. On conflict, retain the old reservation, refresh availability and queue review. Reconcile unknown outcomes by key before retrying. |
| Storage | PostgreSQL holds customers, visits, technicians, schedule, waiting_list, call_sessions, call_responses and escalations. The transaction enforces a unique technician/date/hour and records mongo_outbox. MongoDB stores call_events by visit and version. Use a separate delivery record for platform requests. Retry temporary failures with backoff and flag repeated failures for an operator. |

| If this fails | What happens |
| --- | --- |
| Booking platform | Keep the old reservation, retry with the same key, then queue human review. |
| Telephony or no answer | Record the outcome and open a follow-up. Never retry after an opt-out. |
| Groq | Local rules read the reply. Unclear replies go to a human. |
| PostgreSQL | Nothing is saved or confirmed. The customer's reply can be sent again. |
| MongoDB | Documents wait in the outbox and are delivered later. |

Limit access by operator role. Keep provider credentials server-side. Redact personal details before tracing and set transcript retention with the service owner. On reconnect, the dashboard reloads current state. A multi-worker deployment would need shared event delivery.
