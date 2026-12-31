cat << 'EOF' > ~/card_arbitrage.py
import json
import os
import re
import time
import urllib.parse
import warnings
import pandas as pd
import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

warnings.filterwarnings("ignore")

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
GRADING_FEE = 25.00
SELLER_FEE_PCT = 0.13
MIN_ROI_TARGET = 0.40

def get_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    options.add_argument("user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    
    # Mask navigator.webdriver variable
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver

def load_target_cards():
    user_home = os.path.expanduser("~")
    possible_paths = [
        os.path.join(user_home, "watch_list.csv"),
        os.path.join(user_home, "Documents", "watch_list.csv"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch_list.csv"),
    ]

    target_path = None
    for path in possible_paths:
        if os.path.exists(path):
            target_path = path
            break

    if not target_path:
        print("ERROR: Could not find 'watch_list.csv'")
        return []

    print(f"[DEBUG] Active CSV Loaded From: {target_path}")
    try:
        df = pd.read_csv(target_path)
        return df.to_dict(orient="records")
    except Exception as e:
        print(f"ERROR reading CSV: {e}")
        return []

def calculate_buy_targets(cards):
    df = pd.DataFrame(cards)

    numeric_cols = ["pop_psa_10", "pop_total", "psa_10_price", "psa_9_price"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = df[col].astype(str).str.replace(r"[$,\s]", "", regex=True)
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype(float)
        else:
            df[col] = 0.0

    total_pop_safe = df["pop_total"].replace(0.0, 1.0)

    df["gem_rate"] = (df["pop_psa_10"] / total_pop_safe).astype(float)
    df["psa_10_net"] = (df["psa_10_price"] * (1.0 - float(SELLER_FEE_PCT))).astype(float)
    df["psa_9_net"] = (df["psa_9_price"] * (1.0 - float(SELLER_FEE_PCT))).astype(float)

    df["expected_value"] = (
        (df["gem_rate"] * df["psa_10_net"]) + 
        ((1.0 - df["gem_rate"]) * df["psa_9_net"])
    ).astype(float)

    df["max_buy_price"] = (
        (df["expected_value"] / (1.0 + float(MIN_ROI_TARGET))) - float(GRADING_FEE)
    ).astype(float)

    return df

def fetch_ebay_listings(driver, search_query, max_price):
    encoded_query = urllib.parse.quote(search_query)
    search_url = f"https://www.ebay.com/sch/i.html?_nkw={encoded_query}&LH_BIN=1&_udhi={max_price:.2f}&_sop=10"

    try:
        driver.get(search_url)
        time.sleep(3)
        
        soup = BeautifulSoup(driver.page_source, "html.parser")
        results = []
        exclude_terms = ["psa 10", "psa 9", "bgs 9.5", "sgc 10", "cgc 10", "slab", "graded"]
        
        items = soup.select("li.s-item, div.s-item__info")
        
        for item in items:
            title_elem = item.select_one(".s-item__title")
            link_elem = item.select_one(".s-item__link")
            
            if title_elem and link_elem:
                title = title_elem.text.strip()
                title_lower = title.lower()
                raw_url = link_elem.get("href", "")
                
                if "shop on ebay" in title_lower or not title or "results for" in title_lower:
                    continue
                
                if any(term in title_lower for term in exclude_terms):
                    continue
                
                item_id_match = re.search(r"/itm/(?:v1\|)?(\d+)", raw_url) or re.search(r"itemId=(\d+)", raw_url)
                if item_id_match:
                    clean_link = f"https://www.ebay.com/itm/{item_id_match.group(1)}"
                else:
                    clean_link = raw_url.split("?")[0]
                
                results.append({"title": title, "link": clean_link})
                if len(results) >= 3:
                    break
                    
        return results
    except Exception as e:
        print(f"  [ERROR Fetching HTML]: {e}")
        return []

def alert_discord(card_name, item, max_buy):
    embed = {
        "embeds": [
            {
                "title": "🚨 Raw Arbitrage Opportunity Found!",
                "description": (
                    f"**Target:** {card_name}\n"
                    f"**Listing:** [{item['title']}]({item['link']})\n"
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
            data=json.dumps(embed),
            headers={"Content-Type": "application/json"},
            timeout=5,
        )
        if response.status_code in [200, 204]:
            print("  [DISCORD SUCCESS] Raw listing posted to Discord!")
        else:
            print(f"  [DISCORD ERROR] HTTP {response.status_code}: {response.text}")
    except Exception as e:
        print(f"  [DISCORD FAILED] Could not reach webhook: {e}")

def main():
    target_cards = load_target_cards()
    if not target_cards:
        print("No target cards found to process.")
        return

    print(f"Loaded {len(target_cards)} cards from CSV.")
    targets_df = calculate_buy_targets(target_cards)

    print("Initializing browser driver...")
    driver = get_driver()

    try:
        for idx, row in targets_df.iterrows():
            card_name = row["card_name"]
            max_buy = round(float(row["max_buy_price"]), 2)
            query = row["query"]

            print(f"\n[{idx+1}/{len(targets_df)}] Checking raw listings for '{card_name}' under ${max_buy}...")

            listings = fetch_ebay_listings(driver, query, max_buy)

            if not listings:
                print("  --> No active raw listings under threshold.")

            for item in listings:
                print(f"  --> MATCH FOUND: {item['title']}")
                alert_discord(card_name, item, max_buy)
    finally:
        driver.quit()

if __name__ == "__main__":
    main()
EOF.                   
