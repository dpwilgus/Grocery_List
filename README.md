# Grocery_List

Compare the cost of a shopping basket across grocery stores and generate separate shopping lists. Plan fresh, practical meals and turn their ingredients into a combined grocery list.

**Initial release:** a working local comparison engine using clearly labeled synthetic demo catalogs or your own exported prices. Live chain-specific integrations are planned, not yet implemented. No demo price is current or representative of a real store.

## Quick start

Python 3.10+ and the standard library only. From the repository root:

```bash
python3 -m grocery_list compare --list examples/shopping_list_demo.csv --stores examples/stores_demo.json --output reports/demo
python3 -m grocery_list recipes
python3 -m grocery_list meal-plan lemon-chicken chickpea-bowls --servings 2 --output reports/meals.csv
python3 -m grocery_list compare --list reports/meals.csv --stores examples/stores_demo.json --max-stores 2 --visit-cost 2.50 --output reports/meal-comparison
python3 -m unittest discover -s tests -v
```

The tool creates a summary and separate CSV lists for recommended stores. Reports include whole packages required, per-package price, coupon discount, checkout amount, estimated rewards, effective amount, location, source and timestamp. Missing or failed items are explicitly listed; a nonzero exit status signals a partial result.

## How comparison works

1. Accept a CSV shopping list (item_key, name, quantity, unit, perishable). Use the same item key for equivalent products; don't equate different brands, grades, dietary requirements or pack contents unless appropriate.
2. Request quotes using each configured provider and store location. Amazon is nonperishable-only. Other restrictions can also be set per store.
3. Normalize count, mass and volume units separately (each, oz/lb/g/kg, fl oz/ml/l). Calculate the integer number of packages needed, never compare package sticker prices alone.
4. Apply the best eligible configured item coupon (not stacking) and estimated store card reward rate on post-coupon checkout spend.
5. Minimize effective basket cost, optionally limiting stores and adding an estimated cost per store visit. Prefer covering the most requested items before minimizing cost. Up to twelve configured stores are supported.
6. Write the shopping list for each chosen store.

Sales tax, shipping, delivery fees, subscriptions, fuel points, price-matching and minimum order thresholds are not yet modeled. A real shopping plan may require adjustment. For Amazon, eligibility and shipping should be checked manually.

### Coupons and credit cards

Copy the demo store config into ignored `private/` and replace example values with your own. Set `rewards_percent` per store to your applicable, verified card's rewards rate (0–100). Coupons use `store`, `item_key`, `description`, either `fixed_per_package` or `percent`, and `max_packages`. Only one applicable coupon is used for each item; coupon availability, expiry, loyalty membership, redemption requirements, product matching and credit-card reward caps must be verified before entry. Rewards are an estimate and not money removed at checkout. Do not enter any card numbers or account credentials.

## Price providers

A store adapter implements `search(item) -> list[Offer]`. Two adapters exist:

- **catalog** reads a CSV for a named store and location. Use manual observations or authorized exported data. Catalog observations are not freshness-validated; the timestamp is preserved.
- **json_api** issues an HTTPS GET to an explicitly authorized, normalized feed, passing item_key, q and location. Optional bearer token is read from a configured environment variable, not Git. Responses must contain location, currency (USD), and offers with item_key, product, package_quantity, unit, price, available, observed_at (timezone-aware ISO datetime), and source. It bounds request size, sets a timeout and request delay, rejects redirects, ignores mismatched/stale quotes, and reports failures instead of inventing prices. Default freshness is 24 hours. It is not a drop-in adapter for arbitrary retailers.

### Retailer roadmap

| Chain | Next step |
|---|---|
| Wegmans | Verify authorized store-specific pricing feed or catalog export |
| Trader Joe's | Verify regional price availability; manual observations until an authorized source is established |
| Harris Teeter | Evaluate an approved grocery API and store-location coverage |
| ALDI | Verify localized catalog/partner data access |
| Walmart | Evaluate appropriate consumer/affiliate pricing access; marketplace seller APIs are not assumed to be consumer store prices |
| Target | Verify approved price feed and location/fulfillment coverage |
| Amazon | Evaluate approved product-price API for shelf-stable products only |

Do not bypass website controls, automate private endpoints without permission, or treat search snippets as confirmed checkout prices. Some stores may not provide programmatic access; manual price CSV remains the fallback. Store location, shipping/pickup mode, loyalty pricing, product matching, source timestamps, rate limits and applicable API terms must be validated before each integration is enabled.

## Meal planning

The included three original, vegetable-forward recipes demonstrate portions, cook times, ingredients and simple preparation. Recipe selections can be scaled and consolidated into a shopping CSV. Pantry staples (oil, spices, seasonings) should be checked separately. Future work: more original recipes, ingredient reuse, pantry deductions, dietary and allergen preferences, price-based suggestions, servings, weekly menus and editable meal plans.

## Roadmap

- [x] CLI, reusable providers, cost optimization, CSV exports, tests and synthetic examples.
- [ ] Select nearby store locations and research approved APIs/access.
- [ ] Add individually tested live adapters with accurate product matching, freshness and failures.
- [ ] Add rule-based coupons, card- and category-specific reward programs and opt-in cash-back caps.
- [ ] Add optional simple shopping and meal-planning UI.
- [ ] Persist historical price observations locally to recognize price trends.

## Privacy

Keep personal shopping lists, location-specific configuration, coupons, credentials and reports in ignored private/data/reports folders. Public repository examples are synthetic. Never commit API keys or financial/payment data. No purchases are made by the application.
