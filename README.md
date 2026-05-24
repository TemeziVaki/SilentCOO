# Invisible COO

AI-powered inbox triage and daily morning briefing for Finnish small business owners.

The agent reads your Gmail, classifies each message in Finnish, drafts replies for the
important ones (you press Send), labels and optionally archives routine mail, and emails
you a clean HTML briefing every morning that includes today's calendar.

**Safety first.** No email is ever sent automatically. Every LLM call is logged. Archive
and mark-read are opt-in per category.

---

## Architecture

```
project-root/
├── app/
│   ├── main.py               # FastAPI app entry
│   ├── config.py             # pydantic-settings
│   ├── db.py                 # SQLAlchemy models + session
│   ├── gmail/
│   │   ├── client.py         # Gmail API wrapper (OAuth, history sync, drafts, labels)
│   │   └── types.py          # Email / DraftSpec dataclasses
│   ├── calendar/
│   │   └── client.py         # Google Calendar read-only
│   ├── pipeline/
│   │   ├── router.py         # langgraph: fetch → classify → decide → draft → act
│   │   ├── classifier.py     # GPT-4o-mini intent classification
│   │   ├── drafter.py        # Claude Finnish-language response drafting
│   │   ├── actions.py        # Side effects: drafts, labels, archive
│   │   └── llm.py            # litellm wrapper + DB-backed audit log
│   ├── briefing/
│   │   ├── generator.py      # Compile briefing context
│   │   ├── templates/
│   │   │   └── briefing.html.j2
│   │   └── sender.py         # Send via Resend
│   ├── webhook/
│   │   └── google.py         # Gmail push handler
│   └── worker.py             # APScheduler background tasks
├── alembic/                  # DB migrations
├── tests/                    # pytest smoke tests
├── docker-compose.yml        # Postgres + Redis + app + worker
├── Dockerfile
├── requirements.txt
├── .env.example
└── README.md
```

### Pipeline (per email)

```
        ┌──────────┐   ┌────────────┐   ┌─────────┐   ┌──────────┐   ┌──────┐
inbox ─▶│  fetch   │──▶│  classify  │──▶│ decide  │──▶│  draft   │──▶│ act  │
        └──────────┘   └────────────┘   └─────────┘   └──────────┘   └──────┘
                                            │              │
                                            ▼              ▼
                                       label+log    create Gmail draft
                                                    (TÄRKEÄ / KYSELY)
```

The pipeline is a `langgraph` state machine; nodes share a `TriageState` dict.

### Categories (Finnish)

| Code        | Meaning                                                | Action                          |
|-------------|--------------------------------------------------------|---------------------------------|
| `TARKEA`    | Needs owner attention (clients, invoices, contracts)   | Label `COO/Tärkeä` + draft reply |
| `KYSELY`    | New business inquiry                                   | Label `COO/Tärkeä` + draft reply |
| `KALENTERI` | Meeting / scheduling                                   | Label `COO/Tärkeä`, no draft     |
| `RUTIINI`   | Newsletter / receipt / automated                       | Label `COO/Rutiini` + `COO/Hoidettu`, optional archive |
| `ROSKAPOSTI`| Spam                                                   | Label `COO/Rutiini`             |

---

## Setup

### 1. Google Cloud Console

1. Create a new project (or reuse one).
2. **Enable APIs**: Gmail API + Google Calendar API.
3. **OAuth consent screen**: choose **Internal** if you have Google Workspace;
   otherwise External + add your address to test users.
4. **Create OAuth 2.0 client (Web application)**:
   - Authorized redirect URI: `http://localhost:8000/auth/google/callback`
     (add your VPS URL too once deployed).
5. Copy **Client ID** and **Client Secret** into `.env`.
6. Required scopes:
   - `https://www.googleapis.com/auth/gmail.modify`
   - `https://www.googleapis.com/auth/calendar.readonly`
   - `openid email profile`

### 2. Provider keys

Add to `.env`:

- `OPENAI_API_KEY` — for GPT-4o-mini classifier
- `ANTHROPIC_API_KEY` — for Claude drafter
- `RESEND_API_KEY` — for sending the briefing email (verify your domain in Resend)

### 3. Environment file

```bash
cp .env.example .env
# Fill in all the secrets and set OWNER_EMAIL / OWNER_NAME / BUSINESS_CONTEXT.
```

### 4. Build & run

```bash
docker compose up --build
```

Services:
- **postgres** (5432)
- **redis** (6379)
- **app** — FastAPI at `http://localhost:8000`
- **worker** — APScheduler (daily briefing at 07:30 Helsinki, inbox poll every 5 min)

Health check: `curl http://localhost:8000/health` → `{"status": "ok"}`

### 5. Connect your Gmail

Visit `http://localhost:8000/auth/google` in a browser. Approve the scopes. You'll
land back on a "Yhteys onnistui ✅" page. The OAuth token is persisted in Postgres
(table `oauth_tokens`).

### 6. First run

```bash
# Trigger inbox processing immediately:
curl -X POST http://localhost:8000/trigger/process-inbox

# Trigger today's briefing email immediately:
curl -X POST http://localhost:8000/trigger/daily-briefing

# Inspect your Gmail labels:
curl http://localhost:8000/me/labels
```

The worker service handles the daily 07:30 briefing automatically — no extra cron needed.

---

## Gmail push notifications (optional, real-time)

Polling every 5 minutes is the default. For real-time triage:

1. Create a Pub/Sub topic in the same Google Cloud project.
2. Grant `gmail-api-push@system.gserviceaccount.com` the **Pub/Sub Publisher** role
   on that topic.
3. Create a **push subscription** that POSTs to
   `https://your-vps.example/webhook/google/gmail`.
4. Call `users.watch` once per user to subscribe to mailbox changes
   (re-call every 7 days — Google expires watches).

The webhook handler at `/webhook/google/gmail` decodes the Pub/Sub payload and
runs the pipeline for the affected user.

---

## Safety rules (hard constraints in code)

1. **NEVER auto-send emails.** Only drafts. See `app/gmail/client.py:create_draft`.
2. **Read-only by default.** `archive()` and `mark_read()` are gated by
   `ALLOW_ARCHIVE_ROUTINE` / `ALLOW_MARK_READ_ROUTINE` env vars.
3. **All LLM calls are logged** to the `llm_calls` table — prompt, response, latency,
   token counts, errors.
4. **Rate-limited Gmail calls** — exponential backoff on 429 / 5xx
   (`_with_backoff` in `gmail/client.py`).
5. **Data stays in the EU.** Deploy on Hetzner (Finland or Germany). LLM providers
   (Anthropic, OpenAI) sit outside the EU — disclose this to your end users.

---

## Tests

```bash
pip install -r requirements.txt
pytest -q
```

The smoke tests cover: classifier prompt formatting, briefing HTML rendering with
both empty and populated state, Gmail message parser (plain + multipart),
and the reply-address extractor.

---

## Deployment to Hetzner

1. Provision a CX22 / CPX21 (Helsinki or Falkenstein).
2. `docker compose up -d --build`.
3. Put Caddy or nginx in front of port 8000 for TLS.
4. Add the public callback URL to your Google OAuth client.
5. Done — the worker keeps running, the briefing arrives at 07:30.

---

## Development

```bash
# Tail logs
docker compose logs -f app worker

# DB shell
docker compose exec postgres psql -U coo invisible_coo

# Run migrations from inside the app container
docker compose exec app alembic upgrade head

# Generate a new migration after changing models
docker compose exec app alembic revision --autogenerate -m "your message"
```
