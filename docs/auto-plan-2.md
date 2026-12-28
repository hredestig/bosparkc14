# Automate booking-availability & payment-forwarding emails for the vacation home

## Context

Henning and Evelien rent out a bungalow at Bospark Garderen via two channels — Airbnb and natuurhuisje.nl. For every booking, park staff (garderen@dewerelt.nl, "Werelt") must confirm the home is actually free in their on-site calendar before the booking can be accepted, and once a guest has paid, the park needs a copy of the receipt so they know a guest is coming. Today this is done by hand. The goal is to automate the mechanical email relay using Prefect Cloud (flows triggered by webhook) and ProxiedMail (inbound-email-to-webhook). The repo currently contains only the Hugo static site (`web/`), so this is a greenfield build.

Key decisions:

- **Accepting the booking stays manual.** Airbnb/natuurhuisje have no public API for accepting, and browser-automating their logins is fragile and against ToS. The automation notifies Henning/Evelien to accept on the platform.
- **Park replies are matched via the subject.** Every availability-check email carries a unique booking reference in the subject; the park just hits Reply, so the reference survives and is parsed back out with a regex.
- **All mail goes through one paid Proton account** Henning controls. Platform emails arrive at `bosparkc14@proton.me`, which Henning and Evelien both read, so it is also where all notifications go. The automation sends from a custom-domain address on the same account via Proton SMTP (see "Sending mail").
- **Code lives in this repo**, in a new top-level `automation/` folder, separate from `web/`. Dependencies managed with uv.
- **Phase 1 is Airbnb only.** natuurhuisje support (in particular the authenticated PDF download) follows in phase 2.

## Progress (2026-12-28)

- Done: the library, the three flows, `prefect.yaml` and the tests in `automation/`. The prompts pass on all example mails with the real Claude Haiku.
- Not deployed yet. Next: setup steps 4-7, then the dry run.
- `payment_confirmation` is written but its trigger is off: there is no example of an Airbnb payment mail yet, so its sender/subject and prompt are untested.
- Also still needed: a real booking-request `.eml` (tests now use the requests quoted in the park's replies) and a real refusal from the park.

## Architecture overview

```
Airbnb / natuurhuisje / Werelt email
        │  arrives at bosparkc14@proton.me (paid Proton plan)
        ▼
   Proton auto-forward filter → ProxiedMail address
        │  ProxiedMail routing rules by sender/subject, POST parsed email as JSON
        │  (authenticated with a Prefect service-account token)
        ▼
   Prefect Cloud Webhook  →  Automation  →  deployment run
        │
        ▼
   Prefect flow (one of three, below), on a Prefect Managed (serverless) work pool
        │
        ├─ state: S3 (one JSON object per booking)
        ├─ LLM: Claude Haiku via Anthropic API
        └─ outbound mail: Proton SMTP (smtp.protonmail.ch) from info@bosparkc14.nl
```

## Booking lifecycle

| # | Event | Who/what | Status after |
|---|-------|----------|--------------|
| 1 | Booking request arrives from Airbnb/natuurhuisje | `booking_request` flow records it | `request` |
| 2 | Availability-check email sent to Werelt | `booking_request` flow | `request_werelt_pending` |
| 3a | Werelt replies "available" | `werelt_reply` flow; notifies Henning/Evelien to accept | `request_werelt_confirmed` |
| 3b | Werelt replies "not available" | `werelt_reply` flow; notifies Henning/Evelien to decline | `request_werelt_declined` |
| 3c | Werelt reply unclear | `werelt_reply` flow; notifies Henning/Evelien to read it | stays `request_werelt_pending` |
| 4 | Henning/Evelien accept on the platform (manual) | optional: platform's "reservation confirmed" email sets this | `request_confirmed` |
| 5 | Guest pays, platform sends receipt | `payment_confirmation` flow matches it to a booking | `booking_paid` |
| 6 | Receipt forwarded to Werelt (only if payment clearly succeeded; otherwise ask Henning/Evelien) | `payment_confirmation` flow | `booking_done` |

The `payment_confirmation` flow accepts bookings in `request_werelt_confirmed` or `request_confirmed`, so step 4 being recorded is not required.

No timeout/reminder logic: Werelt replies quickly in practice.

## Booking reference

Format: `BK-<check-in YYYYMMDD>-<slugified guest name>-<two-word random slug>`, e.g. `BK-20260413-jan-de-vries-whimsical-wombat`.

- Guest name made subject-safe with `python-slugify`.
- Random suffix from `coolname` (`generate_slug(2)`) to avoid collisions between same-name/same-date requests.
- Regex for parsing it back out of a reply subject: `\[(BK-\d{8}-[a-z0-9-]+)\]`.

## Flows

All three share library modules for sending mail, LLM calls, state, and source-specific parsing. Any branch that can't resolve confidently notifies Henning/Evelien (email to bosparkc14@proton.me) instead of guessing.

### 1. `booking_request`
Trigger: ProxiedMail rule matches a booking-request email from Airbnb (phase 1) or natuurhuisje (phase 2).
- Extract guest name, check-in/check-out dates and platform booking code with Claude Haiku using a structured-output schema (one prompt per source).
- Generate the booking reference, store the booking with status `request`.
- Send the Dutch availability-check email to garderen@dewerelt.nl, subject e.g. `Beschikbaarheid [BK-20260413-jan-de-vries-whimsical-wombat] — 13–20 apr 2026`.
- Status → `request_werelt_pending`.

### 2. `werelt_reply`
Trigger: ProxiedMail rule matches mail from garderen@dewerelt.nl whose subject contains `[BK-...]`.
- Regex out the reference; load the booking (not found → notify, stop).
- Claude Haiku classifies the Dutch reply as available / not available / unclear, then applies step 3a/3b/3c from the lifecycle table.

### 3. `payment_confirmation`
Trigger: ProxiedMail rule matches the platform's payment receipt email (exact senders/subjects taken from the saved examples in `tests/data/`).
- Extract guest name, dates and payment status with Claude Haiku; match against bookings in `request_werelt_confirmed`/`request_confirmed`. Not exactly one match, or payment status not clearly successful → notify Henning/Evelien, stop.
- Status → `booking_paid`.
- **Airbnb (phase 1):** forward the receipt to garderen@dewerelt.nl (see open item on raw MIME).
- **natuurhuisje (phase 2):** download the receipt PDF (needs natuurhuisje auth — open item) and send it as an attachment.
- Status → `booking_done`.

## Sending mail

Decision: **Proton SMTP submission with an SMTP token.**

- Proton SMTP tokens only work for custom-domain addresses, so a custom domain is added to the paid Proton plan and an address such as `info@bosparkc14.nl` is created in the same Proton account.
- Outbound mail (availability checks to Werelt, forwarded receipts, notifications to Henning/Evelien) is sent from that address via `smtp.protonmail.ch:587` (STARTTLS), with the address as username and the SMTP token as password.
- Werelt's replies go to `info@bosparkc14.nl`, land in the same Proton account, and are auto-forwarded to ProxiedMail like everything else.
- Notifications are addressed to `bosparkc14@proton.me`, which Henning and Evelien both read.
- Rejected alternatives: Proton Bridge can't run on a serverless pool; Proton has no official public sending API, and unofficial clients are fragile (CAPTCHA/2FA, breaking changes).

## State storage

One JSON object per booking in a private S3 bucket: `s3://<bucket>/bookings/<booking-ref>.json`.

- No size limit problem, costs effectively nothing at this volume.
- One object per booking means flows almost never write the same key at once. For the remaining case, use S3 conditional writes (`If-Match` on the ETag) and retry on conflict.
- `payment_confirmation` lists `bookings/` and filters by status/dates — fine for a few dozen objects a season.
- AWS credentials in a Prefect `AwsCredentials` block (`prefect-aws`), scoped by IAM to that bucket only.

## Repo layout

```
automation/
  src/
    c14/
      __init__.py
      flows/
        booking_request.py
        werelt_reply.py
        payment_confirmation.py
      lib/
        email_client.py     # outbound mail via Proton SMTP (smtplib, STARTTLS, SMTP token)
        llm.py              # Claude Haiku: field extraction + reply classification
        state.py            # S3-backed booking store (get/put/list, conditional writes)
        reference.py        # booking reference generation/parsing (slugify + coolname)
        parsers.py          # source-specific prompts/helpers (airbnb, natuurhuisje)
        templates.py        # Dutch email texts to Werelt, notification texts
  tests/
    data/                   # anonymized .eml examples (made by scripts/anonymize_eml.py)
      raw/                  # real exports + replacements.json, git-ignored
      airbnb_booking_request.eml           # still needed
      airbnb_payment_confirmation.eml      # still needed
      natuurhuisje_booking_request.eml     # phase 2
      natuurhuisje_payment_confirmation.eml  # phase 2
      werelt_reply_available_1..4.eml      # Airbnb requests, park says yes
      werelt_reply_available_natuurhuisje.eml
      werelt_reply_conditional.eml         # "available, provided the other option falls through" -> unclear
      werelt_reply_negative.eml            # still needed
      airbnb_guest_message_*.eml           # guest chat messages (express@airbnb.com): must NOT trigger a flow
    test_reference.py
    test_parsers.py         # calls Claude Haiku for real; skipped if ANTHROPIC_API_KEY unset
    test_flows.py           # flows run directly on test data; mail + S3 mocked, LLM mocked
  prefect.yaml              # entrypoints like src/c14/flows/booking_request.py:booking_request
  pyproject.toml            # package c14, src layout
  uv.lock
  README.md
```

## Setup steps (in order)

1. **Sending route**: add the custom domain to Proton (DNS: MX, SPF, DKIM, DMARC as Proton instructs), create `info@bosparkc14.nl`, generate an SMTP token for it, and verify a test mail sends from a local script.
2. **S3**: create the private bucket `bosparkc14-bookings` (eu-central-1, versioning on, public access blocked) and an IAM user `prefect-bookings` whose only permission is reading/writing/listing `bookings/` in that bucket. Its access key goes into the Prefect `AwsCredentials` block. (An IAM role is not usable here: Prefect Managed runs outside AWS and has nothing to assume a role with.)
3. **Prefect Cloud workspace + secrets/blocks**: create the workspace; store the credentials as blocks with `automation/scripts/setup_prefect_blocks.py`: `secret/smtp-credentials`, `secret/anthropic-api-key`, `aws-credentials/bookings-s3`. No git token is needed: the repo is public.
4. **Deploy**: create the Prefect Managed (serverless) work pool `bospark-managed`. `prefect.yaml` pull steps: `git_clone` of `github.com/hredestig/bosparkc14`, branch `plan-auto` (public, no credentials; the GitLab repo has no `automation/` folder), then install the `automation/` package and its dependencies (pinned from `uv.lock`, e.g. via an exported requirements file). Deploy the three flows with `prefect deploy`.
5. **Prefect webhooks + automations**: one webhook per event type, each with an automation that triggers the matching deployment and passes the parsed email as parameters. Require a Prefect service-account token on the webhooks.
6. **ProxiedMail**: create the account; check it can send the service-account token as an `Authorization` header and whether its payload includes the raw MIME message (open items). Define routing rules:
   - Airbnb booking-request notification (`automated@airbnb.com`, subjects like "Lopend: boekingsaanvraag …" / "Lopend: Reserveringsaanvraag …") → `booking_request` webhook (source=airbnb). Questions from guests who have not booked ("Aanvraag voor …", same sender) are not sent to the park. Guest chat messages from `express@airbnb.com` ("RE: Reservation for …") arrive at the same moment as each request and must not match.
   - Airbnb payment-receipt sender → `payment_confirmation` webhook (source=airbnb)
   - garderen@dewerelt.nl with `[BK-` in subject → `werelt_reply` webhook
   - (phase 2) natuurhuisje equivalents
7. **Proton**: add a filter on bosparkc14@proton.me that auto-forwards those senders to the ProxiedMail address (keeping the original in the inbox).
8. **Test data & tests**: save the existing example emails as anonymized `.eml` files in `tests/data/`; write the tests listed above.
9. **Dry run, then live**: run each deployment manually with a test-data payload; then one real Airbnb booking end-to-end, watching flow-run logs, before dropping the manual process.

## Verification

- `uv run pytest` in `automation/` — reference/parsing/classification tests pass; flows produce the expected status transitions and outbound mail with mail and S3 mocked.
- `prefect deployment run ...` with test-data payloads produces the expected emails/notifications.
- One real booking cycle on Airbnb (phase 1), later on natuurhuisje (phase 2).

## Open items to investigate

- **ProxiedMail payload** (proxiedmail.com): its docs show parsed fields (`Subject`, `From`, `Message-Id`, `body-html`, ...) and no raw MIME, so the receipt is forwarded as a new message with the original HTML body.
- **ProxiedMail routing**: its docs mention no routing rules. Without them, use one proxy address per webhook and let Proton's forwarding filters choose. The flows check sender and subject themselves and ignore anything else.
- **ProxiedMail auth header** (not mentioned in its docs): can it attach a custom `Authorization` header for the Prefect service-account token? If not, an alternative for securing the webhook is needed.
- **Proton forwarding**: confirm the original `From` is still visible to ProxiedMail after Proton auto-forwarding, since routing rules match on sender.
- **natuurhuisje PDF download** (phase 2): how to authenticate to fetch the receipt PDF.

## Risks

- LLM misparses: every unresolved branch notifies rather than guesses.
- Platform email formats change: refresh `tests/data/` periodically; parse failures alert rather than fail silently.
