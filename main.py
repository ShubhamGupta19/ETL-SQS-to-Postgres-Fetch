import logging

import config
from aws import sqs
from database import postgres
from utils import pii_masking


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    records, ids, acknowledge = sqs.receive_batch(config.SQS_QUEUE_NAME, include_ids=True)
    if not records:
        logging.info("No login events available.")
        return 0

    rows = pii_masking.mask_pii_data(records)
    inserted = postgres.write_to_postgres(rows, ids)
    logging.info("Received %d | inserted %d | skipped %d", len(rows), inserted, len(rows) - inserted)
    acknowledge()
    return inserted


if __name__ == "__main__":
    main()
