# 📨 Login events from SQS to PostgreSQL

![Python](https://img.shields.io/badge/Python-Boto3-285780?logo=python&logoColor=white) ![LocalStack](https://img.shields.io/badge/LocalStack-SQS-92430D) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-336791?logo=postgresql&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-Compose-135D83?logo=docker&logoColor=white)

[Try the example](#try-the-example) · [Architecture](#architecture) · [Run locally](#run-locally) · [Tests](#tests) · [Trade-offs](#trade-offs)

## Project overview

A login can reach PostgreSQL twice if a worker crashes after committing a batch but before it deletes the SQS messages. This Python worker remembers which messages it has stored, so a retry can finish the job without counting the same delivery twice.

## Results and demonstration

### Try the example

The [sample login](examples/login.json) comes from an Android device running version `2.4.1`. Analysts can group logins by device without storing the original device ID or IP address in the destination table.

| Delivery | Message ID | Rows added | Total logins |
| :--- | :--- | ---: | ---: |
| First login | `A` | 1 | 1 |
| Retry after an acknowledgment failure | `A` | 0 | 1 |
| Another login with the same body | `B` | 1 | 2 |

This is the expected behavior of the [replay test](tests/test_pipeline.py). To run that example on Linux with Python 3.12, start at the repository root as a regular user.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
PYTHONPATH=tests python -m unittest test_pipeline.PipelineTests.test_replay_and_distinct_messages -v
```

The test starts a temporary PostgreSQL cluster, checks each insert count, then removes the cluster. A successful run ends in `OK`.

## System architecture

### Architecture

```mermaid
flowchart TD
    Q["LocalStack • SQS login queue"] -->|Up to 10 messages| W["Python worker"]
    W --> H["Hash IP and device ID"]
    subgraph TX["One PostgreSQL transaction per batch"]
        H --> K{"New queue and message ID?"}
        K -->|Yes| I["Insert login"]
        K -->|Already stored| S["Skip duplicate"]
        I --> C["Commit batch"]
        S --> C
    end
    C --> A["Delete messages from SQS"]
    classDef source fill:#854708,color:#fff,stroke:#cf8635
    classDef process fill:#155683,color:#fff,stroke:#509ac4
    classDef result fill:#126052,color:#fff,stroke:#44aa92
    class Q source
    class W,H,K process
    class C,A result
```

The [queue client](aws/sqs.py) passes the message IDs and a deletion callback to the [worker](main.py). The [database writer](database/postgres.py) records each new ID and login in the same transaction. A failed batch rolls back both writes. A failed deletion leaves the committed IDs available for the next attempt.

## Technology stack

### Tech stack flow

![SQS · LocalStack to Python · boto3 to PostgreSQL to SQS · LocalStack](docs/tech-stack-flow.svg)

## Data modeling

| Input | Stored value | Example |
| --- | --- | --- |
| Queue name and SQS message ID | Composite primary key in `processed_logins` | One claim per delivery identity |
| `device_id`, `ip` | `masked_device_id`, `masked_ip` | Two 64-character SHA-256 digests |
| `app_version` | Integer major version | `2.4.1` → `2` |
| `create_date` | Date, defaulting to the worker’s local day | `2025-01-15` |
| `user_id`, `device_type`, `locale` | Original values in `user_logins` | `demo-42`, `android`, `en_US` |

The separate ledger preserves the original seven-column login table. Existing rows have no historical message IDs, so deduplication starts with the first delivery processed by this version.

## Getting started

### Run locally

This project builds on the Fetch Rewards data engineering exercise. The [Compose file](docker-compose.yml) uses its preloaded LocalStack and PostgreSQL images. Use Docker Compose v2 with ports 4566 and 5432 free.

```bash
docker compose up -d localstack postgres
docker compose exec postgres pg_isready -U postgres
docker compose exec localstack awslocal sqs list-queues
```

Wait for PostgreSQL to accept connections and for `login-queue` to appear. Run one batch.

```bash
docker compose run --rm --build app
```

The worker polls for up to 20 seconds. A successful nonempty run logs received, inserted, and skipped counts. Run it again for the next batch. If the queue is empty, the worker exits before creating tables.

#### Verify the output

After a nonempty batch, check the stored records without displaying identifiers.

```bash
docker compose exec postgres psql -U postgres -d postgres -c "
SELECT device_type, app_version, count(*) AS logins,
       count(*) FILTER (WHERE length(masked_ip) = 64
                         AND length(masked_device_id) = 64) AS valid_lengths
FROM user_logins
GROUP BY device_type, app_version
ORDER BY logins DESC;"
```

For a clean run, `valid_lengths` should equal `logins` in each group. This checks digest length only. The tests also compare the actual hashes against the fixture.

Stop the local services with `docker compose down`.

<details>
<summary>Run the worker directly from Python</summary>

With the two services running, activate the virtual environment and run `python main.py`. The [configuration](config.py) reads environment variables at startup.

| Setting | Host default |
| --- | --- |
| `SQS_ENDPOINT` | `http://localhost:4566` |
| `SQS_QUEUE_NAME` | `login-queue` |
| `DB_HOST`, `DB_PORT` | `localhost`, `5432` |
| `DB_NAME`, `DB_USER` | `postgres`, `postgres` |
| `DB_PASSWORD` | Local exercise password from Compose |

Compose overrides the hostnames for container networking. The queue client uses local test credentials.

</details>

## Testing

### Tests

With the development dependencies installed, run the full suite.

```bash
python -m unittest discover -s tests -v
```

| Coverage | What the tests check |
| --- | --- |
| Worker | Hashes match, input survives, empty polls exit, acknowledged messages disappear, failed writes leave messages alone |
| Database | Replay skips a prior ID, distinct IDs survive, invalid dates roll back the entire batch |
| Commit boundary | A second database connection sees the committed row before a simulated acknowledgment failure |

Moto simulates SQS. The database tests use an isolated PostgreSQL process through pgserver. They require permission to open a local socket. To run only the worker tests, use `PYTHONPATH=tests python -m unittest test_pipeline.WorkerTests -v`.

## Limitations and future enhancements

### Trade-offs

- **Delivery identity.** A producer can submit the same logical event twice under different message IDs. Deduplicating that case requires a stable event ID from the producer.
- **Batch failures.** One malformed event can repeatedly delay valid neighbors. A dead-letter queue and per-message validation would isolate those failures.
- **Privacy.** The [hashes](utils/pii_masking.py) are repeatable and predictable IPs can be guessed. User IDs remain visible. Use synthetic events for this local exercise.
- **Retention.** The ledger grows with every unique message. A cleanup policy must cover the full replay window. The worker uses a 30-second visibility timeout.

---

[Shubham Gupta](https://github.com/ShubhamGupta19) · [Report an issue](https://github.com/ShubhamGupta19/ETL-SQS-to-Postgres-Fetch/issues)
