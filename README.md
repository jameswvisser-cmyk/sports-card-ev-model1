# Sports Card Expected-Value Arbitrage Monitor

A Python tool that turns PSA population counts and graded comp prices into maximum raw Buy-It-Now purchase thresholds, scans active eBay listings under each target price, and sends matching alerts to a Discord webhook [0.1.1, 0.1.2].

I built this tool to support my sports card grading business so I could stop scanning eBay manually and evaluate raw listings consistently against grading costs, selling fees, and target return on capital.

## How the Pricing Model Works

For each card row in `watch_list.csv` (`card_name`, `query`, `pop_psa_10`, `pop_total`, `psa_10_price`, `psa_9_price`), the model computes a two-outcome expected value [0.1.1]:

1. **Gem rate:**
   $$\text{gem\_rate} = \frac{\text{pop\_psa\_10}}{\text{pop\_total}}$$
   [0.1.1]
2. **Net graded proceeds (after marketplace fees):**
   $$\text{psa\_10\_net} = \text{psa\_10\_price} \times (1 - 0.13), \quad \text{psa\_9\_net} = \text{psa\_9\_price} \times (1 - 0.13)$$
    [0.1.1]
3. **Expected graded value:**
   $$EV = (\text{gem\_rate} \times \text{psa\_10\_net}) + ((1 - \text{gem\_rate}) \times \text{psa\_9\_net})$$
   [0.1.1]
4. **Maximum raw buy price (for a 40% target ROI across purchase + `$25.00` roundtrip grading/shipping):**
   $$\frac{EV}{\text{max\_buy\_price} + 25.00} = 1 + 0.40 \implies \text{max\_buy\_price} = \frac{EV}{1.40} - 25.00$$
   [0.1.1]

## Architecture Evolution: Selenium Prototype -> SerpApi Pipeline

### v1: Headless Chrome (`selenium` + `BeautifulSoup`)
The first version launched headless Chrome via `webdriver-manager`, added automation-masking flags and a `navigator.webdriver` override, waited `3` seconds per query, and scraped `li.s-item, div.s-item__info` elements from eBay search HTML [0.1.2]. It also extracted numeric listing IDs with regex to strip tracking parameters from item URLs [0.1.2].

In practice, browser scraping carried heavy runtime overhead, fragile CSS selectors (`.s-item__title`, `.s-item__link`), and a narrow filter list (`psa 10`, `psa 9`, `bgs 9.5`, `sgc 10`, `cgc 10`, `slab`, `graded`) that missed broader graded and non-raw terms [0.1.2].

### v2: Structured API Lookup (`SerpApi` + `.env`)
To make runs faster and less brittle, I replaced headless browser scraping with SerpApi's eBay engine (`engine="ebay"`, `LH_BIN="1"` for Buy It Now only, `_sop="10"` for lowest price + shipping first, and `_udhi` capped at `max_buy_price`) [0.1.1]. Moving from HTML scraping to JSON responses also brought three practical improvements:
- **Broader raw-listing filtering:** Expanded exclusions to cover `psa 8`, standalone grader names (`psa`, `bgs`, `sgc`, `cgc`), and non-raw listings (`reprint`, `rp`, `digital`, `break`), matched on word boundaries so short tokens like `rp` do not accidentally drop unrelated titles [0.1.1].
- **Credential management:** Loaded both `SERPAPI_API_KEY` and `DISCORD_WEBHOOK_URL` from a local `.env` file via `python-dotenv` rather than hardcoding secrets [0.1.1].
- **Input hygiene:** Dropped rows with missing prices or non-positive `pop_total` instead of silently substituting `0.0` prices and `1.0` population denominators as v1 did [0.1.1, 0.1.2].

## Known Assumptions & Limitations

- **Two-outcome grade simplification:** Treating every non-PSA-10 outcome as a PSA 9 keeps the CSV schema compact, but overstates expected value on condition-sensitive cards where PSA 8 or lower grades occur frequently [0.1.1].
- **Population vs. submission selection bias:** Historical `pop_psa_10 / pop_total` reflects cards submitted by the broader market, not necessarily the condition distribution of unscreened raw listings under `max_buy_price` [0.1.1]. Every Discord alert is still visually inspected before buying.
- **Static fee assumptions:** `GRADING_FEE = 25.00`, `SELLER_FEE_PCT = 0.13`, and `MIN_ROI_TARGET = 0.40` are configured as constants rather than tiered by card value or service level [0.1.1].
- **Per-query cap:** Only the first `3` filtered Buy-It-Now matches per card are forwarded to Discord to avoid alert spam [0.1.1].

## Setup & Usage

1. Install dependencies:
   ```bash
   pip install pandas requests python-dotenv
