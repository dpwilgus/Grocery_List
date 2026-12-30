import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from grocery_list.compare import candidate, optimize
from grocery_list.config import load_config
from grocery_list.models import Coupon, Item, Offer, Store, money, read_items
from grocery_list.providers import JsonApiProvider
from grocery_list.recipes import meal_list


def item(key="milk", unit="fl oz", qty="64", perishable=True):
    return Item(key, key, Decimal(qty), unit, perishable)


def offer(store="A", key="milk", unit="fl oz", qty="32", price=200, available=True):
    return Offer(key, store, key, Decimal(qty), unit, price, available, "2026-01-01T00:00:00Z", "Demo")


class GroceryTests(unittest.TestCase):
    def test_package_rounding_and_unit_mismatch(self):
        store = Store("A", "catalog", "demo")
        self.assertEqual(candidate(item(qty="65"), offer(), store, []).packages, 3)
        self.assertIsNone(candidate(item(), offer(unit="oz"), store, []))
        self.assertEqual(candidate(item(unit="lb", qty="2"), offer(unit="oz", qty="16"), store, []).packages, 2)

    def test_coupon_cap_and_rewards(self):
        store = Store("A", "catalog", "demo", rewards_percent=Decimal(5))
        coupons = [Coupon("A", "milk", "1 off", fixed_cents=100, max_packages=1),
                   Coupon("A", "milk", "10%", percent=Decimal(10), max_packages=2)]
        pick = candidate(item(), offer(), store, coupons)
        self.assertEqual((pick.coupon_savings, pick.checkout, pick.estimated_rewards, pick.effective_cost), (100, 300, 15, 285))

    def test_amazon_perishables_and_out_of_stock(self):
        amazon = Store("Amazon", "catalog", "demo")
        self.assertIsNone(candidate(item(), offer(store="Amazon"), amazon, []))
        self.assertIsNone(candidate(item(perishable=False), offer(store="Amazon", available=False), amazon, []))
        self.assertIsNotNone(candidate(item(perishable=False), offer(store="Amazon"), amazon, []))

    def test_optimize_trip_cost_and_limit(self):
        stores = [Store("A", "catalog", "demo"), Store("B", "catalog", "demo")]
        items = [item("a", qty="32"), item("b", qty="32")]
        offers = [offer("A", "a", price=100), offer("B", "a", price=200),
                  offer("A", "b", price=200), offer("B", "b", price=100)]
        split = optimize(items, stores, offers, [])
        self.assertEqual(split.checkout, 200)
        single = optimize(items, stores, offers, [], visit_cost=200)
        self.assertEqual(len({p.offer.store for p in single.picks}), 1)
        self.assertEqual(single.estimated_cost, 500)
        self.assertEqual(optimize(items, stores, offers, [], max_stores=1).checkout, 300)

    def test_missing_coverage_priority(self):
        stores = [Store("A", "catalog", "demo"), Store("B", "catalog", "demo")]
        result = optimize([item("a"), item("b")], stores, [offer("A", "a")], [])
        self.assertEqual([i.key for i in result.missing], ["b"])

    def test_demo_catalog_integrates_all_stores(self):
        items = read_items(Path("examples/shopping_list_demo.csv"))
        stores, providers, coupons, errors = load_config(Path("examples/stores_demo.json"))
        offers = [o for provider in providers.values() for i in items for o in provider.search(i)]
        result = optimize(items, stores, offers, coupons)
        self.assertEqual(len(stores), 7)
        self.assertFalse(errors)
        self.assertFalse(result.missing)

    def test_meal_plan_combines_ingredients(self):
        rows = {i.key: i for i in meal_list(["lemon-chicken", "chickpea-bowls"], 4)}
        self.assertEqual(rows["quinoa"].quantity, 20)
        self.assertEqual(rows["lemon"].quantity, 4)

    def test_api_location_and_freshness(self):
        now = datetime.now(timezone.utc)
        row = dict(item_key="milk", product="milk", package_quantity="32", unit="fl oz",
                   price="2.00", available=True, source="Example")
        payload = {"location":"test-store", "currency":"USD",
                   "offers":[{**row, "observed_at":now.isoformat()},
                             {**row, "observed_at":(now-timedelta(days=3)).isoformat()}]}
        class Opener:
            def open(self, request, timeout):
                assert "location=test-store" in request.full_url
                return io.BytesIO(json.dumps(payload).encode())
        store = Store("A", "json_api", "test-store")
        provider = JsonApiProvider(store, "https://example.test/prices", opener=Opener())
        self.assertEqual(len(provider.search(item())), 1)
        payload["location"] = "wrong-store"
        with self.assertRaises(ValueError):
            JsonApiProvider(store, "https://example.test/prices", opener=Opener()).search(item())

    def test_money_validation(self):
        for invalid in ("NaN", "-1", "1.001"):
            with self.assertRaises(ValueError):
                money(invalid)
