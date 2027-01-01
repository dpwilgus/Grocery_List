from __future__ import annotations

import argparse
import csv
import re
import sys
import sqlite3
from pathlib import Path
from urllib.error import URLError

from .compare import optimize, candidate
from .config import load_config
from .models import display, money, read_items
from .recipes import RECIPES, meal_list
from .history import record, history_rows
from .manual import FIELDS, manual_rows


def safe_cell(value):
    # Avoid spreadsheet formula injection in imported provider strings.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(fields)
        writer.writerows([[safe_cell(v) for v in row] for row in rows])


def collect_offers(items, stores, providers, errors):
    offers = []
    for store in stores:
        if store.name not in providers:
            continue
        for item in items:
            if (store.nonperishable_only or store.name.casefold() == "amazon") and item.perishable:
                continue
            try:
                offers.extend(providers[store.name].search(item))
            except (OSError, URLError, ValueError, TypeError, KeyError):
                # No exception body/headers are printed (could contain a credential).
                errors.append(f"{store.name}: request failed for {item.name}")
    return offers


def compare(args):
    items = read_items(args.list)
    stores, providers, coupons, errors = load_config(args.stores)
    offers = collect_offers(items, stores, providers, errors)
    plan = optimize(items, stores, offers, coupons, visit_cost=money(args.visit_cost),
                    max_stores=args.max_stores, allow_observed=args.allow_observed)
    if args.history:
        record(args.history, stores, offers)
    notices = []
    if any(o.observed_only for o in offers):
        notices.append("Open Prices observations are not live or stock-confirmed. "
                      + ("Included for estimates only." if args.allow_observed else "Excluded unless --allow-observed is supplied."))
    args.output.mkdir(parents=True, exist_ok=False)
    fields = ("item", "requested quantity", "requested unit", "product", "packages", "package quantity", "unit",
              "price per package", "coupon savings", "coupon", "checkout", "estimated rewards", "net after rewards",
              "location", "observed at", "source", "availability", "reward program")
    demo = any("SYNTHETIC DEMO" in offer.source for offer in offers)
    title = "# Grocery comparison — SYNTHETIC DEMO (not live)" if demo else "# Grocery comparison"
    lines = [title, "", "Estimates only. Check coupon eligibility, actual availability, prices and terms before buying.",
             f"Checkout total (before tax/fees): ${display(plan.checkout)}",
             f"Estimated card rewards: ${display(plan.rewards)}", f"Estimated visit cost: ${display(plan.trip_cost)}",
             f"Estimated effective cost: ${display(plan.estimated_cost)}",
             f"Coverage: {len(plan.picks)}/{len(items)} requested items", ""]
    for index, store in enumerate(stores, 1):
        picks = [p for p in plan.picks if p.offer.store == store.name]
        if not picks:
            continue
        filename = f"{index:02d}-{re.sub(r'[^a-z0-9]+', '-', store.name.lower()).strip('-')}.csv"
        write_csv(args.output / filename, fields, [
            (p.item.name, str(p.item.quantity), p.item.unit, p.offer.product, p.packages, str(p.offer.package_quantity),
             p.offer.unit, display(p.offer.price), display(p.coupon_savings), p.coupon_description, display(p.checkout),
             display(p.estimated_rewards), display(p.effective_cost), store.location, p.offer.observed_at, p.offer.source, "UNVERIFIED" if p.offer.observed_only else "Reported available", store.reward_name) for p in picks
        ])
        lines.extend([f"## {store.name} — checkout ${display(sum(p.checkout for p in picks))}",
                      *[f"- {p.packages} × {p.offer.product} — ${display(p.checkout)}" for p in picks], ""])
    # Auditable all-store matrix; blank price is not zero and is not a quote.
    coverage = []
    for item in items:
        for store in stores:
            observed = [o for o in offers if o.item_key == item.key and o.store == store.name]
            candidates = [p for o in observed if (p := candidate(item, o, store, coupons,
                                                                            allow_observed=args.allow_observed)) is not None]
            if candidates:
                pick = min(candidates, key=lambda p: (p.effective_cost,p.checkout,p.offer.product))
                coverage.append((item.name,store.name,store.location,pick.offer.product,display(pick.checkout),
                                 display(pick.effective_cost),"Historical estimate" if pick.offer.observed_only else "Quote/observation",pick.offer.observed_at,pick.offer.source))
            else:
                reason = "Excluded (perishable)" if (store.nonperishable_only or store.name.casefold()=="amazon") and item.perishable else "No comparable quote"
                coverage.append((item.name,store.name,store.location,"","","",reason,"",""))
    write_csv(args.output / "all-store-comparison.csv",
              ("item","store","location","product","checkout","effective cost","status","observed at","source"), coverage)
    eligible = [r for r in coverage if r[6] != "Excluded (perishable)"]
    quoted = sum(bool(r[3]) for r in eligible)
    lines += [f"Store/item coverage: {quoted}/{len(eligible)} eligible combinations.", ""]
    if quoted < len(eligible):
        notices.append("Some stores or items have no comparable quote; the cheapest result is only among available comparable prices.")
    if plan.missing:
        lines += ["## Missing or excluded", *[f"- {i.name}" for i in plan.missing], ""]
        write_csv(args.output / "missing.csv", ("item", "quantity", "unit"),
                  [(i.name, str(i.quantity), i.unit) for i in plan.missing])
    if errors:
        lines += ["## Provider warnings", *[f"- {e}" for e in errors], "",
                  "Some providers failed; this is not a complete store comparison."]
    if notices:
        lines += ["## Comparison limitations", *[f"- {n}" for n in notices], ""]
    lines += ["Prices are estimates based on the configured source. Catalog observations can be stale or synthetic. Rewards may post later; they are not checkout discounts."]
    (args.output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if plan.missing or errors else 0


def recipes(args):
    for key, recipe in RECIPES.items():
        if args.tag and args.tag not in recipe.tags:
            continue
        print(f"{key}: {recipe.name} | {recipe.minutes} min | {recipe.servings} servings | {', '.join(recipe.tags)}")
        for item in recipe.ingredients:
            print(f"  {item.quantity} {item.unit} {item.name}")
        for step in recipe.steps:
            print(f"  - {step}")
    print("Check your pantry for cooking oil, herbs and seasonings; these are not included in the ingredient lists.")
    return 0


def meal_plan(args):
    items = meal_list(args.recipes, args.servings)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output, ("item_key", "name", "quantity", "unit", "perishable"),
              [(i.key, i.name, str(i.quantity), i.unit, str(i.perishable).lower()) for i in items])
    print(f"Combined {len(args.recipes)} recipes into {len(items)} ingredients at {args.servings} servings per recipe.")
    print("Check pantry staples and seasonings separately.")
    return 0


def suggest(args):
    selected = {key: meal_list([key], args.servings) for key, recipe in RECIPES.items()
                if (not args.tag or args.tag in recipe.tags) and recipe.minutes <= args.max_minutes}
    if not selected:
        raise ValueError("No recipes match your filters")
    stores, providers, coupons, errors = load_config(args.stores)
    # One query per distinct ingredient per store, shared across all eligible recipes.
    unique = {item.key: item for items in selected.values() for item in items}
    offers = collect_offers(list(unique.values()), stores, providers, errors)
    results = []
    for key, items in selected.items():
        plan = optimize(items, stores, offers, coupons, visit_cost=money(args.visit_cost),
                        max_stores=args.max_stores)
        results.append((key, plan))
    results.sort(key=lambda pair: (bool(pair[1].missing), pair[1].estimated_cost if not pair[1].missing else 0, pair[0]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    demo = any("synthetic demo" in offer.source.casefold() for offer in offers)
    write_csv(args.output, ("recipe_key", "recipe", "servings", "minutes", "checkout", "estimated effective cost",
                            "missing ingredients", "status"),
              [(key, RECIPES[key].name, args.servings, RECIPES[key].minutes,
                display(plan.checkout) if not plan.missing else "",
                display(plan.estimated_cost) if not plan.missing else "",
                "; ".join(i.name for i in plan.missing),
                ("SYNTHETIC DEMO; " if demo else "") + ("Incomplete quotes" if plan.missing else "Complete ingredients; only configured comparable quotes")
                ) for key, plan in results])
    if any("synthetic demo" in offer.source.casefold() for offer in offers):
        print("SYNTHETIC DEMO: not live prices.")
    for key, plan in results:
        print(f"{key}: " + ("incomplete comparison" if plan.missing else f"estimated basket ${display(plan.estimated_cost)}"))
    for error in errors:
        print(error)
    print("Actual checkout and store coverage may differ. Oil/seasonings not included.")
    return 1 if errors or all(plan.missing for _, plan in results) else 0


def manual_template(args):
    items = read_items(args.list)
    stores, _, _, _ = load_config(args.stores)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output, FIELDS, manual_rows(items,stores))
    print("Fill confirmed package sizes, prices, availability, timestamps and sources; leave unknown price cells blank.")
    return 0


def export_history(args):
    rows = history_rows(args.db)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.output, ("store","location","item_key","product","package_quantity","unit","price","available","observed_at","source"),
              [(*row[:6],display(row[6]),"true" if row[7] else "false",*row[8:]) for row in rows])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare shopping baskets and generate meal-plan grocery lists")
    commands = parser.add_subparsers(dest="command", required=True)
    compare_parser = commands.add_parser("compare", help="Generate store-by-store shopping lists")
    compare_parser.add_argument("--list", required=True, type=Path)
    compare_parser.add_argument("--stores", required=True, type=Path)
    compare_parser.add_argument("--output", required=True, type=Path)
    compare_parser.add_argument("--max-stores", type=int)
    compare_parser.add_argument("--visit-cost", default="0")
    compare_parser.add_argument("--allow-observed", action="store_true", help="Include dated Open Prices estimates without stock verification")
    compare_parser.add_argument("--history", type=Path, help="Optional local price history DB; only use when data source permits retention")
    compare_parser.set_defaults(run=compare)
    manual = commands.add_parser("price-template", help="Prepare blank per-store observations for manual collection")
    manual.add_argument("--list", required=True, type=Path)
    manual.add_argument("--stores", required=True, type=Path)
    manual.add_argument("--output", required=True, type=Path)
    manual.set_defaults(run=manual_template)
    historic = commands.add_parser("price-history", help="Export local price observation history")
    historic.add_argument("--db", required=True, type=Path)
    historic.add_argument("--output", required=True, type=Path)
    historic.set_defaults(run=export_history)
    recipes_parser = commands.add_parser("recipes", help="Browse original meal suggestions")
    recipes_parser.add_argument("--tag", choices=sorted({tag for recipe in RECIPES.values() for tag in recipe.tags}))
    recipes_parser.set_defaults(run=recipes)
    meal_parser = commands.add_parser("meal-plan", help="Combine recipe ingredients into an input shopping list")
    meal_parser.add_argument("recipes", nargs="+", choices=list(RECIPES))
    meal_parser.add_argument("--servings", type=int, default=2)
    meal_parser.add_argument("--output", required=True, type=Path)
    meal_parser.set_defaults(run=meal_plan)
    suggested = commands.add_parser("suggest", help="Rank original recipes by complete quoted basket costs")
    suggested.add_argument("--stores", required=True, type=Path)
    suggested.add_argument("--output", required=True, type=Path)
    suggested.add_argument("--servings", type=int, default=2)
    suggested.add_argument("--tag", choices=sorted({tag for recipe in RECIPES.values() for tag in recipe.tags}))
    suggested.add_argument("--max-minutes", type=int, default=60)
    suggested.add_argument("--max-stores", type=int)
    suggested.add_argument("--visit-cost", default="0")
    suggested.set_defaults(run=suggest)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
