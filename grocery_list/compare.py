from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING
from itertools import combinations

from .models import Coupon, Item, Offer, Store, rounded_cents, scaled


@dataclass(frozen=True)
class Pick:
    item: Item
    offer: Offer
    packages: int
    checkout: int
    coupon_savings: int
    coupon_description: str
    estimated_rewards: int

    @property
    def effective_cost(self) -> int:
        return self.checkout - self.estimated_rewards


@dataclass(frozen=True)
class Plan:
    picks: list[Pick]
    missing: list[Item]
    trip_cost: int

    @property
    def checkout(self) -> int:
        return sum(row.checkout for row in self.picks)

    @property
    def rewards(self) -> int:
        return sum(row.estimated_rewards for row in self.picks)

    @property
    def estimated_cost(self) -> int:
        return self.checkout - self.rewards + self.trip_cost


def candidate(item: Item, offer: Offer, store: Store, coupons: list[Coupon], *, allow_observed: bool = False, allow_listed: bool = False) -> Pick | None:
    if (offer.listed_only and not allow_listed) or (offer.observed_only and not allow_observed):
        return None
    if ((not offer.available and not ((allow_observed and offer.observed_only) or (allow_listed and offer.listed_only))) or offer.item_key != item.key or offer.store != store.name
            or ((store.nonperishable_only or store.name.casefold() == "amazon") and item.perishable)):
        return None
    wanted_dim, amount = scaled(item.quantity, item.unit)
    package_dim, package = scaled(offer.package_quantity, offer.unit)
    if wanted_dim != package_dim:
        return None
    packages = int((amount / package).to_integral_value(rounding=ROUND_CEILING))
    total = packages * offer.price
    possible = [(0, "")]
    for coupon in coupons:
        if (coupon.store == store.name and coupon.item_key == item.key
                and (not coupon.product or coupon.product.casefold() == offer.product.casefold())):
            discounted = min(packages, coupon.max_packages)
            per_pack = min(offer.price, coupon.fixed_cents or rounded_cents(offer.price * coupon.percent / 100))
            possible.append((discounted * per_pack, coupon.description))
    savings, description = max(possible)
    checkout = total - savings
    rewards = rounded_cents(checkout * store.rewards_percent / 100)
    return Pick(item, offer, packages, checkout, savings, description, rewards)


def optimize(items: list[Item], stores: list[Store], offers: list[Offer], coupons: list[Coupon], *,
             visit_cost: int = 0, max_stores: int | None = None, allow_observed: bool = False, allow_listed: bool = False) -> Plan:
    if not 1 <= len(stores) <= 12 or len({s.name for s in stores}) != len(stores):
        raise ValueError("Configure one to twelve uniquely named stores")
    if max_stores is None:
        max_stores = len(stores)
    if not 1 <= max_stores <= len(stores) or visit_cost < 0:
        raise ValueError("Invalid maximum stores or visit cost")
    by_store: dict[tuple[str, str], Pick] = {}
    for item in items:
        for store in stores:
            matches = [p for offer in offers if (p := candidate(item, offer, store, coupons, allow_observed=allow_observed, allow_listed=allow_listed)) is not None]
            if matches:
                by_store[item.key, store.name] = min(matches, key=lambda p: (p.effective_cost, p.checkout, p.offer.product))
    best = None
    best_key = None
    for count in range(1, max_stores + 1):
        for subset in combinations(sorted(s.name for s in stores), count):
            picks, missing = [], []
            for item in items:
                options = [by_store[item.key, name] for name in subset if (item.key, name) in by_store]
                if options:
                    picks.append(min(options, key=lambda p: (p.effective_cost, p.checkout, p.offer.store)))
                else:
                    missing.append(item)
            visits = len({p.offer.store for p in picks})
            plan = Plan(picks, missing, visits * visit_cost)
            key = (len(missing), plan.estimated_cost, plan.checkout, visits, subset)
            if best is None or key < best_key:
                best, best_key = plan, key
    return best
