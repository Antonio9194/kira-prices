"""Japanese card prices from Yahoo! Shopping for Kira (Web Services by Yahoo! JAPAN).

Searches each card in cards.json through the Shopping itemSearch API (V3), one every two seconds, cards checked longest
ago first, until the time budget runs out. A listing counts when its title has the card's name and number and isn't
another language, a lot or a damaged copy; PSA 10, PSA 9 and ARS 10 slabs count for their grade, other slabs are left
out. Each grade's price is the middle of its listings, one per shop and price.

prices.json: {"updated": ISO time, "credit": ..., "cards": {card id: {grade: [yen, listings]}}}, grade "0" is raw,
"110" is ARS 10.
"""
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_ID = os.environ["YAHOO_APP_ID"]
BUDGET = float(os.environ.get("BUDGET_SECONDS", 5.3 * 3600))
# Yahoo! lets about 30 searches a minute through. One a second got every 31st refused, a minute's wait and a card skipped.
GAP = 2.05
EXCLUDED = ["英語版", "海外版", "中国語", "簡体字", "繁体字", "韓国語", "フランス語", "ドイツ語", "english",
            "レプリカ", "スリーブ", "ディスプレイ", "観賞用", "まとめ", "セット", "連番", "状態難", "傷や汚れ",
            "キズ", "傷あり", "汚れあり", "破れ", "折れ", "ジャンク", "相当", "オリパ"]
SLABS = ["PSA", "BGS", "CGC", "ARS", "鑑定", "ベケット"]


def flat(text):
    return "".join(text.split()).lower()


def keyword(card):
    number = card["n"]
    return f"{card['name']} {number}" if "/" in number else f"{card['name']} {card['s']} {number}"


def matches(title, card):
    t = flat(title)
    if flat(card["name"]) not in t:
        return False
    if "/" in card["n"]:
        if flat(card["n"]) not in t:
            return False
    elif flat(card["s"]) not in t:
        return False
    return not any(word.lower() in t for word in EXCLUDED)


def grade(title):
    t = "".join(title.split()).upper()
    if "PSA10" in t:
        return "10"
    if "PSA9" in t:
        return "9"
    if "ARS10" in t or "ARSGRADE10" in t:
        return "110"
    return None if any(slab in t for slab in SLABS) else "0"


def search(query):
    params = urllib.parse.urlencode({"appid": APP_ID, "query": query, "results": 50, "in_stock": "true"})
    request = urllib.request.Request(f"https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch?{params}",
                                     headers={"User-Agent": "kira-prices"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response).get("hits", [])


def patient_search(query):
    """A search that waits a minute and tries once more when Yahoo! says there were too many."""
    try:
        return search(query)
    except urllib.error.HTTPError as error:
        if error.code != 429:
            raise
        print(query, "refused, trying again in a minute", file=sys.stderr)
        time.sleep(60)
        return search(query)


def quotes(hits, card):
    by_grade, seen = {}, set()
    for hit in hits:
        title, price = hit.get("name") or "", hit.get("price") or 0
        shop = (hit.get("seller") or {}).get("name") or ""
        if price <= 0 or not matches(title, card) or (shop, price) in seen:
            continue
        seen.add((shop, price))
        g = grade(title)
        if g is not None:
            by_grade.setdefault(g, []).append(price)
    return {g: [int(statistics.median_low(p)), len(p)] for g, p in by_grade.items()}


def load(name, default):
    path = HERE / name
    return json.loads(path.read_text()) if path.exists() else default


def save(prices, checked):
    prices["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (HERE / "prices.json").write_text(json.dumps(prices, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    (HERE / "checked.json").write_text(json.dumps(checked, separators=(",", ":"), sort_keys=True))


def publish():
    """Commits and pushes what's saved so far, so the app gets prices before the run ends."""
    subprocess.run(["git", "add", "prices.json", "checked.json"], cwd=HERE, check=False)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=HERE).returncode != 0:
        subprocess.run(["git", "commit", "-qm", "Prices (in progress)"], cwd=HERE, check=False)
        subprocess.run(["git", "pull", "--rebase", "-q"], cwd=HERE, check=False)
        subprocess.run(["git", "push", "-q"], cwd=HERE, check=False)


def main():
    cards = load("cards.json", {})
    prices = load("prices.json", {"cards": {}})
    prices["credit"] = "Web Services by Yahoo! JAPAN (https://developer.yahoo.co.jp/sitemap/)"
    checked = load("checked.json", {})
    # Cards never or least lately searched first; among them the newest sets first.
    queue = sorted(cards, key=lambda cid: cards[cid].get("d", ""), reverse=True)
    queue.sort(key=lambda cid: checked.get(cid, 0))
    start, done, failures = time.monotonic(), 0, 0
    for cid in queue:
        if time.monotonic() - start > BUDGET:
            break
        card = cards[cid]
        began = time.monotonic()
        try:
            hits = patient_search(keyword(card))
            failures = 0
        except urllib.error.HTTPError as error:
            failures += 1
            print(cid, "HTTP", error.code, file=sys.stderr)
            if failures >= 5:
                break
            time.sleep(60 if error.code == 429 else 5)
            continue
        except Exception as error:
            failures += 1
            print(cid, error, file=sys.stderr)
            if failures >= 5:
                break
            time.sleep(5)
            continue
        found = quotes(hits, card)
        if found:
            prices["cards"][cid] = found
        else:
            prices["cards"].pop(cid, None)
        checked[cid] = int(time.time())
        done += 1
        if done % 500 == 0:
            save(prices, checked)
            print(done, "searched,", len(prices["cards"]), "priced", flush=True)
        if done % 3000 == 0 and os.environ.get("PUBLISH"):
            publish()
        time.sleep(max(0, GAP - (time.monotonic() - began)))
    prices["cards"] = {cid: q for cid, q in prices["cards"].items() if cid in cards}
    save(prices, checked)
    print(done, "searched,", len(prices["cards"]), "priced")


if __name__ == "__main__":
    main()
