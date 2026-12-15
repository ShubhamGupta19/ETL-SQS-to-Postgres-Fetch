# 📨 Login Events · SQS to PostgreSQL

![Python](https://img.shields.io/badge/Python-Boto3-285780?logo=python&logoColor=white) ![LocalStack](https://img.shields.io/badge/LocalStack-SQS-92430D) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-336791?logo=postgresql&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-Compose-135D83?logo=docker&logoColor=white)

Load a batch of login events into PostgreSQL while keeping raw IP addresses and device IDs out of the destination table. The Fetch Rewards exercise runs locally using a simulated SQS queue and a PostgreSQL container.

[Run locally](#run-locally) · [Check the result](#check-the-result) · [Read the worker](main.py)

## Message lifecycle

```mermaid
sequenceDiagram
    participant Q as LocalStack SQS
    participant W as Python worker
    participant DB as PostgreSQL
    W->>Q: Poll for up to 10 messages
    Q-->>W: JSON events and receipt handles
    W->>W: Hash identifiers and normalize fields
    W->>DB: Insert batch
    alt Transaction commits
        DB-->>W: Commit confirmed
        W->>Q: Delete acknowledged messages
    else Processing or write fails
        Note over W,Q: Unacknowledged messages become visible again
    end
```

## What gets stored?

| Incoming field | PostgreSQL value |
| --- | --- |
| `ip`, `device_id` | SHA-256 hex digests in `masked_ip` and `masked_device_id` |
| `app_version` | Integer major version, e.g. `2.4.1` becomes `2` |
| `create_date` | ISO date or the worker’s local date if missing |
| `user_id`, `device_type`, `locale` | Original values |

The [masking function](utils/pii_masking.py) produces repeatable hashes, so analysts can group repeated devices. This is pseudonymization. Predictable inputs such as IP addresses can still be guessed.

## Run locally

Use Python 3.10+, Docker Compose v2, and a POSIX shell. Start only the two infrastructure services because the [SQS client](aws/sqs.py) connects through localhost.

```bash
git clone https://github.com/ShubhamGupta19/ETL-SQS-to-Postgres-Fetch.git
cd ETL-SQS-to-Postgres-Fetch
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
docker compose up -d localstack postgres
docker compose exec postgres pg_isready -U postgres
```

Set the placeholders in [config.py](config.py) using the local values from [docker-compose.yml](docker-compose.yml).

| Setting | Local value |
| --- | --- |
| `SQS_QUEUE_NAME` | `login-queue` |
| `DB_HOST`, `DB_PORT` | `localhost`, `5432` |
| `DB_NAME`, `DB_USER` | `postgres`, `postgres` |
| `DB_PASSWORD` | The Compose service’s `POSTGRES_PASSWORD` |

Wait for the services to finish starting. Run `python main.py` once per batch. An empty poll can take 20 seconds.

## Check the result

After a successful nonempty batch, check the destination without printing identifiers.

```bash
docker compose exec postgres psql -U postgres -d postgres -c "
SELECT count(*) AS rows_loaded,
       count(*) FILTER (WHERE length(masked_ip) = 64
                         AND length(masked_device_id) = 64) AS valid_lengths
FROM user_logins;"
```

On a clean database, both counts should match and be positive. Run `docker compose down` when finished.

## Delivery tradeoffs

The worker acknowledges messages after [PostgreSQL commits](database/postgres.py). If the worker stops between commit and acknowledgment, or processing exceeds the 30-second visibility timeout, a message may be delivered twice. The table has no unique event key. A durable event ID with a uniqueness constraint would make retries safer.
