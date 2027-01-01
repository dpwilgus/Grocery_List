"""Open Food Facts Open Prices: opt-in, dated observations, never live availability."""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from .models import Item, Offer, Store, decimal, money, scaled
from .providers import NoRedirect

ENDPOINT = "https://prices.openfoodfacts.org/api/v1/prices"
_last_request = None
_blocked = False
ATTRIBUTION = "Open Food Facts Open Prices (ODbL), historical observation; availability unverified"


class OpenPricesProvider:
    def __init__(self, store: Store, location_id: int, products: dict, contact: str, *,
                 max_age_days=14, opener=None, today=None):
        if type(location_id) is not int or location_id < 1:
            raise ValueError("Open Prices requires the exact verified location ID")
        if type(max_age_days) is not int or not 1 <= max_age_days <= 30:
            raise ValueError("Open Prices observation freshness must be 1–30 days")
        if not isinstance(contact, str) or not contact.strip() or any(c in contact for c in "\r\n"):
            raise ValueError("Set an app contact in private configuration")
        self.store, self.location_id, self.products = store, location_id, products
        self.contact, self.max_age_days = contact, max_age_days
        self.opener = opener or build_opener(NoRedirect())
        self.today = today or (lambda: datetime.now(timezone.utc).date())
        self.codes = {}
        for key, entries in products.items():
            if not isinstance(entries, list) or not entries:
                raise ValueError("Product mappings need a nonempty list of verified UPC/GTIN products")
            self.codes[key] = {}
            for entry in entries:
                code = entry["code"]
                if not isinstance(code, str) or not re.fullmatch(r"\d{8}|\d{12,14}", code):
                    raise ValueError("UPC/GTIN must be a string of 8 or 12–14 digits")
                if code in self.codes[key]:
                    raise ValueError("Duplicate UPC/GTIN mapping")
                quantity = decimal(entry["package_quantity"], positive=True)
                unit = entry["unit"]
                scaled(quantity, unit)
                if not entry["product"].strip():
                    raise ValueError("Verify product names in the mapping")
                self.codes[key][code] = (entry["product"], quantity, unit)

    def search(self, item: Item) -> list[Offer]:
        global _last_request, _blocked
        mappings = self.codes.get(item.key)
        if not mappings:
            return []
        result = []
        today = self.today()
        cutoff = today - timedelta(days=self.max_age_days)
        # Provider asks clients to limit requests to two/sec; one/sec here.
        for code, (name, quantity, unit) in mappings.items():
            if _blocked:
                raise ValueError("Open Prices requests paused after authorization/rate-limit response")
            if _last_request is not None:
                time.sleep(max(0, 1 - (time.monotonic() - _last_request)))
            query = urlencode({"location_id": self.location_id, "product_code": code, "currency": "USD",
                               "date__gte": cutoff.isoformat(), "order_by": "-date", "size": 30})
            request = Request(f"{ENDPOINT}?{query}", headers={"Accept":"application/json",
                "User-Agent":f"Grocery_List/0.2 ({self.contact})"})
            _last_request = time.monotonic()
            try:
                with self.opener.open(request, timeout=10) as response:
                    raw = response.read(2_000_001)
            except HTTPError as exc:
                if exc.code in (401, 403, 429):
                    _blocked = True
                raise
            if len(raw) > 2_000_000:
                raise ValueError("Observation response too large")
            payload = json.loads(raw)
            valid = []
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise ValueError("Malformed Open Prices response")
            for row in payload["items"]:
                if not isinstance(row, dict):
                    raise ValueError("Malformed Open Prices row")
                # Explicit product code, exact location, positive currency & price,
                # unit price only (no inferred weight, coupon, or multibuy).
                if (row.get("location_id") != self.location_id or row.get("product_code") != code
                    or row.get("currency") != "USD" or row.get("type") != "PRODUCT"
                    or row.get("price_per") not in (None, "", "UNIT")
                    or row.get("price_is_discounted") is not False or row.get("duplicate_of") is not None):
                    continue
                try:
                    observed = date.fromisoformat(row["date"])
                    price = money(row["price"])
                    price_id = row["id"]
                    if not cutoff <= observed <= today or price <= 0 or type(price_id) is not int:
                        continue
                except (TypeError, ValueError, KeyError):
                    continue
                valid.append((observed, price, price_id))
            if valid:
                # Latest day, then conservative higher price for conflicting same-day observations.
                observed, price, price_id = max(valid)
                result.append(Offer(item.key, self.store.name, name, quantity, unit, price, False,
                    datetime.combine(observed, datetime.min.time(), timezone.utc).isoformat(),
                    f"{ATTRIBUTION}; https://prices.openfoodfacts.org/api/v1/prices/{price_id}", observed_only=True))
        return result
