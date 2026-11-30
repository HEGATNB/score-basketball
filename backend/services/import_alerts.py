from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
from time import sleep
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)


def send_import_alert(event, event_id, fields):
    url = os.getenv("SCORE_ALERT_WEBHOOK_URL", "")
    secret = os.getenv("SCORE_ALERT_WEBHOOK_SECRET", "")
    if not url:
        return False
    try:
        endpoint = urlsplit(url)
    except ValueError:
        logger.warning("Invalid import webhook URL")
        return False
    if not secret or endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password:
        logger.warning("Import webhook requires HTTPS and a signing secret")
        return False

    body = json.dumps({
        "schemaVersion": 1,
        "event": event,
        "eventId": event_id,
        "sentAt": datetime.now(timezone.utc).isoformat(),
        "data": fields,
    }, separators=(",", ":"), default=str).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Idempotency-Key": event_id,
        "X-SCORE-Signature": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest(),
    }
    for attempt in range(3):
        try:
            response = requests.post(url, data=body, headers=headers, timeout=(3, 5), allow_redirects=False)
            if 200 <= response.status_code < 300:
                return True
            if response.status_code != 429 and response.status_code < 500:
                break
        except requests.RequestException:
            pass
        if attempt < 2:
            sleep(2 ** attempt)
    logger.warning("Failed to deliver import event %s", event)
    return False
