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

Copy the demo store config into ignored `private/` and replace example values with your own. Set `rewards_percent` per store to your applicable, verified card's rewards rate (0–100). Coupons use `store`, `item_key`, `description`, either `fixed_per_package` or `percent`, and `max_packages`. Optional `product` requires an exact package product name; `starts` and `expires` (YYYY-MM-DD) enforce dates, and `reward_name` identifies a store's chosen card program. Only one applicable coupon is used for each item; coupon availability, expiry, loyalty membership, redemption requirements, product matching and credit-card reward caps must be verified before entry. Rewards are an estimate and not money removed at checkout. Do not enter any card numbers or account credentials.

## Experimental live retailer pricing (free-first)

See [live pricing setup and retailer coverage](docs/live-pricing.md). The new AZ Labs pilot is a documented, shopper-initiated API connector for Target and Trader Joe's (Whole Foods is available as an optional additional free-plan store). It validates **exact** store branch, approved product ID, package size, stock state, source and freshness. Unknown-stock branch listings require the explicit `--allow-listed` flag. National/default-location prices, promotional/loyalty ambiguity, sample and stale results are excluded. Credentials and permissions are required before enabling; the checked-in template is intentionally disabled.

Free tier: 250 credits per month, up to 50 per day; no card or paid plan is required for eligible stores. No automatic retries or background requests. Live price data is shown only during the active CLI session, not persisted into price history or the CSV exports. Unpriced per-store shopping lists remain available.

## Price providers

A store adapter implements `search(item) -> list[Offer]`. Four adapters exist:

- **azlabs**: see the [live pilot](docs/live-pricing.md) for exact branch and product approval, source-use permission, quotas and session-only pricing.
- **catalog** reads a CSV for a named store and location. Use manual observations or authorized exported data. Set `max_age_hours` (1–168) for freshness validation and newest-per-package selection. The real-use template sets 48 hours; the synthetic demo deliberately does not expire.
- **json_api** issues an HTTPS GET to an explicitly authorized, normalized feed, passing item_key, q and location. Optional bearer token is read from a configured environment variable, not Git. Responses must contain location, currency (USD), and offers with item_key, product, package_quantity, unit, price, available, observed_at (timezone-aware ISO datetime), and source. It bounds request size, sets a timeout and request delay, rejects redirects, ignores mismatched/stale quotes, and reports failures instead of inventing prices. Default freshness is 24 hours. It is not a drop-in adapter for arbitrary retailers.

- **open_prices** issues a GET to [Open Food Facts Open Prices](https://prices.openfoodfacts.org/api/docs), using an explicitly verified store location ID and exact product UPC/GTIN mapping. It returns recent, USD, non-discounted package-price observations only, **not** current retailer quotes or stock availability. By default these are excluded from optimization; use `--allow-observed` for historical estimates only. Dates, source attribution and unverified availability are preserved. Requests are bounded, throttled, and stopped on rate-limit/access denial. Coverage may be sparse. No API key is required; set an app contact in local config. Open Prices data is [ODbL-licensed](https://world.openfoodfacts.org/data), so review its terms before redistribution; the local history database excludes these observations.

Example provider entry (IDs and UPC below are illustrative placeholders, not verified products/locations):

```json
{
  "name": "Wegmans",
  "provider": "open_prices",
  "location": "YOUR EXACT STORE LOCATION",
  "location_id": 123,
  "contact": "your-contact@example.invalid",
  "max_age_days": 14,
  "products": {
    "rice": [
      {"code": "012345678901", "product": "Verified rice product", "package_quantity": "2", "unit": "lb"}
    ]
  }
}
```

Find store IDs in the Open Prices location endpoint/docs; verify the exact address and location ID, then verify each barcode and package size against the product. No local location IDs, products, stock status, or prices have been pre-verified. The API response handling is tested with mock responses, not a live local store request.

### Start using the seven stores with verified manual prices

```bash
mkdir -p private
cp examples/stores_template.json private/stores.json
cp examples/shopping_list_demo.csv private/shopping.csv
# Edit both files: exact locations, items, rewards and any coupons.
python3 -m grocery_list price-template --list private/shopping.csv --stores private/stores.json --output private/prices_review.csv
# Fill the template in Numbers or another CSV editor before running:
python3 -m grocery_list compare --list private/shopping.csv --stores private/stores.json --output reports/real-comparison --history data/prices.sqlite3
python3 -m grocery_list price-history --db data/prices.sqlite3 --output reports/price-history.csv
```

For each confirmed package enter size, unit, price in USD, true/false availability, timezone-aware observation timestamp (e.g. `2026-12-31T10:30:00-05:00`) and source. Leave unconfirmed prices blank. Amazon perishable rows are excluded. All-store comparison CSV shows coverage and individual available quote estimates; missing quotes remain blank. This is the best result among comparable configured sources, not a guarantee of the cheapest possible local price. Only use history for sources allowing local retention; synthetic and Open Prices observations are excluded.

### Retailer roadmap

| Chain | Next step |
|---|---|
| Wegmans | Verify authorized store-specific pricing feed or catalog export |
| Trader Joe's | Verify regional price availability; manual observations until an authorized source is established |
| Harris Teeter | Evaluate Kroger/Harris Teeter [developer API](https://developer.kroger.com/) access and obtain explicit permission for price comparison before enabling |
| ALDI | Verify localized catalog/partner data access |
| Walmart | Verify comparison rights and localized price access; [affiliate API](https://affiliates.walmart.com/) is not assumed authorized for this use |
| Target | Verify approved price feed and location/fulfillment coverage |
| Amazon | Evaluate [Amazon Creators API](https://affiliate-program.amazon.com/creatorsapi) eligibility and comparison/use terms for shelf-stable items only |

Do not bypass website controls, automate private endpoints without permission, or treat search snippets as confirmed checkout prices. Some stores may not provide programmatic access; manual price CSV remains the fallback. Store location, shipping/pickup mode, loyalty pricing, product matching, source timestamps, rate limits and applicable API terms must be validated before each integration is enabled.

## Meal planning

The included three original, vegetable-forward recipes demonstrate portions, cook times, ingredients and simple preparation. Rank recipes with complete ingredient quotes by estimated basket cost; missing quotes never become zero-dollar meals. The same ingredient is queried once per store across all eligible recipes.

```bash
python3 -m grocery_list suggest --stores examples/stores_demo.json --servings 2 --max-minutes 40 --output reports/meal-costs.csv
```
 Recipe selections can be scaled and consolidated into a shopping CSV. Pantry staples (oil, spices, seasonings) should be checked separately. Future work: more original recipes, ingredient reuse, pantry deductions, dietary and allergen preferences, weekly menus and editable meal plans.

## Roadmap

- [x] CLI, reusable providers, cost optimization, CSV exports, tests and synthetic examples.
- [ ] Select nearby store locations and research approved APIs/access.
- [ ] Add individually tested live adapters with accurate product matching, freshness and failures.
- [ ] Add rule-based coupons, card- and category-specific reward programs and opt-in cash-back caps.
- [ ] Add optional simple shopping and meal-planning UI.
- [x] Persist opt-in authorized/manual price observations locally and export history.
- [x] Add comparison coverage, dated/product-specific coupons and price-ranked recipe suggestions.
- [x] Add optional exact-location Open Prices historical estimates (not live retailer inventory).
- [ ] Add price trend visualizations.

## Privacy

Keep personal shopping lists, location-specific configuration, coupons, credentials and reports in ignored private/data/reports folders. Public repository examples are synthetic. Never commit API keys or financial/payment data. No purchases are made by the application.
