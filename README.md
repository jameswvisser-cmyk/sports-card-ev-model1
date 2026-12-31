# Sports Card Expected-Value Arbitrage Monitor

A Python tool that turns PSA population counts and graded comp prices into maximum raw Buy-It-Now purchase thresholds, scans active eBay listings under each target price, and sends matching alerts to a Discord webhook.

I built this tool to support my sports card grading business so I could stop scanning eBay manually and evaluate raw listings consistently against grading costs, selling fees, and target return on capital.

## How the Pricing Model Works

For each card row in `watch_list.csv` (`card_name`, `query`, `pop_psa_10`, `pop_total`, `psa_10_price`, `psa_9_price`), the model computes a two-outcome expected value:

1. **Gem rate:**
   ```text
   gem_rate = pop_psa_10 / pop_total
   ```
2. **Net graded proceeds (after marketplace fees):**
   ```text
   psa_10_net = psa_10_price * (1 - 0.13)
   psa_9_net  = psa_9_price  * (1 - 0.13)
   ```
3. **Expected graded value:**
   ```text
   EV = (gem_rate * psa_10_net) + ((1 - gem_rate) * psa_9_net)
   ```
4. **Maximum raw buy price (for a 40% target ROI across purchase + `$25.00` roundtrip grading/shipping):**
   ```text
   EV / (max_buy_price + 25.00) = 1 + 0.40
   max_buy_price = (EV / 1.40) - 25.00
   ```

## Architecture Evolution: Selenium Prototype -> SerpApi Pipeline

### v1: Headless Chrome (`selenium` + `BeautifulSoup`)
The first version launched headless Chrome via `webdriver-manager`, added automation-masking flags and a `navigator.webdriver` override, waited `3` seconds per query, and scraped `li.s-item, div.s-item__info` elements from eBay search HTML. It also extracted numeric listing IDs with regex to strip tracking parameters from item URLs.

In practice, browser scraping carried heavy runtime overhead, fragile CSS selectors (`.s-item__title`, `.s-item__link`), and a narrow filter list (`psa 10`, `psa 9`, `bgs 9.5`, `sgc 10`, `cgc 10`, `slab`, `graded`) that missed broader graded and non-raw terms.

### v2: Structured API Lookup (`SerpApi` + `.env`)
To make runs faster and less brittle, I replaced headless browser scraping with SerpApi's eBay engine (`engine="ebay"`, `LH_BIN="1"` for Buy It Now only, `_sop="10"` for lowest price + shipping first, and `_udhi` capped at `max_buy_price`). Moving from HTML scraping to JSON responses also brought three practical improvements:
- **Broader raw-listing filtering:** Expanded exclusions to cover `psa 8`, standalone grader names (`psa`, `bgs`, `sgc`, `cgc`), and non-raw listings (`reprint`, `rp`, `digital`, `break`), matched on word boundaries so short tokens like `rp` do not accidentally drop unrelated titles.
- **Credential management:** Loaded both `SERPAPI_API_KEY` and `DISCORD_WEBHOOK_URL` from a local `.env` file via `python-dotenv` rather than hardcoding secrets.
- **Input hygiene:** Dropped rows with missing prices or non-positive `pop_total` instead of silently substituting `0.0` prices and `1.0` population denominators as v1 did.

## Known Assumptions & Limitations

- **Two-outcome grade simplification:** Treating every non-PSA-10 outcome as a PSA 9 keeps the CSV schema compact, but overstates expected value on condition-sensitive cards where PSA 8 or lower grades occur frequently.
- **Population vs. submission selection bias:** Historical `pop_psa_10 / pop_total` reflects cards submitted by the broader market, not necessarily the condition distribution of unscreened raw listings under `max_buy_price`. Every Discord alert is still visually inspected before buying.
- **Static fee assumptions:** `GRADING_FEE = 25.00`, `SELLER_FEE_PCT = 0.13`, and `MIN_ROI_TARGET = 0.40` are configured as constants rather than tiered by card value or service level.
- **Per-query cap:** Only the first `3` filtered Buy-It-Now matches per card are forwarded to Discord to avoid alert spam.

## Setup & Usage

1. Install dependencies:
   ```bash
   pip install pandas requests python-dotenv
   ```
2. Create a `.env` file in the project root (excluded from Git):
   ```env
   SERPAPI_API_KEY=your_serpapi_key
   DISCORD_WEBHOOK_URL=your_discord_webhook_url
   ```
3. Place `watch_list.csv` in the script folder (the loader also checks `~/Documents` and `~`) with columns:
   ```csv
   card_name,query,pop_psa_10,pop_total,psa_10_price,psa_9_price
   ```
4. Run the monitor:
   ```bash
   python card_arbitrage.py
   ```

## AI Usage Attribution

I defined the expected-value pricing formula, fee and ROI parameters, card selection criteria, and the architectural shift from Selenium HTML scraping to SerpApi. I used AI assistance for boilerplate syntax, regex/pandas cleanup, and debugging.
