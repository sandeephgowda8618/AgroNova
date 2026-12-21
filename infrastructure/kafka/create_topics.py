"""Create every topic in topics.json (AGN-DOC-11 §8). auto.create.topics.enable is false: no other topic can exist."""
import json
import os
import sys
import time

from kafka.admin import KafkaAdminClient, NewTopic
from kafka.errors import NoBrokersAvailable, TopicAlreadyExistsError

bootstrap = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")
topics = json.load(open(os.path.join(os.path.dirname(__file__), "topics.json")))
for _attempt in range(60):
    try:
        admin = KafkaAdminClient(bootstrap_servers=bootstrap, client_id="agn-topic-init")
        break
    except NoBrokersAvailable:
        time.sleep(2)
else:
    sys.exit("Kafka not reachable")
existing = set(admin.list_topics())
new = [NewTopic(t["name"], t["partitions"], 1, topic_configs={"retention.ms": str(t["retention_ms"])})
       for t in topics if t["name"] not in existing]
for t in new:
    try:
        admin.create_topics([t])
    except TopicAlreadyExistsError:
        pass
print(f"topics: {len(topics)} in catalogue, {len(new)} created")
