# Booking e-mail automation

Asks the park whether bungalow C14 is free when a booking request comes in, tells
Henning and Evelien what the park answered, and sends the park the receipt once the
guest has paid. Background and setup steps: [`docs/auto-plan-2.md`](../docs/auto-plan-2.md).

## Develop

```
uv sync
uv run pytest        # prompt tests call Claude Haiku if ANTHROPIC_API_KEY is set, else skip
```

After changing dependencies, refresh the file the deployments install from:

```
uv export --no-dev --no-emit-project --no-hashes -o requirements.txt
```

## Deploy

Deployments clone the branch named in `prefect.yaml` from GitHub, so push first.

```
uv run prefect cloud login
uv run prefect work-pool create bospark-managed --type prefect:managed
uv run prefect deploy --all
```

Then create one webhook per event in Prefect Cloud, with this template and the event
names `c14.email.booking_request`, `c14.email.werelt_reply` and
`c14.email.payment_confirmation`:

```
{
  "event": "c14.email.booking_request",
  "resource": {"prefect.resource.id": "c14.email"},
  "payload": {{ body | tojson }}
}
```

## Dry run

Start a run with `dry_run` set to true: mail meant for the park goes to
bosparkc14@proton.me, and bookings are kept under `bookings/test/`. The `email`
parameter is the JSON the webhook receives:

```
{"payload": {"From": "...", "Subject": "...", "Date": "...", "Message-Id": "...", "body-html": "..."}}
```
