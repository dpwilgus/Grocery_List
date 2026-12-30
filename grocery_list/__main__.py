from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path
from urllib.error import URLError

from .compare import optimize
from .config import load_config
from .models import display, money, read_items
from .recipes import RECIPES, meal_list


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


def compare(args):
    items = read_items(args.list)
    stores, providers, coupons, errors = load_config(args.stores)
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
    plan = optimize(items, stores, offers, coupons, visit_cost=money(args.visit_cost), max_stores=args.max_stores)
    args.output.mkdir(parents=True, exist_ok=False)
    fields = ("item", "requested quantity", "requested unit", "product", "packages", "package quantity", "unit",
              "price per package", "coupon savings", "coupon", "checkout", "estimated rewards", "net after rewards",
              "location", "observed at", "source")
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
             display(p.estimated_rewards), display(p.effective_cost), store.location, p.offer.observed_at, p.offer.source) for p in picks
        ])
        lines.extend([f"## {store.name} — checkout ${display(sum(p.checkout for p in picks))}",
                      *[f"- {p.packages} × {p.offer.product} — ${display(p.checkout)}" for p in picks], ""])
    if plan.missing:
        lines += ["## Missing or excluded", *[f"- {i.name}" for i in plan.missing], ""]
        write_csv(args.output / "missing.csv", ("item", "quantity", "unit"),
                  [(i.name, str(i.quantity), i.unit) for i in plan.missing])
    if errors:
        lines += ["## Provider warnings", *[f"- {e}" for e in errors], "",
                  "Some providers failed; this is not a complete store comparison."]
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare shopping baskets and generate meal-plan grocery lists")
    commands = parser.add_subparsers(dest="command", required=True)
    compare_parser = commands.add_parser("compare", help="Generate store-by-store shopping lists")
    compare_parser.add_argument("--list", required=True, type=Path)
    compare_parser.add_argument("--stores", required=True, type=Path)
    compare_parser.add_argument("--output", required=True, type=Path)
    compare_parser.add_argument("--max-stores", type=int)
    compare_parser.add_argument("--visit-cost", default="0")
    compare_parser.set_defaults(run=compare)
    recipes_parser = commands.add_parser("recipes", help="Browse original meal suggestions")
    recipes_parser.add_argument("--tag", choices=sorted({tag for recipe in RECIPES.values() for tag in recipe.tags}))
    recipes_parser.set_defaults(run=recipes)
    meal_parser = commands.add_parser("meal-plan", help="Combine recipe ingredients into an input shopping list")
    meal_parser.add_argument("recipes", nargs="+", choices=list(RECIPES))
    meal_parser.add_argument("--servings", type=int, default=2)
    meal_parser.add_argument("--output", required=True, type=Path)
    meal_parser.set_defaults(run=meal_plan)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
