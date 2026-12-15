"""Game analytics: tiny anonymous events in the Mongo ``events`` collection.

- ``hooks``: one-line server-side hooks called from existing routes
- ``events``: schema + validation for client-sent events (POST /events)
- ``store``: non-blocking batched writer, TTL indexes, salted daily hashing
- ``aggregations``: owner-facing metrics for the admin API
"""
