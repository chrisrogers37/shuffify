# Blocking incidents and #123 release evidence

The app observes Flask 5xx responses, including public and anonymous
responses. It also reports known blockers that use another response status,
including Google sign-in and Spotify authorization failures. The operation
worker reports an unconfirmed creation or target outcome, or a terminal
attention state after it dispatched a write.

Call the hook from a request or worker with an app context:

```python
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident

report_blocking_incident(BlockingIncident.SIGN_IN_UNAVAILABLE)
```

An explicit report takes precedence over the generic 5xx fallback in the
same request. Use the closest fixed incident code for a known blocker.
Routine validation failures, expected access denials and ordinary
throttling continue through their existing handling. Incident records and INFO
JSON logs contain only fixed codes, delivery state and database-generated
metadata. The email contains a fixed subject and body with the incident code.

## Queue and delivery

`BLOCKING_INCIDENT_ALERTS_ENABLED` defaults to false. While disabled, the
first event per code is logged in each process in a rolling 15-minute
window. With alerts enabled, the database serializes checks per code and
commits the first pending intent in an independent transaction. Redis is
outside this path. After a database error, the app preserves the request
or worker outcome and logs `enqueue_failed` without exception details.
A subsequent incident can retry enqueue. Existing diagnostic and Sentry
logging policies apply independently.

Operator alerts keep their own privacy-safe queue rows and use the same
`EmailMessage` and `get_email_transport()` adapter as waitlist email. Set the
recipient with `BLOCKING_INCIDENT_OPERATOR_EMAIL`. With alerting enabled and a
shared transport configured, the operation worker's email thread drains up to
five alerts about every 30 seconds. To drain by hand, run
`flask drain-incident-alerts --limit 25`. Draining leaves pending rows intact
while alerting, the recipient, or the transport is disabled. The command
reports counts only. A delivery claim is persisted as
`unknown` before contacting the adapter. A confirmed adapter return is
recorded as `sent`. A process crash, provider exception, or uncertainty
persisting the receipt leaves an unknown outcome for operator review. The
drain processes pending rows only, so an unconfirmed attempt cannot be
automatically replayed.

## Local release checks

Run from the checkout with the project interpreter:

```sh
python -m pytest -q -rs tests/test_blocking_incidents.py tests/test_error_handlers.py \
  tests/test_sentry_init.py tests/test_sentry_egress.py \
  tests/services/operations/test_asset_process_recovery.py \
  tests/routes/test_worker_claim_fairness.py tests/routes/test_spotify_read_limit.py
```

The process recovery test kills a worker immediately after a synthetic
Spotify creation and checks that recovery queues an incident without
repeating the POST. The fairness test checks that Bob runs second while
Alice has five queued submissions, with interactive and scheduled Bob
cases. The Spotify load probe exercises the 200-unit account read budget,
next-read refusal, cache behavior and another account's isolation. The
two-app shared-counter case requires local `redis-server` on PATH.

Release evidence still requires a provider and operator recipient decision,
a running worker to drain the queue, a real operator receipt, and live cost
verification.
