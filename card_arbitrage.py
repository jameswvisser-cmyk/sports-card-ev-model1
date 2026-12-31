import os
import re
import warnings
import pandas as pd
import requests
from dotenv import load_dotenv

# Suppress minor OpenSSL warnings on macOS
warnings.filterwarnings("ignore")

# Load secrets from .env file in the same folder
load_dotenv()

# CONFIGURATION
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")
SERPAPI_SEARCH_URL = "https://serpapi.com"


GRADING_FEE = 25.00  # Grading cost + shipping roundtrip
SELLER_FEE_PCT = 0.13  # Estimated marketplace sales fee (13%)
MIN_ROI_TARGET = 0.40  # Alert target: >40% expected ROI

EXCLUDE_TERMS = (
    "psa 10", "psa 9", "psa 8", "psa",
    "bgs 9.5", "bgs", "sgc 10", "sgc", "cgc 10", "cgc",
    "slab", "graded", "reprint", "rp", "digital", "break",
)
EXCLUDE_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(term) for term in EXCLUDE_TERMS) + r")\b",
    flags=re.IGNORECASE,
)


# 1. DYNAMIC DATA LOADING (SCRIPT FOLDER, DOCUMENTS, HOME FALLBACK)
def load_target_cards():
    """Loads watch_list.csv by checking the script folder first, then Documents, then Home."""
    user_home = os.path.expanduser("~")
    possible_paths = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch_list.csv"),
        os.path.join(user_home, "Documents", "watch_list.csv"),
        os.path.join(user_home, "watch_list.csv"),
    ]

    target_path = next((path for path in possible_paths if os.path.exists(path)), None)
    if not target_path:
        print("ERROR: Could not find 'watch_list.csv' in script folder, Documents, or Home.")
        return []

    print(f"[DEBUG] Active CSV Loaded From: {target_path}")

    try:
        df = pd.read_csv(target_path)
        return df.to_dict(orient="records")
    except Exception as e:
        print(f"ERROR reading CSV: {e}")
        return []


# 2. MODEL ENGINE (CALCULATE TARGET MAX BUY PRICES)
def calculate_buy_targets(cards):
    df = pd.DataFrame(cards)
    numeric_cols = ["pop_psa_10", "pop_total", "psa_10_price", "psa_9_price"]

    for col in numeric_cols:
        df[col] = (
            df[col]
            .astype(str)
            .str.replace("$", "", regex=False)
            .str.replace(",", "", regex=False)
            .str.strip()
        )
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Drop rows with missing prices or non-positive population counts
    df = df.dropna(subset=numeric_cols).copy()
    df = df[df["pop_total"] > 0].copy()

    # Clamp gem rate to [0, 1] in case of stale or mismatched population entries
    df["gem_rate"] = (df["pop_psa_10"] / df["pop_total"]).clip(0.0, 1.0)
    df["psa_10_net"] = df["psa_10_price"] * (1 - SELLER_FEE_PCT)
    df["psa_9_net"] = df["psa_9_price"] * (1 - SELLER_FEE_PCT)

    # Two-outcome EV model: PSA 10 vs. PSA 9 fallback
    df["expected_value"] = (df["gem_rate"] * df["psa_10_net"]) + (
        (1 - df["gem_rate"]) * df["psa_9_net"]
    )

    # Max raw buy price so EV / (buy_price + GRADING_FEE) = 1 + MIN_ROI_TARGET
    df["max_buy_price"] = (df["expected_value"] / (1 + MIN_ROI_TARGET)) - GRADING_FEE
    return df[df["max_buy_price"] > 0].reset_index(drop=True)


# 3. EBAY LISTING LOOKUP (SERPAPI)
def fetch_ebay_listings(search_query, max_price):
    """Fetches active Buy-It-Now raw eBay listings under max_price via SerpApi."""
    if not SERPAPI_API_KEY:
        print("  [ERROR] SERPAPI_API_KEY is not set.")
        return []

    params = {
        "engine": "ebay",
        "ebay_domain": "ebay.com",
        "_nkw": search_query,
        "_udhi": f"{max_price:.2f}",
        "_sop": "10",   # Price + shipping: lowest first
        "LH_BIN": "1",  # Buy It Now only (avoids low starting-bid auctions)
        "api_key": SERPAPI_API_KEY,
    }

    try:
        response = requests.get(SERPAPI_SEARCH_URL, params=params, timeout=15)
        if response.status_code != 200:
            print(f"  [SERPAPI ERROR] HTTP {response.status_code}: {response.text[:150]}")
            return []

        data = response.json()
        if "error" in data:
            print(f"  [SERPAPI ERROR]: {data['error']}")
            return []

        results = []
        for item in data.get("organic_results", []):
            title = item.get("title", "").strip()
            if not title or EXCLUDE_PATTERN.search(title):
                continue

            results.append({
                "title": title,
                "link": item.get("link", ""),
            })

            if len(results) >= 3:
                break

        return results
    except Exception as e:
        print(f"  [ERROR Fetching Listings]: {e}")
        return []


# 4. DISCORD NOTIFIER WITH STATUS FEEDBACK
def alert_discord(card_name, item, max_buy):
    """Posts matching raw cards directly to Discord and prints delivery status."""
    if not DISCORD_WEBHOOK_URL:
        print("  [ERROR] DISCORD_WEBHOOK_URL is not set.")
        return

    embed = {
        "embeds": [
            {
                "title": "Arbitrage Opportunity Found",
                "description": (
                    f"**Target:** {card_name}\n"
                    f"**Listing:** {item['title']}\n"
                    f"**Max Target Purchase Price:** ${max_buy:.2f}"
                ),
                "url": item["link"],
                "color": 3066993,
                "footer": {"text": "Sports Card Arbitrage Engine"},
            }
        ]
    }

    try:
        response = requests.post(
            DISCORD_WEBHOOK_URL,
            json=embed,
            timeout=5,
        )
        if response.status_code in (200, 204):
            print("  [DISCORD SUCCESS] Notification posted to Discord!")
        else:
            print(f"  [DISCORD ERROR] HTTP {response.status_code}: {response.text}")
    except Exception as e:
        print(f"  [DISCORD FAILED] Could not reach webhook: {e}")


# MAIN EXECUTION LOOP
def main():
    target_cards = load_target_cards()
    if not target_cards:
        print("No target cards found to process.")
        return

    print(f"Loaded {len(target_cards)} cards from CSV.")
    print("Running arbitrage calculations...")
    targets_df = calculate_buy_targets(target_cards)

    if targets_df.empty:
        print("No valid cards with a positive max buy price.")
        return

    for idx, row in targets_df.iterrows():
        card_name = row["card_name"]
        max_buy = round(row["max_buy_price"], 2)
        query = row["query"]

        print(f"\n[{idx + 1}/{len(targets_df)}] Checking marketplace for '{card_name}' under ${max_buy:.2f}...")

        listings = fetch_ebay_listings(query, max_buy)
        if not listings:
            print("  --> No active listings under threshold.")

        for item in listings:
            print(f"  --> MATCH FOUND: {item['title']}")
            alert_discord(card_name, item, max_buy)


if __name__ == "__main__":
    main()
