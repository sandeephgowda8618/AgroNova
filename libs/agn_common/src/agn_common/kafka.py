"""Kafka producer settings (AGN-DOC-11 §10): idempotent, lz4, acks=all, linger 5 ms."""
from aiokafka import AIOKafkaProducer


def make_producer(bootstrap: str) -> AIOKafkaProducer:
    return AIOKafkaProducer(
        bootstrap_servers=bootstrap,
        enable_idempotence=True,
        acks="all",
        compression_type="lz4",
        linger_ms=5,
        max_batch_size=64 * 1024,
    )
