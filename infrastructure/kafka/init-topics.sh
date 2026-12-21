# Create Voxora AI canonical Apache Kafka topics
for topic in \
  voxora.calls.events \
  voxora.orders.events \
  voxora.analytics.events \
  voxora.notifications.events \
  voxora.security.events
do
  kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists \
    --topic "$topic" --partitions 3 --replication-factor 1
done
