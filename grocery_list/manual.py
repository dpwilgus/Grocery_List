"""Prepare a location-specific CSV to collect confirmed prices without scraping."""
from .models import read_items

FIELDS = ("store", "location", "item_key", "product", "package_quantity", "unit", "price",
          "available", "observed_at", "source")


def manual_rows(items, stores):
    return [(store.name,store.location,item.key,item.name,"",item.unit,"","","","")
            for store in stores for item in items
            if not ((store.nonperishable_only or store.name.casefold()=="amazon") and item.perishable)]
