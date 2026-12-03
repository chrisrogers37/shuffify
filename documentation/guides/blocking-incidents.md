# Blocking incidents and #123 release evidence

The app emits an INFO JSON event for the first blocking failure in each
15-minute incident window. Any Flask 5xx response is eligible, including
public and anonymous responses. Sign-in, waitlist, Spotify and operation code
can report a known blocker explicitly before returning:

```python
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident

report_blocking_incident(BlockingIncident.SIGN_IN_UNAVAILABLE)
```

The hook also works in a worker with an app context. Use the fixed code
closest to the failure. An explicit report takes precedence over the generic
5xx fallback for that request. Use the hook for known blocking failures,
including those returned as non-5xx responses. Routine validation failures,
expected access denials and ordinary throttling should continue through their
existing handling. The hook takes only a fixed enum. Incident keys, event logs
and transport payloads contain only fixed codes. Existing application and
Sentry reporting have their own logging and redaction policies.

`BLOCKING_INCIDENT_ALERTS_ENABLED` defaults to false. With alerts disabled,
the app logs the first observation per code and process without accessing
Redis or calling the transport. With alerts enabled, the first process to
claim a per-code key via Redis SET NX with a 900-second expiry logs the event
and attempts to enqueue it. A later occurrence can claim a new window after
expiry. A Redis failure skips enqueue and logs `dedupe_unavailable` at most
once per code per process per window. If enqueue raises, the reporter keeps
the claim because the write may already have committed. The log records
`enqueue_failed` without exception details. A missing adapter records
`transport_unavailable`. INFO keeps these events below the app's Sentry log
capture threshold.

## Shared outbox integration

The application can bind its shared email outbox at startup with
`register_blocking_incident_transport(app, enqueue)`. The callback receives
a dictionary with exactly `event` and `incident_code`. The binding should
resolve the operator recipient from operator configuration, build the
message from fixed content, and enqueue it in an independent transaction.
An incident must never commit or roll back the caller's business transaction.
The callback runs synchronously and should use a bounded enqueue. The
existing email worker owns delivery and delivery state. The incident reporter
ships with the binding disabled and has no email sender. A process loss after
the Redis claim and before enqueue can lose that window's alert.

## Local release checks

Run from the checkout with the project test interpreter:

```sh
python -m pytest -q -rs tests/test_blocking_incidents.py tests/test_error_handlers.py \
  tests/test_sentry_init.py tests/test_sentry_egress.py \
  tests/routes/test_worker_claim_fairness.py tests/routes/test_spotify_read_limit.py
```

The worker test drains five Alice submissions and one Bob submission. It
checks that Bob runs second with either interactive admission or a scheduled
fire. The synthetic Spotify probe exercises a 200-unit account read budget,
the next-read refusal, cache behavior and isolation for another account.
The two-app shared-counter test additionally requires local `redis-server`
on PATH. These are bounded synthetic checks. They give no live throughput
or cost measurement.

Release evidence still requires an integrated shared outbox adapter, a
provider and recipient decision, a real operator receipt, and live cost
verification. Record those separately from these local checks.
