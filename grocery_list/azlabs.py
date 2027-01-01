"""Shopper-initiated access to the documented AZ Labs Grocery Data API.

The free pilot deliberately uses only free-plan stores. This is not a retailer
endorsement or blanket permission to use a retailer's data. Each configured
source requires independently confirmed use rights. No raw prices are cached
on disk; no private retailer endpoints, credentials or automated checkout.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from .models import Item, Offer, Store, decimal, money, scaled
from .providers import NoRedirect

ENDPOINT = "https://azlabs.ai/api/v1/grocery/search"
FREE_RETAILERS = {"Target": "us_target", "Trader Joe's": "us_traderjoes",
                  "Whole Foods Market": "us_wholefoods"}
ALLOWED_CHANNELS = {"online_storefront", "store_advertised", "shelf_scan"}


class LivePriceError(ValueError):
    """Safe, user-facing error; never includes API bodies or credentials."""


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing date")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    return stamp


def parse_pack(size):
    """Accept only a single explicit total package size; no inferred multipacks."""
    if not isinstance(size, str):
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(fl\.?\s*oz|oz|lbs?|g|kg|ml|l|gal|qt|pt|ct|count|each)\s*", size, re.I)
    if not m:
        return None
    qty = decimal(m[1], positive=True)
    unit = re.sub(r"\s+", " ", m[2].lower().replace(".", ""))
    if unit.replace(" ", "") == "floz":
        unit = "fl oz"
    if unit in ("gal", "qt", "pt"):
        return qty * {"gal":128,"qt":32,"pt":16}[unit], "fl oz"
    unit = {"lbs":"lb","ct":"each","count":"each"}.get(unit,unit)
    return qty, unit


def matching_pack(actual, expected):
    if not actual:
        return False
    ad, av = scaled(*actual)
    ed, ev = scaled(*expected)
    # Decimal metric conversion is approximate. Allow only rounding at unit labels.
    return ad == ed and (av == ev or (actual[1] != expected[1] and abs(av-ev) <= ev/200))


def safe_link(value):
    if not isinstance(value, str) or not value:
        return False
    p = urlsplit(value)
    return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password


class AZLabsClient:
    """Shared, bounded request budget and rate limit for one CLI session."""
    def __init__(self, *, token=None, opener=None, max_requests=25, delay_seconds=1):
        self.token = token if token is not None else os.environ.get("AZLABS_API_KEY")
        if not self.token or not isinstance(self.token,str) or any(c in self.token for c in "\r\n"):
            raise LivePriceError("Set AZLABS_API_KEY locally; no key has been configured.")
        if type(max_requests) is not int or not 1 <= max_requests <= 50:
            raise ValueError("Free session request cap must be 1–50")
        self.limit, self.count = max_requests, 0
        self.delay = delay_seconds
        self.last_request = None
        self.blocked = False
        self.opener = opener or build_opener(NoRedirect())

    def search(self, slug, zip_code, query):
        if self.blocked or self.count >= self.limit:
            raise LivePriceError("Free API request limit reached or access paused; no more requests this session.")
        if slug not in FREE_RETAILERS.values():
            raise LivePriceError("Retailer not supported on this free-tier pilot.")
        if self.last_request is not None:
            time.sleep(max(0,self.delay-(time.monotonic()-self.last_request)))
        params = urlencode({"q":query,"country":"us","store":slug,"zip":zip_code,"limit":20})
        request = Request(f"{ENDPOINT}?{params}",headers={"Authorization":f"Bearer {self.token}",
            "Accept":"application/json","User-Agent":"Grocery_List/0.3","X-AZLabs-Client":"direct"})
        self.count += 1
        self.last_request = time.monotonic()
        try:
            with self.opener.open(request,timeout=25) as response:
                data = response.read(2_000_001)
                headers = getattr(response,"headers",{})
                if headers.get("X-AZL-RateLimit-Remaining") == "0" or headers.get("X-AZL-Quota-Remaining") == "0":
                    self.blocked = True
        except HTTPError as exc:
            if exc.code in (401,403,429):
                self.blocked=True
                raise LivePriceError("API key, plan or quota refused; stopped further requests.") from None
            raise LivePriceError("Price service returned an HTTP error.") from None
        except OSError:
            raise LivePriceError("Price service unreachable.") from None
        if len(data)>2_000_000:
            raise LivePriceError("Price service response too large.")
        try:
            payload=json.loads(data)
        except (ValueError,UnicodeError):
            raise LivePriceError("Price service returned invalid JSON.") from None
        if not isinstance(payload,dict) or payload.get("country")!="US" or payload.get("currency")!="USD":
            raise LivePriceError("Price service returned a different country/currency or malformed response.")
        errors=payload.get("errors")
        if not isinstance(errors,dict) or slug in errors:
            raise LivePriceError("Retailer returned an error; stale fallback prices not used.")
        if not isinstance(payload.get("products"),list) or not isinstance(payload.get("stores"),list) or slug not in payload["stores"]:
            raise LivePriceError("Requested retailer was omitted or response malformed.")
        if any(not isinstance(row,dict) for row in payload["products"]):
            raise LivePriceError("Malformed product record.")
        return [row for row in payload["products"] if row.get("store")==slug]


class AZLabsProvider:
    """Strict product-ID, package, branch, freshness, price-channel and stock validation."""
    def __init__(self, store: Store, client: AZLabsClient, *, zip_code, branch_id="",
                 products=None, authorization_confirmed=False, now=None):
        if authorization_confirmed is not True:
            raise LivePriceError("Confirm retailer/data-source use rights before enabling this pilot.")
        if store.name not in FREE_RETAILERS:
            raise ValueError("Retailer not in free pilot")
        if not isinstance(zip_code,str) or not re.fullmatch(r"\d{5}",zip_code):
            raise ValueError("A five-digit US ZIP is required")
        if not isinstance(branch_id,str) or (branch_id and not re.fullmatch(r"[A-Za-z0-9_-]{1,60}",branch_id)):
            raise ValueError("Branch ID must be a verified string")
        self.store,self.client,self.zip_code,self.branch_id=store,client,zip_code,branch_id
        self.slug=FREE_RETAILERS[store.name]
        self.now=now or (lambda:datetime.now(timezone.utc))
        self.products={}
        if products is not None and not isinstance(products,dict):
            raise ValueError("Product mappings must be an object")
        for key, rows in (products or {}).items():
            if not isinstance(rows,list) or not rows:
                raise ValueError("Use a list of reviewed products per item")
            mappings={}
            for row in rows:
                pid=row["product_id"]
                if not isinstance(pid,str) or not pid or pid in mappings:
                    raise ValueError("Product ID missing/duplicated")
                qty,unit=decimal(row["package_quantity"],positive=True),row["unit"]
                scaled(qty,unit)
                mappings[pid]=(qty,unit)
            self.products[key]=mappings

    def discover(self,item: Item):
        return self.client.search(self.slug,self.zip_code,item.name)

    def branch_match(self,row):
        return (bool(self.branch_id) and row.get("locationStatus")=="exact"
                and row.get("priceBranchVerified") is True and row.get("pricingScope")=="branch"
                and str(row.get("branchId",""))==self.branch_id
                and str(row.get("requestedBranchId",""))==self.branch_id
                and (row.get("requestedPostcode") in (None,self.zip_code)))

    def search(self,item: Item):
        mappings=self.products.get(item.key)
        if not mappings:
            return []
        if not self.branch_id:
            raise LivePriceError("Verify a branch ID with live-discover first.")
        offers=[]
        now=self.now()
        for row in self.discover(item):
            product_id=row.get("productId")
            if not isinstance(product_id,str) or product_id not in mappings:
                continue
            if not self.branch_match(row) or row.get("sourceKind")!="catalogue" or row.get("priceChannel") not in ALLOWED_CHANNELS:
                continue
            stock=row.get("stockState")
            if stock not in ("in_stock","unknown") or (stock=="in_stock" and row.get("inStock") is not True):
                continue
            if stock=="unknown" and row.get("inStock") is True:
                continue
            if row.get("cacheStatus") not in ("hit","miss","fresh","refreshing"):
                continue
            pack=parse_pack(row.get("size"))
            if not matching_pack(pack,mappings[product_id]):
                continue
            # Do not assume member, multibuy, coupon or conditional promotional prices.
            if row.get("promotions") or row.get("offerTerms") or row.get("memberPrice") is not None:
                continue
            if row.get("regularPrice") is not None and row.get("price")!=row["regularPrice"]:
                continue
            if not isinstance(row.get("name"),str) or not row["name"].strip():
                continue
            if not safe_link(row.get("url")) or not isinstance(row.get("priceLocation"),str) or not row["priceLocation"].strip():
                continue
            try:
                stamp=timestamp(row.get("fetchedAt"))
                if not now-timedelta(minutes=10)<=stamp<=now+timedelta(minutes=1):
                    continue
                observed=row.get("observedAt")
                if observed is not None:
                    if not isinstance(observed,str) or not now.date()-timedelta(days=1)<=date.fromisoformat(observed)<=now.date():
                        continue
                age=row.get("cacheAgeSeconds")
                if age is not None and (type(age) not in (int,float) or not 0<=age<=600):
                    continue
                price=money(row["price"])
                if not price:
                    continue
            except (ValueError,TypeError,KeyError):
                continue
            # Preserve original date, location, stock, channel, attribution and links.
            evidence={key:row[key] for key in ("productId","fetchedAt","observedAt","priceLocation","branchId",
                "requestedBranchId","requestedPostcode","stockState","priceChannel","sourceKind","sourceAttribution",
                "url","retailerUrl","checkoutUrl","cacheStatus","cacheAgeSeconds") if key in row}
            source="AZ Labs shopper-session; "+json.dumps(evidence,ensure_ascii=False,sort_keys=True)
            qty,unit=pack
            offers.append(Offer(item.key,self.store.name,row["name"],qty,unit,price,stock=="in_stock",
                stamp.isoformat(),source,listed_only=stock=="unknown",session_only=True))
        return offers


def discovery_summary(row):
    """Display (not persist) candidate data, including unverified national prices."""
    pack=parse_pack(row.get("size"))
    return json.dumps({
        "product_id":row.get("productId"), "name":row.get("name"),
        "package_quantity":str(pack[0]) if pack else None, "unit":pack[1] if pack else None,
        "listed_price":row.get("price"), "regular_price":row.get("regularPrice"),
        **{key:row[key] for key in ("priceLocation","pricingScope","locationStatus","priceBranchVerified",
          "branchId","requestedBranchId","requestedPostcode","storeLocation","stockState","inStock","priceChannel",
          "sourceKind","sourceAttribution","fetchedAt","observedAt","cacheStatus","cacheAgeSeconds","url","retailerUrl",
          "checkoutUrl","promotions","offerTerms","memberPrice") if key in row}},ensure_ascii=False)
