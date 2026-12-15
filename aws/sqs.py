import json

import boto3


def receive_batch(queue_name):
    """Return parsed login events and a callback to acknowledge the whole batch."""
    client = boto3.client(
        "sqs",
        endpoint_url="http://localhost:4566",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    url = client.get_queue_url(QueueName=queue_name)["QueueUrl"]
    response = client.receive_message(
        QueueUrl=url,
        MaxNumberOfMessages=10,
        VisibilityTimeout=30,
        WaitTimeSeconds=20,
    )
    messages = response.get("Messages", [])
    records = [json.loads(message["Body"]) for message in messages]

    def acknowledge():
        for message in messages:
            client.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])

    return records, acknowledge


def read_data_from_sqs(queue_name):
    """Read events without deleting them. Use receive_batch for acknowledgment."""
    records, _ = receive_batch(queue_name)
    return records
