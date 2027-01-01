from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

# Base units: each, ounce (mass), fluid ounce (volume). Never compare mass to volume.
UNITS = {
    "each": ("each", Decimal(1)),
    "oz": ("mass", Decimal(1)), "lb": ("mass", Decimal(16)),
    "g": ("mass", Decimal("0.03527396195")), "kg": ("mass", Decimal("35.27396195")),
    "fl oz": ("volume", Decimal(1)), "ml": ("volume", Decimal("0.0338140227")),
    "l": ("volume", Decimal("33.8140227")),
}


def decimal(value: object, *, positive: bool = False) -> Decimal:
    try:
        v = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"Invalid decimal: {value!r}") from None
    if not v.is_finite() or v < 0 or (positive and v == 0) or v > 10**9:
        raise ValueError("Amount is out of range")
    return v


def money(value: object) -> int:
    d = decimal(value)
    if d != d.quantize(Decimal(".01")):
        raise ValueError("Price must have at most two decimal places")
    return int(d * 100)


def display(value: int) -> str:
    return f"{Decimal(value) / 100:.2f}"


def scaled(value: Decimal, unit: str) -> tuple[str, Decimal]:
    try:
        dimension, factor = UNITS[unit]
    except KeyError:
        raise ValueError(f"Unsupported unit: {unit}") from None
    return dimension, value * factor


def bool_value(value: object) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text not in {"true", "false"}:
        raise ValueError("Expected true or false")
    return text == "true"


@dataclass(frozen=True)
class Item:
    key: str
    name: str
    quantity: Decimal
    unit: str
    perishable: bool

    def __post_init__(self):
        if not self.key.strip() or not self.name.strip():
            raise ValueError("Every item needs a key and name")
        decimal(self.quantity, positive=True)
        scaled(self.quantity, self.unit)


@dataclass(frozen=True)
class Offer:
    item_key: str
    store: str
    product: str
    package_quantity: Decimal
    unit: str
    price: int
    available: bool
    observed_at: str
    source: str
    observed_only: bool = False
    listed_only: bool = False  # fresh exact-branch listing; stock unknown
    session_only: bool = False  # underlying prices may not be persisted

    def __post_init__(self):
        if not self.item_key or not self.store or not self.product or not self.source:
            raise ValueError("Offer requires item key, store, product and source")
        decimal(self.package_quantity, positive=True)
        scaled(self.package_quantity, self.unit)
        if self.price < 0:
            raise ValueError("Price cannot be negative")
        stamp = datetime.fromisoformat(self.observed_at.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("observed_at requires a timezone")


@dataclass(frozen=True)
class Store:
    name: str
    provider: str
    location: str
    nonperishable_only: bool = False
    rewards_percent: Decimal = Decimal(0)
    reward_name: str = ""


@dataclass(frozen=True)
class Coupon:
    store: str
    item_key: str
    description: str
    fixed_cents: int = 0
    percent: Decimal = Decimal(0)
    max_packages: int = 1
    product: str = ""


def read_items(path: Path) -> list[Item]:
    rows: list[Item] = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or not {"item_key", "name", "quantity", "unit", "perishable"}.issubset(reader.fieldnames):
            raise ValueError("Shopping CSV needs item_key,name,quantity,unit,perishable")
        for row in reader:
            key = row["item_key"].strip().lower()
            if key in seen:
                raise ValueError(f"Duplicate shopping item: {key}; combine quantities first")
            seen.add(key)
            rows.append(Item(key, row["name"].strip(), decimal(row["quantity"], positive=True),
                             row["unit"].strip().lower(), bool_value(row["perishable"])))
    if not rows:
        raise ValueError("Shopping list is empty")
    return rows


def offer_from_row(row: dict, store: str | None = None) -> Offer:
    if row.get("currency", "USD") != "USD":
        raise ValueError("Only USD prices are supported")
    return Offer(str(row["item_key"]).strip().lower(), store or row["store"], row["product"],
                 decimal(row["package_quantity"], positive=True), str(row["unit"]).strip().lower(),
                 money(row["price"]), bool_value(row["available"]), row["observed_at"], row["source"])


def rounded_cents(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
