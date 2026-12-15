import logging
from typing import Optional

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from app.config import get_settings

logger = logging.getLogger(__name__)


class MongoDB:
    client: Optional[MongoClient] = None
    db = None

    @classmethod
    def connect_db(cls):
        """Create the MongoDB client.

        MongoClient connects lazily, so this never blocks or fails when the
        server is down; the first real query does, after `mongo_timeout_ms`
        (default 5 s) instead of pymongo's 30 s default, so a Mongo outage
        turns into a quick 503 rather than hung requests.

        `tz_aware=True` makes every datetime read back from Mongo a UTC-aware
        datetime, so comparisons don't depend on the host's local time zone.
        """
        settings = get_settings()
        timeout = settings.mongo_timeout_ms
        cls.client = MongoClient(
            settings.mongodb_url,
            serverSelectionTimeoutMS=timeout,
            connectTimeoutMS=timeout,
            socketTimeoutMS=max(timeout * 2, 10000),
            tz_aware=True,
            appname="wheredid-api",
        )
        cls.db = cls.client[settings.database_name]
        logger.info("MongoDB client created", extra={"database": settings.database_name})

    @classmethod
    def close_db(cls):
        """Close MongoDB connection"""
        if cls.client:
            cls.client.close()
            cls.client = None
            cls.db = None
            logger.info("Closed MongoDB connection")

    @classmethod
    def get_db(cls):
        """Get database instance"""
        if cls.db is None:
            cls.connect_db()
        return cls.db

    @classmethod
    def ping(cls) -> bool:
        """True if the server answers a ping within the configured timeout."""
        try:
            cls.get_db().command("ping")
            return True
        except PyMongoError as exc:
            logger.warning("MongoDB ping failed: %s", exc)
            return False


# Initialize collections
def get_players_collection():
    db = MongoDB.get_db()
    return db["players"]

def get_daily_challenges_collection():
    db = MongoDB.get_db()
    return db["daily_challenges"]


def ensure_indexes() -> None:
    """Create the indexes the queries rely on. Safe to call on every startup
    (create_index is a no-op when the index already exists).

    Each index is created separately so one failure (e.g. duplicate daily
    challenges left over from before the unique index existed) doesn't stop
    the rest. Raises PyMongoError only if the database is unreachable.
    """
    players = get_players_collection()
    challenges = get_daily_challenges_collection()
    specs = [
        (players, [("espn_id", ASCENDING)], {"unique": True, "sparse": True}),
        # Endless/daily candidate filters
        (players, [("league", ASCENDING), ("experience", ASCENDING)], {}),
        # Mascot mode single-college and same-mascot lookups
        (players, [("college_espn_id", ASCENDING)], {}),
        (players, [("college_mascot", ASCENDING)], {}),
        # needs_sync(): newest ESPN record
        (players, [("source", ASCENDING), ("updated_at", DESCENDING)], {}),
        # One stored pick per (kind, date); also makes concurrent first
        # requests for a new day race-safe
        (challenges, [("kind", ASCENDING), ("date", ASCENDING)], {"unique": True}),
    ]
    for coll, keys, options in specs:
        try:
            coll.create_index(keys, **options)
        except PyMongoError as exc:
            if not MongoDB.ping():
                raise
            logger.error("Could not create index %s on %s: %s", keys, coll.name, exc)


_indexes_ready = False


def ensure_indexes_once() -> bool:
    """Create the indexes if that hasn't succeeded yet in this process.

    Called on every pass of the background loop, so indexes that couldn't be
    built at boot (Mongo unreachable) are retried until they exist; after
    the first success it's a no-op. Returns True once indexes are in place.
    Never raises.
    """
    global _indexes_ready
    if _indexes_ready:
        return True
    try:
        ensure_indexes()
    except PyMongoError:
        logger.exception("Could not create MongoDB indexes (database unreachable?); will retry")
        return False
    _indexes_ready = True
    logger.info("MongoDB indexes ensured")
    return True


def reset_indexes_ready() -> None:
    """Forget that indexes were created (tests)."""
    global _indexes_ready
    _indexes_ready = False
