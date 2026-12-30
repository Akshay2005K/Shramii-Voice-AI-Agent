# DoorStepAI operator pilot

This release covers tomorrow's visits for one service organisation. A customer can move to the day after. Operators enter replies manually. The optional phone line rings one test number and is not meant for real customers. There is no automatic synchronisation to another booking platform. A confirmed or cancelled visit changes the pilot database. Use fictional data for staging.

## Staff workflow

1. Open **Reviews**. Urgent appliance issues appear first, followed by oldest cases.
2. Press **Review case**. This assigns the case to you and opens it with the transcript. **Back to reviews** returns to the list and keeps the case with you. An operator can read another operator's case but cannot close it.
3. Write what you did, without copying customer details, and press **Mark as done**. To hand the case back, press **Leave for someone else**. Closing a review does not cancel a visit, modify the schedule or lift an opt-out.
4. Expand **Review history** in the case or the visit to check the last 100 transitions. PostgreSQL keeps the full event history, and operator actions on calls are keyed by visit and version. The demo shares one fictional operator identity and forgets in-memory changes on restart.

## Deployment boundary

Use a separate staging host and database pair. The operator profile refuses the local demo PostgreSQL password, demo date rolling, memory mode, wildcard origins and enabled LangSmith tracing. Never route traffic directly to Uvicorn or expose the development launcher. Run one API worker because socket subscriptions, snapshots and request limits are process-local.

The [Compose profile](../deploy/compose.yaml) builds the React client and serves it behind [Caddy](../deploy/Caddyfile). Caddy verifies operator passwords and replaces identity headers on both HTTP and WebSocket requests. Keep the container network private. Provision a unique operator name per staff member. Reserve the name `system`. See [Caddy authentication](https://caddyserver.com/docs/caddyfile/directives/basic_auth).

Provide the following through the staging host's secret manager. Do not use an operator credential as the gateway token.

| Setting | Value |
| --- | --- |
| SHRAMII_HOST | DNS hostname without scheme, with HTTPS available |
| SHRAMII_OPERATOR_FILE | Absolute path outside the checkout to a read-only file with one username and bcrypt hash per line, separated by a space. Generate each hash using interactive `caddy hash-password` |
| SHRAMII_GATEWAY_TOKEN | Random URL-safe token, e.g. output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| DATABASE_URL | Dedicated empty PostgreSQL database with TLS and schema migration privileges |
| MONGODB_URI | Separate authenticated MongoDB database URI with TLS and a database name |
| SHRAMII_ALLOW_GROQ | Leave at 0 and omit GROQ_API_KEY for local rules. Set to 1 with a server-only key only after approving external processing of transcripts and audio |

## Stage a dispatch day

Run these commands from the repository root on a Linux staging host. Keep the gateway offline during initial import. The API first creates the schema. Wait for a healthy status before stopping it.

```sh
docker compose -f deploy/compose.yaml config --quiet
docker compose -f deploy/compose.yaml build
docker compose -f deploy/compose.yaml run --rm --no-deps --entrypoint caddy gateway validate --config /etc/caddy/Caddyfile
docker compose -f deploy/compose.yaml up -d --wait api
docker compose -f deploy/compose.yaml stop api
```

Create a private JSON file outside the repository. Replace the date with tomorrow in Asia/Kolkata. Visit IDs use SR-1000 through SR-1999. SR-2001 through SR-2999 are reserved for waitlist promotions. Hours are 9, 11, 14 and 16. Waiting list order is first in, first out. A customer can move to the day after the roster's date. Include that visit when you prepare the next day's roster, because each board is imported once and starts empty.

```json
{
  "service_date": "YYYY-MM-DD",
  "technicians": [{"id":"T1","name":"Demo technician"}],
  "bookings": [{"id":"C1","name":"Demo customer","area":"Jayanagar","appliance":"Fan","language":"English","visit_id":"SR-1001","technician_id":"T1","hour":9}],
  "waiting": [{"id":"C2","name":"Demo waiter","area":"BTM","appliance":"Pump"}]
}
```

Validate the input first. The second command commits one transaction and refuses to replace an existing board.

```sh
docker compose -f deploy/compose.yaml run --rm -T api python -m backend.import_roster < /private/roster.json
docker compose -f deploy/compose.yaml run --rm -T api python -m backend.import_roster --apply < /private/roster.json
docker compose -f deploy/compose.yaml up -d --wait
```

## Before widening access

- Verify authentication from an anonymous browser and two individual accounts. Test simultaneous claims, reconnect, restart, note retention, duplicate bookings and contact suppression. Confirm no secret appears in the client bundle.
- Monitor internal `/api/health` for liveness and `/api/ready` for dependency health. Readiness returns 503 if either database cannot respond or at least 1,000 events await delivery. Monitor backlog growth, errors and the age of urgent cases. The outbox retries up to 100 records per batch.
- Keep a PostgreSQL backup and test restoring both databases in isolation before upgrading. Stop writes before rollback. Restore a compatible schema and image together. Never delete volumes as a recovery step.
- Operator write limits are 60 requests per minute and a separate 10 uploads per minute. Add network-level login throttling and identity lifecycle controls before broader access. Use a managed identity provider for MFA and operator offboarding.
- Validate retention and deletion rules, customer consent, vendor processing, actual service policies, escalation staffing and disaster recovery before using customer data. This pilot still uses the fictional price catalogue. Multi-day intake, external booking reconciliation, supervisor reassignment and telephony require further work.
