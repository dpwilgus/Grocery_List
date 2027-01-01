import csv
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from grocery_list.compare import candidate
from grocery_list.config import load_config
from grocery_list.history import record, history_rows
from grocery_list.manual import FIELDS, manual_rows
from grocery_list.models import Item, Offer, Store, Coupon
from grocery_list.open_prices import OpenPricesProvider
from grocery_list.providers import CatalogProvider
from grocery_list.__main__ import main

class PriceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.store = Store("Market", "catalog", "Location")
        self.item = Item("rice", "Rice", Decimal(2), "lb", False)

    def test_open_prices_only_exact_recent_ordinary_package(self):
        base = dict(location_id=12, product_code="012345678901", currency="USD", type="PRODUCT",
                    price_per="UNIT", price_is_discounted=False, duplicate_of=None, date="2026-12-30", price="4.00", id=1)
        rows = [base, dict(base, id=2, price="3.00", date="2026-12-15"),
                dict(base, id=3, price="1.00", location_id=13),
                dict(base, id=4, price="1.00", price_is_discounted=True),
                dict(base, id=5, price="1.00", price_per="KILOGRAM"),
                dict(base, id=6, price="1.00", date="2027-01-01")]
        class Opener:
            def open(self, req, timeout):
                query = parse_qs(urlsplit(req.full_url).query)
                assert query["location_id"] == ["12"]
                assert query["product_code"] == ["012345678901"]
                assert query["order_by"] == ["-date"]
                return io.BytesIO(json.dumps({"items": rows}).encode())
        with patch("grocery_list.open_prices._last_request", None), patch("grocery_list.open_prices._blocked", False):
            provider = OpenPricesProvider(self.store, 12, {"rice": [{"code":"012345678901","product":"Rice 2 lb","package_quantity":"2","unit":"lb"}]}, "test@example.invalid", opener=Opener(),today=lambda:date(2026,12,31))
            offers = provider.search(self.item)
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].price, 400)
        self.assertFalse(offers[0].available)
        self.assertIsNone(candidate(self.item, offers[0], self.store, []))
        self.assertEqual(candidate(self.item, offers[0], self.store, [], allow_observed=True).checkout, 400)

    def test_catalog_newest_availability_and_freshness(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.csv"
            with path.open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(FIELDS)
                writer.writerows([
                    ("Market","Location","rice","Rice",2,"lb",2,"true","2026-12-29T00:00:00Z","manual"),
                    ("Market","Location","rice","Rice",2,"lb",3,"true","2026-12-30T12:00:00Z","manual"),
                    ("Market","Location","rice","Rice",2,"lb",4,"false","2026-12-31T00:00:00Z","manual"),
                    ("Market","Location","rice","Rice extra",2,"lb",1,"true","2026-12-01T00:00:00Z","manual"),
                    ("Market","Location","rice","Unknown","","lb","","","","")])
            provider = CatalogProvider(self.store, path, max_age_hours=48, now=lambda:datetime(2026,12,31,12,tzinfo=timezone.utc))
            offers = provider.search(self.item)
            self.assertEqual(len(offers), 1)
            self.assertFalse(offers[0].available)

    def test_product_coupon_and_history(self):
        normal = Offer("rice","Market","Rice",Decimal(2),"lb",400,True,"2026-12-30T00:00:00Z","manual")
        observation = Offer("rice","Market","Rice",Decimal(2),"lb",300,False,"2026-12-30T00:00:00Z","historical",True)
        promo = Coupon("Market","rice","wrong product",100,product="Different rice")
        self.assertEqual(candidate(self.item,normal,self.store,[promo]).checkout,400)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"history.db"
            self.assertEqual(record(path,[self.store],[normal,observation]),1)
            record(path,[self.store],[normal])
            self.assertEqual(len(history_rows(path)),1)

    def test_template_excludes_amazon_perishables(self):
        milk = Item("milk","Milk",Decimal(1),"l",True)
        rows = manual_rows([milk,self.item],[Store("Amazon","catalog","Online"),self.store])
        self.assertEqual(len(rows),3)
        self.assertFalse(any(row[0]=="Amazon" and row[2]=="milk" for row in rows))

    def test_recipe_suggestions_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"meals.csv"
            self.assertEqual(main(["suggest","--stores","examples/stores_demo.json","--output",str(output)]),0)
            self.assertIn("SYNTHETIC DEMO",output.read_text())

    def test_coupon_date_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"stores.json"
            path.write_text(json.dumps({"stores":[dict(name="Market",provider="catalog",location="Location",path="missing.csv")],
                "coupons":[dict(store="Market",item_key="rice",description="expired",percent="10",expires="2026-12-30"),
                           dict(store="Market",item_key="rice",description="live",percent="10",starts="2026-12-31",expires="2026-12-31")]}))
            _,_,coupons,_=load_config(path,as_of=date(2026,12,31))
            self.assertEqual([c.description for c in coupons],["live"])

    def test_manual_key_round_trip(self):
        from grocery_list.__main__ import write_csv
        item = Item("+rice", "Rice", Decimal(2), "lb", False)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"prices.csv"
            row = list(manual_rows([item], [self.store])[0])
            row[4:10] = [2,"lb","3.50","true","2026-12-31T12:00:00Z","manual"]
            write_csv(path,FIELDS,[row])
            self.assertEqual(CatalogProvider(self.store,path).search(item)[0].price,350)
            self.assertIn("key:+rice",path.read_text())

    def test_blank_newer_quote_supersedes_old_price(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"prices.csv"
            with path.open("w",newline="") as f:
                w=csv.writer(f)
                w.writerow(FIELDS)
                w.writerows([
                    ("Market","Location","rice","Rice",2,"lb",3,"true","2026-12-30T12:00:00Z","manual",""),
                    ("Market","Location","rice","Rice",2,"lb","","false","2026-12-31T00:00:00Z","manual","")])
            provider=CatalogProvider(self.store,path,max_age_hours=48,now=lambda:datetime(2026,12,31,12,tzinfo=timezone.utc))
            self.assertEqual(provider.search(self.item),[])

    def test_malformed_open_prices_rows_report_warning(self):
        from grocery_list.__main__ import collect_offers
        class Opener:
            def open(self, req, timeout):
                return io.BytesIO(b'{"items":[null]}')
        with patch("grocery_list.open_prices._last_request",None), patch("grocery_list.open_prices._blocked",False):
            p=OpenPricesProvider(self.store,12,{"rice":[{"code":"012345678901","product":"Rice","package_quantity":"2","unit":"lb"}]},"test@example.invalid",opener=Opener())
            errors=[]
            self.assertEqual(collect_offers([self.item],[self.store],{"Market":p},errors),[])
            self.assertEqual(len(errors),1)

    def test_invalid_history_database_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"bad.db"
            path.write_text("invalid database")
            self.assertEqual(main(["price-history","--db",str(path),"--output",str(Path(tmp)/"out.csv")]),2)
            path.write_bytes(b"")
            self.assertEqual(main(["price-history","--db",str(path),"--output",str(Path(tmp)/"out.csv")]),2)
