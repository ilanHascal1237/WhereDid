"""Print a new VAPID key pair for the daily reminder push notifications.

    cd backend && python scripts/generate_vapid_keys.py

Put the two values in Render (Environment): VAPID_PUBLIC_KEY and
VAPID_PRIVATE_KEY. Keep the private key secret. Changing the pair later
cuts off every existing subscriber until they turn reminders on again, so
generate it once. See docs/push-notifications.md.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.push.webpush import generate_vapid_keys  # noqa: E402

if __name__ == "__main__":
    public, private = generate_vapid_keys()
    print(f"VAPID_PUBLIC_KEY={public}")
    print(f"VAPID_PRIVATE_KEY={private}")
