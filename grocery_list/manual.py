"""Prepare a location-specific CSV to collect confirmed prices without scraping."""
from .models import read_items

FIELDS = ("store", "location", "item_key", "product", "package_quantity", "unit", "price",
          "available", "observed_at", "source", "item_key_encoding")


def encoded_key(key):
    # Spreadsheet-safe and reversible, with a separate marker so raw keys never collide.
    return ("key:" + key, "prefixed") if key.lstrip().startswith(("=", "+", "-", "@")) else (key, "")


def decode_key(row):
    encoding = row.get("item_key_encoding")
    if not encoding:
        return row["item_key"]
    if encoding != "prefixed" or not row["item_key"].startswith("key:"):
        raise ValueError("Invalid manual-template item key encoding")
    return row["item_key"][4:]


def manual_rows(items, stores):
    return [(store.name,store.location,encoded_key(item.key)[0],item.name,"",item.unit,"","","","",encoded_key(item.key)[1])
            for store in stores for item in items
            if not ((store.nonperishable_only or store.name.casefold()=="amazon") and item.perishable)]
