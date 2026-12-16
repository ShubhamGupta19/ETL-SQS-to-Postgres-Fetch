"""Defaults match the local Compose services. Override them in the environment."""
import os

SQS_QUEUE_NAME = os.getenv("SQS_QUEUE_NAME", "login-queue")
SQS_ENDPOINT = os.getenv("SQS_ENDPOINT", "http://localhost:4566")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "1234")
