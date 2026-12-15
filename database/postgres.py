from contextlib import closing
from datetime import date

import psycopg2

import config


def get_connection():
    return psycopg2.connect(
        host=config.DB_HOST, port=config.DB_PORT, dbname=config.DB_NAME,
        user=config.DB_USER, password=config.DB_PASSWORD, connect_timeout=5,
    )


def check_table_exists(table_name):
    with closing(get_connection()) as conn, conn.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (table_name,))
        return cursor.fetchone()[0]


def ensure_schema(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_logins (
            user_id varchar(128), device_type varchar(32),
            masked_ip varchar(256), masked_device_id varchar(256),
            locale varchar(32), app_version integer, create_date date
        )
    """)
    # A separate ledger keeps existing seven-column exercise tables compatible.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS processed_logins (
            queue_name text, message_id text,
            PRIMARY KEY (queue_name, message_id)
        )
    """)


def create_user_logins_table():
    with closing(get_connection()) as conn, conn, conn.cursor() as cursor:
        ensure_schema(cursor)


def write_to_postgres(data, message_ids=None):
    """Claim each delivery and insert its row in one transaction."""
    if message_ids is not None and len(message_ids) != len(data):
        raise ValueError("Expected one message ID per login")

    inserted = 0
    with closing(get_connection()) as conn, conn, conn.cursor() as cursor:
        ensure_schema(cursor)
        for index, record in enumerate(data):
            if message_ids is not None:
                cursor.execute("""
                    INSERT INTO processed_logins (queue_name, message_id)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                """, (config.SQS_QUEUE_NAME, message_ids[index]))
                if cursor.rowcount == 0:
                    continue

            created = record.get("create_date") or date.today()
            if isinstance(created, str):
                created = date.fromisoformat(created)
            major = int(str(record["app_version"]).split(".", 1)[0])
            cursor.execute("""
                INSERT INTO user_logins (
                    user_id, device_type, masked_ip, masked_device_id,
                    locale, app_version, create_date
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                record["user_id"], record["device_type"], record["masked_ip"],
                record["masked_device_id"], record.get("locale"), major, created,
            ))
            inserted += 1
    return inserted
