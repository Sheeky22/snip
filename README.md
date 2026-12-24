# Snip URL Shortener

Snip is a multi-tenant URL shortener with company workspaces and role-based member management. It supports password sign-in with verification codes, Google sign-in, invitations, workspaces, expiring and trashable links, temporary sharing, QR codes, Redis-backed redirects and rate limits, click reporting, emails, and in-app notifications.

The frontend is React, TypeScript, Vite, and Tailwind CSS. The API is FastAPI with SQLModel and PostgreSQL. RabbitMQ carries asynchronous jobs and events to dedicated workers, while Redis accelerates redirects and API rate limiting.

## Features

- Company workspaces with members, coordinators, and admins
- OTP login, password reset, invitations, and Google OAuth
- Short links with expiry, click limits, trash/restore, QR codes, and temporary shares
- Redis redirect caching and sliding-window rate limits
- Batched click persistence through RabbitMQ
- Scheduled permanent deletion of links that remain in Trash
- CSV and PDF reports with queued builds and status polling
- RabbitMQ email delivery with retries and dead-letter queues
- In-app notifications and per-user delivery preferences
- Traffic-limit, report-ready, share-expiry, link-change, and member-disable events

## Requirements

- Python 3.9 or newer
- [uv](https://docs.astral.sh/uv/) for backend dependencies
- Node.js and npm
- Docker, for local infrastructure containers
- PostgreSQL
- Redis
- RabbitMQ
- MinIO or another S3-compatible object store
- A local SMTP catcher such as Mailpit or MailHog
- Google OAuth credentials if using Google sign-in

## Start local infrastructure

Create a PostgreSQL database named `urlshortner`, or choose another name and update `DATABASE_URL`.

Start Redis:

```sh
docker run -d --name snip-redis \
  -p 6379:6379 \
  redis:7
```

Start MinIO:

```sh
docker run -d --name minio \
  -p 9000:9000 \
  -p 9001:9001 \
  -e MINIO_ROOT_USER=minioadmin \
  -e MINIO_ROOT_PASSWORD=minioadmin123 \
  -v minio_data:/data \
  pgsty/silo:latest server /data \
  --console-address ":9001"
```

MinIO’s API is at `http://localhost:9000` and its console is at `http://localhost:9001`.

Start RabbitMQ from the repository root:

```sh
docker compose up -d rabbitmq
```

RabbitMQ’s AMQP port is `5672`. The management console is at `http://localhost:15672` with `snip` / `snipdev`.

Start an SMTP catcher on port `1025`. Mailpit can also expose a web inbox:

```sh
docker run -d --name snip-mailpit \
  -p 1025:1025 \
  -p 8025:8025 \
  axllent/mailpit:latest
```

The SMTP delivery address is `localhost:1025`; the Mailpit inbox is at `http://localhost:8025`.

## Backend configuration

Create `backend/.env` from the repository root:

```dotenv
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/urlshortner
SECRET_KEY=replace-with-a-long-random-secret
OTP_PEPPER=replace-with-a-different-random-secret
CLICK_IP_HASH_SECRET=replace-with-another-random-secret
BASE_URL=http://localhost:8000
FRONTEND_URL=http://localhost:5173

REDIS_URL=redis://localhost:6379/0

RABBITMQ_URL=amqp://snip:snipdev@localhost:5672

MINIO_ENDPOINT=http://localhost:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin123
MINIO_BUCKET=snip-qr-codes
MINIO_REGION=us-east-1

# Required only for Google sign-in.
GOOGLE_CLIENT_ID=your-client-id
GOOGLE_CLIENT_SECRET=your-client-secret

# Set only when requests arrive through a trusted reverse proxy.
TRUST_PROXY=0
```

Register `http://localhost:8000/oauth/google/callback` as an authorized Google OAuth redirect URI.

Install dependencies and apply migrations:

```sh
cd backend
uv sync
uv run alembic upgrade head
```

Start FastAPI:

```sh
uv run uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

The API is available at `http://localhost:8000`; interactive documentation is at `http://localhost:8000/docs`.

Redis remains optional for availability: if it is temporarily unavailable, redirects fall back to PostgreSQL and rate-limit checks fail open. RabbitMQ is required for click, report, email, trash, and notification background processing.

## Run the background workers

Run each worker in a separate terminal from `backend/`.

### Click writer

```sh
uv run python -m workers.click_writer
```

Consumes `clicks.write`, writes click rows to PostgreSQL in batches of up to 200, and retries failed batches. Unrecoverable events are sent to `clicks.write.dlq`.

### Trash eraser

```sh
uv run python -m workers.trash_eraser
```

Consumes delayed `trash.erase` messages, permanently removes links that are still trashed after 30 days, and skips links that were restored or trashed again.

### Report builder

```sh
uv run python -m workers.report_worker
```

Consumes `reports.build`, creates CSV or PDF reports, stores them in MinIO, and updates report status for `GET /reports/{report_id}`. Build failures retry after 30 seconds, 2 minutes, and 10 minutes, then move to `reports.build.dlq` and mark the report failed. Report downloads remain available for seven days.

### Email sender

```sh
uv run python -m workers.email_worker
```

Consumes `email.send.v2` and delivers OTP, invitation, password-reset, link-share, traffic-limit, and report-ready emails through localhost SMTP. Failures retry after 10 seconds, 1 minute, and 10 minutes, then move to `email.send.dlq`.

### In-app notification worker

```sh
uv run python -m workers.notification_worker
```

Consumes application events from the `snip.events` topic exchange, stores in-app notifications in PostgreSQL, and applies notification preferences. Failures retry after 30 seconds, 2 minutes, and 10 minutes before moving to `notify.inapp.dlq`.

The email and notification listeners use separate durable queues, so each listener can retry independently. Queues are declared automatically when the API publisher or a worker starts.

## RabbitMQ topology

| Purpose | Exchange | Work queue | Retry/DLQ |
| --- | --- | --- | --- |
| Redirect clicks | `snip.clicks` | `clicks.write` | `clicks.retry`, `clicks.write.dlq` |
| Scheduled trash | `snip.trash` | `trash.erase` | `trash.erase.retry`, `trash.erase.dlq` |
| Emails | `snip.events` topic | `email.send.v2` | `email.retry.*`, `email.send.dlq` |
| In-app events | `snip.events` topic | `notify.inapp` | `notify.inapp.retry.*`, `notify.inapp.dlq` |
| Reports | default | `reports.build` | `reports.retry.*`, `reports.build.dlq` |

The RabbitMQ management console can be used to inspect queue depth, dead-letter traffic, bindings, and consumer status.

## Run the frontend

In another terminal:

```sh
cd frontend
npm install
```

Create `frontend/.env.local`:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
```

Start Vite:

```sh
npm run dev
```

Open the URL printed by Vite, normally `http://localhost:5173`.

Useful frontend commands:

```sh
npm run build
npm run lint
npm run test
npm run preview
```

## Main API areas

- Authentication and OTP: `/auth`
- Google OIDC: `/oauth`
- Invitations and password resets: `/invite`
- Member management: `/members`
- Workspaces: `/workspace`
- Links, QR codes, sharing, trash, and redirects: `/links` and `/r/{short_code}`
- CSV/PDF reports: `/reports`
- Notifications and preferences: `/notifications` and `/notification-preferences`
- Health checks: `/health/api` and `/health/db`

## Startup checklist

1. Start PostgreSQL, Redis, RabbitMQ, MinIO, and the SMTP catcher.
2. Configure `backend/.env`.
3. Run `uv run alembic upgrade head`.
4. Start the FastAPI server.
5. Start the required workers in separate terminals.
6. Configure `frontend/.env.local` and start Vite.
