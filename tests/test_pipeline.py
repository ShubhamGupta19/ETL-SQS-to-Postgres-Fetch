"""Exercise the worker with Moto SQS and an isolated PostgreSQL cluster."""
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import boto3
from moto import mock_aws
import pgserver
import psycopg2

import config
import main
from database import postgres
from utils.pii_masking import mask_pii_data

EVENT = json.loads((Path(__file__).parents[1] / "examples/login.json").read_text())


class WorkerTests(unittest.TestCase):
    def test_masking_preserves_input(self):
        original = EVENT.copy()
        row = mask_pii_data([original])[0]
        self.assertEqual(original, EVENT)
        for key in ("ip", "device_id"):
            self.assertNotIn(key, row)
            self.assertEqual(row["masked_" + key], sha256(EVENT[key].encode()).hexdigest())

    @patch("main.sqs.receive_batch")
    def test_empty_queue(self, receive):
        receive.return_value = ([], [], None)
        self.assertEqual(main.main(), 0)

    @mock_aws
    @patch.object(config, "SQS_ENDPOINT", None)
    @patch.object(config, "SQS_QUEUE_NAME", "test-logins")
    @patch("main.postgres.write_to_postgres")
    def test_success_deletes_message(self, write):
        client = boto3.client("sqs", region_name="us-east-1")
        url = client.create_queue(QueueName=config.SQS_QUEUE_NAME)["QueueUrl"]
        sent = client.send_message(QueueUrl=url, MessageBody=json.dumps(EVENT))
        write.return_value = 1
        self.assertEqual(main.main(), 1)
        write.assert_called_once_with(mask_pii_data([EVENT]), [sent["MessageId"]])
        counts = client.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]
        self.assertEqual(counts["ApproximateNumberOfMessages"], "0")
        self.assertEqual(counts["ApproximateNumberOfMessagesNotVisible"], "0")

    @patch("main.sqs.receive_batch")
    @patch("main.postgres.write_to_postgres")
    def test_write_error_keeps_message(self, write, receive):
        from unittest.mock import Mock
        acknowledge = Mock()
        receive.return_value = ([EVENT], ["id"], acknowledge)
        write.side_effect = RuntimeError("Database unavailable")
        with self.assertRaises(RuntimeError):
            main.main()
        acknowledge.assert_not_called()


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        server = pgserver.get_server(Path(directory.name))
        cls.addClassCleanup(server.cleanup)
        cls.uri = server.get_uri()
        connection = patch.object(postgres, "get_connection", side_effect=lambda: psycopg2.connect(cls.uri))
        connection.start()
        cls.addClassCleanup(connection.stop)
        postgres.create_user_logins_table()

    def query(self, sql):
        with closing(psycopg2.connect(self.uri)) as conn, conn, conn.cursor() as cursor:
            cursor.execute(sql)
            if cursor.description:
                return cursor.fetchall()

    def setUp(self):
        self.query("TRUNCATE processed_logins, user_logins")

    def test_replay_and_distinct_messages(self):
        rows = mask_pii_data([EVENT])
        self.assertEqual(postgres.write_to_postgres(rows, ["first"]), 1)
        self.assertEqual(postgres.write_to_postgres(rows, ["first"]), 0)
        self.assertEqual(postgres.write_to_postgres(rows, ["second"]), 1)
        self.assertEqual(self.query("SELECT count(*) FROM user_logins"), [(2,)])

    def test_bad_date_rolls_back_entire_batch(self):
        rows = mask_pii_data([EVENT, dict(EVENT, create_date="invalid")])
        with self.assertRaises(ValueError):
            postgres.write_to_postgres(rows, ["one", "two"])
        for table in ("processed_logins", "user_logins"):
            self.assertEqual(self.query(f"SELECT count(*) FROM {table}"), [(0,)])

    @mock_aws
    @patch.object(config, "SQS_ENDPOINT", None)
    @patch.object(config, "SQS_QUEUE_NAME", "test-logins")
    def test_commit_precedes_ack_failure(self):
        client = boto3.client("sqs", region_name="us-east-1")
        url = client.create_queue(QueueName=config.SQS_QUEUE_NAME)["QueueUrl"]
        client.send_message(QueueUrl=url, MessageBody=json.dumps(EVENT))
        real_receive = main.sqs.receive_batch

        def fail_delete(*args, **kwargs):
            rows, ids, _ = real_receive(*args, **kwargs)
            def fail():
                self.assertEqual(self.query("SELECT count(*) FROM user_logins"), [(1,)])
                raise ConnectionError("Simulated lost acknowledgment")
            return rows, ids, fail

        with patch("main.sqs.receive_batch", side_effect=fail_delete):
            with self.assertRaises(ConnectionError):
                main.main()
        self.assertEqual(self.query("SELECT app_version, create_date FROM user_logins"),
                         [(2, date(2025, 1, 15))])
        attributes = client.get_queue_attributes(
            QueueUrl=url, AttributeNames=["ApproximateNumberOfMessagesNotVisible"]
        )["Attributes"]
        self.assertEqual(attributes["ApproximateNumberOfMessagesNotVisible"], "1")
        self.assertEqual(self.query("SELECT count(*) FROM processed_logins"), [(1,)])
