# Live retail pricing pilot

## Objective and readiness

For every item and retailer, an automated quote should identify the specific store or online fulfillment channel, actual selling package, USD package price, source and retrieval time, and availability. The application must not silently substitute a national price, a coupon requiring membership, an unrelated product, a sample, a stale observation, or a price for another branch. Online prices are not guaranteed equal to shelf prices. A fresh branch listing is useful even where stock is unreported, but it is not a confirmed-stock quote.

This is a **free-first, shopper-initiated pilot**, not a claim of coverage at seven stores. No API key, paid subscription, local branch configuration, or private shopping list is included.

## Retailer/source matrix

| Retailer | Most promising path | Actual readiness |
|---|---|---|
| Target | AZ Labs free tier | Public ZIP coverage checker returned branch-specific catalogue prices; stock was unknown. Connector implemented; independently verify source-use permissions before enabling. |
| Trader Joe's | AZ Labs free tier / GroceryChop early test | Usually national catalogue prices, no stock; exact branch coverage not verified. Connector will reject national/unverified locations. |
| Wegmans | GroceryChop early test / approved feed | GroceryChop advertises chain coverage; API access, local branch matches and freshness unverified. |
| Harris Teeter | GroceryChop early test; Kroger developer access with appropriate comparison rights | Kroger public API has a location-specific product endpoint; reported price-comparison restriction needs direct confirmation/permission. |
| ALDI | GroceryChop early test | Advertisements alone aren't confirmed stock or comprehensive current prices. |
| Walmart | Approved consumer pricing feed | AZ Labs paid tier includes Walmart, but its listings may be national or ZIP-area ads; not enabled. Walmart affiliate/seller APIs aren't assumed to grant comparison use. |
| Amazon | Approved product-price data | Nonperishable only; Creators API eligibility and terms must be verified. Not enabled. |

Sources checked for the pilot:
- [AZ Labs US pricing and limits](https://azlabs.ai/products/grocery-api/us), [API reference](https://azlabs.ai/groceries/docs?country=US), [terms](https://azlabs.ai/terms): 250 credits/month, up to 50/day, Target and Trader Joe's among free stores; shopper-initiated lookups. The provider describes itself as a normalization intermediary, **not a licensor of upstream retailer content**. Check upstream rights before enablement; do not build a price archive from these responses.
- [GroceryChop price API](https://grocerychop.com/data-api): free early test access by email; shelf versus marketplace and observation date are distinct. Ask for the exact stores in the desired ZIP, product matching/size, stock, freshness, comparison permissions, and retention rules. Walmart and Amazon are currently excluded from its API.
- [Instacart developer API](https://docs.instacart.com/developer_platform_api/): public shopping-list and nearby-retailer endpoints do not establish raw, per-store quote access; ask about partner access only if comparison is permitted.
- [Kroger developers](https://developer.kroger.com/), [Target terms](https://www.target.com/c/terms-conditions/-/N-4sr7l), [Trader Joe's terms](https://www.traderjoes.com/home/terms-of-use), [ALDI terms](https://www.aldi.us/terms), [Wegmans terms](https://www.wegmans.com/terms), [Amazon Creators API](https://affiliate-program.amazon.com/creatorsapi). Never call reverse-engineered private endpoints, bypass access controls, or scrape automated-disallowed sites. Seek appropriate written authorization or a licensed feed instead.

## Pilot setup (no paid services)

1. Get a free AZ Labs API key at the provider's [US API page](https://azlabs.ai/products/grocery-api/us). Confirm your intended use against retailer/source terms. Do not enable restricted stores without permission.
2. Keep the key in the local shell environment, not in config, GitHub, logs, or chat:

   ```bash
   printf 'AZ Labs API key: '
   read -r -s AZLABS_API_KEY
   export AZLABS_API_KEY
   echo
   mkdir -p private
   cp examples/stores_live_template.json private/stores-live.json
   cp examples/shopping_list_demo.csv private/shopping.csv
   ```

3. Edit `private/stores-live.json`: use the desired ZIP and real store label, and set `authorization_confirmed` true **only after confirming the necessary permissions** for that retailer. Start with one permitted source. Set `branch_id` after reviewing discovered results. Other stores are intentionally unconfigured. For testing, add any desired shopping item to `private/shopping.csv`, stable key such as `milk`, product search name, required quantity and unit, and perishability.
4. Discover a narrow set of candidate products and the returned branch:

   ```bash
   python3 -m grocery_list live-discover --stores private/stores-live.json --list private/shopping.csv --store Target --item milk
   ```

   The command prints candidates, including location precision, stock, package, price channel, timestamps and links, without writing price data to disk. Discovery is **not** a verified match. If the returned branch and product are correct, confirm the branch ID and map the product ID plus package quantity/unit in that store entry:

   ```json
   {
     "branch_id": "REVIEWED_STORE_ID",
     "products": {
       "milk": [
         {"product_id": "REVIEWED_PRODUCT_ID", "package_quantity": "128", "unit": "fl oz"}
       ]
     }
   }
   ```

   Replace placeholders with actual confirmed identifiers and retain the rest of the store entry. Multiple reviewed equivalent products can be mapped to an item. New items require review once; the app refreshes prices for saved matches on future runs. The precise package size must be supported and agree with the mapping. Batch/multipack, loyalty, conditional promotional and ambiguous terms are not used by this connector yet. The existing coupon/reward system applies user-entered confirmed eligibility only.

5. Compare the basket:

   ```bash
   python3 -m grocery_list compare --stores private/stores-live.json --list private/shopping.csv --output reports/live-run --allow-listed --max-stores 2
   ```

   Default excludes unknown stock. `--allow-listed` opts into fresh branch-specific list prices with unknown availability, clearly labelled as estimates. It does not accept national prices or historical stock. Store lists and coverage CSV are saved, but AZ Labs item-level prices and any session-derived raw totals are printed only for the active session, not archived in CSV, summary or SQLite. Do not redirect or record price output into an archive. The app returns a nonzero status for incomplete/failed providers; missing quotes are never filled with zeros or sample prices. You may replace unconfigured entries with an authorized manual or JSON feed.

## Quota and validation

The client makes bounded HTTPS GET requests only to the documented endpoint, one at a time at a one-second minimum interval, with an adjustable cap (default 25, maximum 50 per run). Only the free-plan stores are enabled in code; HTTP 401/403/429 or exhausted quota header stops all further requests for that client. No automatic retries or paid overage. Individual product discovery requires a shopper action. No background polling.

No direct authenticated live test is claimed: the public demo was tested with a real ZIP and returned live branch price evidence, but the repo tests use fabricated response fixtures and no credential. Full acceptance requires a locally authorized key, actual branch and product mapping, multi-item run, and manual comparison against retailer pages/checkout. Verify price channel, membership, availability and coupon terms; do not conflate online prices with shelf scans.

## Next steps

1. Secure free early-access data for more stores and confirm terms. Require documented endpoints and actual branch-level evidence before integrating.
2. Verify the same basket at more than one preferred chain. Record coverage and spot-check price/package quantities against retailer listings.
3. Improve shopper-driven comparison with a request grouping mechanism for supported multi-store search, product matching review and clear distinction between pickup/online and shelf prices.
4. Only after meaningful live coverage, build the shopping GUI.
