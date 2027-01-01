from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .models import Coupon, Store, bool_value, decimal, money
from .providers import CatalogProvider, JsonApiProvider
from .open_prices import OpenPricesProvider
from .azlabs import AZLabsClient, AZLabsProvider, LivePriceError


def load_config(path: Path, *, as_of=None):
    as_of = as_of or date.today()
    raw = json.loads(path.read_text(encoding="utf-8"))
    stores, providers, errors = [], {}, []
    live_client = None
    for entry in raw["stores"]:
        name = entry["name"].strip()
        provider_type = entry["provider"]
        location = entry["location"].strip()
        rate = decimal(entry.get("rewards_percent", "0"))
        if not name or not location or rate > 100:
            raise ValueError("Store needs name, location and reward rate from 0 to 100%")
        store = Store(name, provider_type, location, bool_value(entry.get("nonperishable_only", False)), rate, str(entry.get("reward_name", "")))
        stores.append(store)
        try:
            if provider_type == "catalog":
                providers[name] = CatalogProvider(store, path.parent / entry["path"], max_age_hours=entry.get("max_age_hours"))
            elif provider_type == "json_api":
                providers[name] = JsonApiProvider(store, entry["endpoint"], entry.get("token_env"),
                                                  max_age_hours=entry.get("max_age_hours", 24),
                                                  delay_seconds=entry.get("delay_seconds", 1.0))
            elif provider_type == "azlabs":
                if entry.get("authorization_confirmed") is not True:
                    raise LivePriceError("Live pilot disabled until source-use rights are confirmed.")
                if live_client is None:
                    live_client = AZLabsClient(max_requests=raw.get("live_request_cap",25))
                providers[name] = AZLabsProvider(store, live_client, zip_code=entry["zip"],
                    branch_id=entry.get("branch_id",""), products=entry.get("products",{}),
                    authorization_confirmed=entry["authorization_confirmed"])
            elif provider_type == "unconfigured":
                errors.append(f"{name}: no authorized live source configured")
            elif provider_type == "open_prices":
                providers[name] = OpenPricesProvider(store, entry["location_id"], entry["products"], entry["contact"],
                                                     max_age_days=entry.get("max_age_days", 14))
            else:
                raise ValueError("Unknown provider")
        except LivePriceError as exc:
            errors.append(f"{name}: {exc}")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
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
        starts = date.fromisoformat(entry["starts"]) if entry.get("starts") else None
        expires = date.fromisoformat(entry["expires"]) if entry.get("expires") else None
        if starts and expires and starts > expires:
            raise ValueError("Coupon starts after expiration")
        if (starts and as_of < starts) or (expires and as_of > expires):
            continue
        coupons.append(Coupon(entry["store"], entry["item_key"].strip().lower(), entry["description"],
                              fixed, percent, limit, str(entry.get("product", ""))))
    return stores, providers, coupons, errors
