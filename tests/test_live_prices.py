import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from grocery_list.azlabs import AZLabsClient, AZLabsProvider, LivePriceError, parse_pack
from grocery_list.compare import candidate
from grocery_list.history import record, history_rows
from grocery_list.models import Item, Store
from grocery_list.__main__ import main

NOW=datetime(2027,1,1,12,0,tzinfo=timezone.utc)
ITEM=Item("milk","Whole milk 1 gallon",Decimal("128"),"fl oz",True)
STORE=Store("Target","azlabs","Test Branch",rewards_percent=Decimal(2))

def row(**kw):
    base=dict(store="us_target",productId="test-123",name="Test whole milk 1 gallon",
        price=2.49,regularPrice=2.49,stockState="unknown",inStock=False,promotions=[],
        size="1gal",sourceKind="catalogue",priceChannel="online_storefront",priceBranchVerified=True,
        branchId="123",requestedBranchId="123",requestedPostcode="00000",pricingScope="branch",
        priceLocation="Test Branch 123",locationStatus="exact",fetchedAt="2027-01-01T11:59:00Z",
        observedAt=None,cacheStatus="miss",cacheAgeSeconds=None,url="https://example.invalid/product",
        sourceAttribution="Synthetic test source")
    return {**base,**kw}

class Opener:
    def __init__(self,rows,**payload):
        self.rows=rows;self.payload=payload;self.requests=[]
    def open(self,request,timeout):
        self.requests.append(request)
        return io.BytesIO(json.dumps({"country":"US","currency":"USD","stores":["us_target"],
            "products":self.rows,"errors":{},**self.payload}).encode())

def provider(rows, **kwargs):
    client=AZLabsClient(token="fake-key",opener=Opener(rows),delay_seconds=0)
    return AZLabsProvider(STORE,client,zip_code="00000",branch_id="123",authorization_confirmed=True,
        products={"milk":[{"product_id":"test-123","package_quantity":"128","unit":"fl oz"}]},
        now=lambda:NOW,**kwargs)

class LiveTests(unittest.TestCase):
    def test_actual_shape_and_exact_branch_unknown_availability(self):
        p=provider([row()])
        offers=p.search(ITEM)
        self.assertEqual(len(offers),1)
        offer=offers[0]
        self.assertTrue(offer.session_only and offer.listed_only)
        self.assertFalse(offer.available)
        self.assertIsNone(candidate(ITEM,offer,STORE,[]))
        self.assertEqual(candidate(ITEM,offer,STORE,[],allow_listed=True).checkout,249)
        self.assertIn('"priceChannel": "online_storefront"',offer.source)
        query=parse_qs(urlsplit(p.client.opener.requests[0].full_url).query)
        self.assertEqual(query["zip"],["00000"])
        self.assertEqual(query["store"],["us_target"])
        self.assertEqual(p.client.opener.requests[0].get_header("Authorization"),"Bearer fake-key")

    def test_confirmed_stock_only_or_explicit_estimates(self):
        p=provider([row(stockState="in_stock",inStock=True)])
        self.assertEqual(candidate(ITEM,p.search(ITEM)[0],STORE,[]).checkout,249)
        for bad in [row(stockState="out_of_stock"),row(stockState="in_stock",inStock=False),
                    row(pricingScope="national"),row(priceBranchVerified=False),row(branchId="321"),
                    row(requestedBranchId="321"),row(requestedPostcode="99999"),row(locationStatus="reference"),
                    row(sourceKind="sample"),row(sourceKind="observation"),row(priceChannel="marketplace"),
                    row(productId="wrong"),row(size="2gal"),row(size="2 x 1gal"),row(size="128 oz"),
                    row(fetchedAt="2027-01-01T11:00:00Z"),row(cacheStatus="stale"),row(cacheAgeSeconds=900),
                    row(observedAt="2026-12-01"),row(price=None),row(promotions=["2 for 1"]),
                    row(memberPrice=1.49),row(regularPrice=4.29),row(offerTerms={"minimumQuantity":2}),
                    row(url="http://example.invalid"),row(store="us_traderjoes")]:
            with self.subTest(bad=bad):
                self.assertEqual(provider([bad]).search(ITEM),[])

    def test_pack_normalization(self):
        self.assertEqual(parse_pack("1gal"),(Decimal(128),"fl oz"))
        self.assertEqual(parse_pack("128fl oz"),(Decimal(128),"fl oz"))
        self.assertEqual(parse_pack("12 ct"),(Decimal(12),"each"))
        self.assertIsNone(parse_pack("2 x 12 oz"))

    def test_no_unreviewed_mapping_and_no_unapproved_connect(self):
        p=provider([row()])
        self.assertEqual(p.search(Item("other","Other",Decimal(1),"each",False)),[])
        self.assertEqual(len(p.client.opener.requests),0)
        with self.assertRaises(LivePriceError):
            AZLabsProvider(STORE,p.client,zip_code="00000")
        with self.assertRaises(LivePriceError):
            AZLabsClient(token="")
        with self.assertRaises(LivePriceError):
            p.client.search("us_walmart","00000","milk")

    def test_quota_stop_and_malformed_payload(self):
        class Limited:
            def __init__(self): self.count=0
            def open(self,request,timeout):
                self.count+=1
                raise HTTPError(request.full_url,429,"secret body",{},None)
        op=Limited()
        client=AZLabsClient(token="fake",opener=op,delay_seconds=0)
        for _ in range(2):
            with self.assertRaises(LivePriceError):
                client.search("us_target","00000","milk")
        self.assertEqual(op.count,1)
        for bad in [Opener([None]),Opener([],currency="EUR"),Opener([row()],errors={"us_target":"vendor error"}),
                    Opener([],stores=["us_traderjoes"])]:
            with self.assertRaises(LivePriceError):
                AZLabsClient(token="fake",opener=bad).search("us_target","00000","milk")
        op=Opener([row()])
        cli=AZLabsClient(token="fake",opener=op,max_requests=1,delay_seconds=0)
        cli.search("us_target","00000","milk")
        with self.assertRaises(LivePriceError):
            cli.search("us_target","00000","milk")
        self.assertEqual(len(op.requests),1)

    def test_compare_restricted_prices_never_saved(self):
        p=provider([row()])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shopping=root/"shopping.csv";shopping.write_text("item_key,name,quantity,unit,perishable\nmilk,Whole milk 1 gallon,128,fl oz,true\n")
            output=root/"output";db=root/"db.sqlite3"
            buffer=io.StringIO()
            with patch("grocery_list.__main__.load_config",return_value=([STORE],{"Target":p},[],[])),contextlib.redirect_stdout(buffer):
                result=main(["compare","--list",str(shopping),"--stores",str(root/"config.json"),"--output",str(output),
                             "--allow-listed","--history",str(db)])
            self.assertEqual(result,0)
            self.assertIn("$2.49",buffer.getvalue())
            self.assertIn("stock unverified",buffer.getvalue())
            self.assertEqual(history_rows(db),[])
            file=next(output.glob("01-*.csv"))
            with file.open() as f:
                data=next(csv.DictReader(f))
            self.assertEqual(data["price per package"],"")
            self.assertEqual(data["checkout"],"")
            self.assertEqual(data["estimated rewards"],"")
            self.assertIn("stock unverified",data["availability"])
            self.assertNotIn("$2.49",(output/"summary.md").read_text())
            self.assertNotIn("2.49",(output/"all-store-comparison.csv").read_text())

    def test_discovery_and_config_authorization_gate(self):
        from grocery_list.config import load_config
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"config.json"
            path.write_text(json.dumps({"stores":[{"name":"Target","provider":"azlabs","location":"Test Branch",
                                          "zip":"00000","branch_id":"123","authorization_confirmed":False}]}))
            stores,providers,coupons,errors=load_config(path)
            self.assertFalse(providers)
            self.assertIn("rights",errors[0])
