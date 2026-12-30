from __future__ import annotations

import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .models import Item, Offer, Store, offer_from_row


class PriceProvider(Protocol):
    def search(self, item: Item) -> list[Offer]: ...


class CatalogProvider:
    """Use user-entered observations or an authorized exported price catalog."""
    def __init__(self, store: Store, path: Path):
        with path.open(encoding="utf-8-sig", newline="") as file:
            self.offers = [offer_from_row(row, store.name) for row in csv.DictReader(file)
                           if row["store"] == store.name and row["location"] == store.location]

    def search(self, item: Item) -> list[Offer]:
        return [offer for offer in self.offers if offer.item_key == item.key]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Redirect blocked", headers, fp)


class JsonApiProvider:
    """GET an explicitly authorized price feed using the documented normalized schema."""
    def __init__(self, store: Store, endpoint: str, token_env: str | None = None, *,
                 max_age_hours: int = 24, delay_seconds: float = 1.0, opener=None):
        parsed = urlsplit(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Provider endpoint must be an HTTPS URL without credentials, query or fragment")
        if not 1 <= max_age_hours <= 168 or not 0.25 <= delay_seconds <= 10:
            raise ValueError("Invalid freshness or request delay setting")
        self.store, self.endpoint = store, endpoint
        self.timeout, self.max_age, self.delay = 10, timedelta(hours=max_age_hours), delay_seconds
        self.opener = opener or build_opener(NoRedirect())
        self.token = os.environ.get(token_env) if token_env else None
        if token_env and not self.token:
            raise ValueError(f"Missing configured API token environment variable: {token_env}")
        self.last_request = None

    def search(self, item: Item) -> list[Offer]:
        if self.last_request is not None:
            time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        query = urlencode({"item_key": item.key, "q": item.name, "location": self.store.location})
        headers = {"Accept": "application/json", "User-Agent": "Grocery_List/0.1"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(f"{self.endpoint}?{query}", headers=headers)
        self.last_request = time.monotonic()
        with self.opener.open(request, timeout=self.timeout) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Provider response exceeds maximum size")
        payload = json.loads(raw)
        if payload["location"] != self.store.location or payload["currency"] != "USD":
            raise ValueError("Provider location or currency mismatch")
        result = []
        now = datetime.now(timezone.utc)
        for row in payload["offers"]:
            offer = offer_from_row(row, self.store.name)
            if offer.item_key != item.key:
                continue
            observed = datetime.fromisoformat(offer.observed_at.replace("Z", "+00:00"))
            if now - self.max_age <= observed <= now + timedelta(minutes=5):
                result.append(offer)
        return result
