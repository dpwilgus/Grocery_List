from __future__ import annotations

import json
from pathlib import Path

from .models import Coupon, Store, bool_value, decimal, money
from .providers import CatalogProvider, JsonApiProvider


def load_config(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    stores, providers, errors = [], {}, []
    for entry in raw["stores"]:
        name = entry["name"].strip()
        provider_type = entry["provider"]
        location = entry["location"].strip()
        rate = decimal(entry.get("rewards_percent", "0"))
        if not name or not location or rate > 100:
            raise ValueError("Store needs name, location and reward rate from 0 to 100%")
        store = Store(name, provider_type, location, bool_value(entry.get("nonperishable_only", False)), rate)
        stores.append(store)
        try:
            if provider_type == "catalog":
                providers[name] = CatalogProvider(store, path.parent / entry["path"])
            elif provider_type == "json_api":
                providers[name] = JsonApiProvider(store, entry["endpoint"], entry.get("token_env"),
                                                  max_age_hours=entry.get("max_age_hours", 24),
                                                  delay_seconds=entry.get("delay_seconds", 1.0))
            else:
                raise ValueError("Unknown provider")
        except (OSError, ValueError, KeyError, TypeError):
            errors.append(f"{name}: provider configuration or catalog could not be loaded")
    if not stores or len({s.name for s in stores}) != len(stores):
        raise ValueError("Configure unique stores")
    coupons = []
    for entry in raw.get("coupons", []):
        fixed = money(entry.get("fixed_per_package", "0"))
        percent = decimal(entry.get("percent", "0"))
        limit = entry.get("max_packages", 1)
        if bool(fixed) == bool(percent) or percent > 100 or type(limit) is not int or limit < 1:
            raise ValueError("Coupon needs exactly one fixed or percentage discount and a positive package limit")
        if entry["store"] not in {s.name for s in stores}:
            raise ValueError("Coupon store is not configured")
        coupons.append(Coupon(entry["store"], entry["item_key"].strip().lower(), entry["description"], fixed, percent, limit))
    return stores, providers, coupons, errors
