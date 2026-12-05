#!/usr/bin/env python3
"""Celdora daily index archive.

Reads the Chainlink price feeds named in the Celdora methodology
(https://celdora.finance/methodology, section 4), records each feed's last
update at or before every 00:00 UTC close, and recalculates both indexes
from the recorded prices. Standard library only.

Usage: python3 scripts/archive.py            # fetch missing days, recalculate
       python3 scripts/archive.py --offline  # recalculate from data/prices.csv
       python3 scripts/archive.py --check    # print the last three closes, write nothing
"""
import csv, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
EFFECTIVE = datetime(2026, 12, 5, tzinfo=timezone.utc)  # index = 100 at this close

# Ethereum mainnet feeds: (key, proxy address, heartbeat seconds)
FEEDS = [
    ("cbbtc_usd", "0x2665701293fCbEB223D11A08D826563EDcCE423A", 86400),
    ("paxg_usd",  "0x9944D86CEB9160aF5C5feB251FD671923323f8C3", 86400),
    ("usdc_usd",  "0x8fFfFfd4AfB6115b954Bd326cbe7B4BA576818f6", 82800),
    ("btc_usd",   "0xF4030086522a5bEEa4988F8cA5B36dbC97BeE88c", 3600),
    ("xau_usd",   "0x214eD9Da11D2fbe465a6fc601a91E62EbEc1a0D6", 86400),
]
# Two independent endpoints must agree on every price recorded. They are tried
# in this order until two have answered. Free public endpoints often refuse
# requests from shared build machines, so the list is longer than two; the
# order follows what has answered from GitHub's machines (reviewed 2026-12-05).
RPCS = [u for u in os.environ.get("ETH_RPCS", "").split(",") if u] or [
    "https://ethereum-rpc.publicnode.com",
    "https://gateway.tenderly.co/public/mainnet",
    "https://eth.merkle.io",
    "https://rpc.mevblocker.io",
    "https://rpc.flashbots.net",
    "https://eth.api.onfinality.io/public",
    "https://eth.drpc.org",
    "https://1rpc.io/eth",
    "https://eth.llamarpc.com",
]
PAUSE = 0.12                 # seconds between requests, to stay under burst limits
BACKOFF = [3, 8, 20]         # seconds to wait after a refused or failed request
# index: (target weights btc, gold, usd; trim level for the bitcoin share)
INDEXES = {
    "steady": ((0.15, 0.45, 0.40), 0.25),
    "growth": ((0.35, 0.34, 0.31), 0.50),
}
TRADE_COST = 0.0030   # of the value traded on a reset or trim
MAX_STEPS = 6000      # rounds to walk back per feed per run
MASK64 = (1 << 64) - 1


class Rpc:
    def __init__(self, url):
        self.url = url
        # only the host is ever printed: a keyed endpoint carries its key in the path
        self.name = urllib.parse.urlsplit(url).hostname or "endpoint"

    def call(self, to, data):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                           "params": [{"to": to, "data": data}, "latest"]}).encode()
        last = None
        for wait in BACKOFF + [None]:
            retry_after = 0
            try:
                time.sleep(PAUSE)
                req = urllib.request.Request(self.url, body, {"content-type": "application/json",
                                                              "user-agent": "celdora-index-archive"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    j = json.load(r)
                if "result" in j:
                    return j["result"]
                last = RuntimeError(str(j.get("error")))
                if "revert" in str(j.get("error")).lower():
                    raise LookupError("reverted")
            except LookupError:
                raise
            except urllib.error.HTTPError as e:  # 429 = asked to slow down
                last = f"HTTP {e.code}"
                try:
                    retry_after = min(int(e.headers.get("Retry-After", 0)), 60)
                except (TypeError, ValueError):
                    pass
            except Exception as e:  # network trouble: retry
                last = type(e).__name__
            if wait is not None:
                time.sleep(max(wait, retry_after))
        raise RuntimeError(f"{self.name}: {last}")

    def latest(self, feed):
        return decode(self.call(feed, "0xfeaf968c"))

    def round(self, feed, round_id):
        try:
            return decode(self.call(feed, "0x9a6fc8f5" + format(round_id, "064x")))
        except LookupError:
            return None

    def decimals(self, feed):
        return int(self.call(feed, "0x313ce567"), 16)


def decode(res):
    h = res[2:]
    if len(h) < 320:
        return None
    w = [int(h[i * 64:(i + 1) * 64], 16) for i in range(5)]
    answer = w[1] - (1 << 256) if w[1] >> 255 else w[1]
    return {"round": w[0], "answer": answer, "updated": w[3]}


def closes_at_or_before(rpc, feed, targets):
    """For each unix time in targets, the last round updated at or before it."""
    want = sorted(targets, reverse=True)
    found = {}
    cur = rpc.latest(feed)
    steps = 0
    while want and cur and steps < MAX_STEPS:
        while want and cur["updated"] and cur["updated"] <= want[0] and cur["answer"] > 0:
            found[want.pop(0)] = cur
        if not want:
            break
        phase, agg = cur["round"] >> 64, cur["round"] & MASK64
        nxt = None
        while agg > 1 and nxt is None and steps < MAX_STEPS:
            agg -= 1
            steps += 1
            nxt = rpc.round(feed, (phase << 64) | agg)
            if nxt and not nxt["updated"]:
                nxt = None
        cur = nxt
    return found


def fetch(dates):
    """dates: list of datetime closes. Returns {date_str: row} agreed by two endpoints."""
    targets = {int(d.timestamp()): d.strftime("%Y-%m-%d") for d in dates}
    results, errors = [], []
    for url in RPCS:
        if len(results) == 2:
            break
        rpc, got = Rpc(url), {}
        try:
            for key, addr, hb in FEEDS:
                dec = rpc.decimals(addr)
                rounds = closes_at_or_before(rpc, addr, list(targets))
                for ts, r in rounds.items():
                    got.setdefault(ts, {})[key] = (r["answer"] / 10 ** dec, r["updated"], r["round"])
            results.append((rpc.name, got))
        except Exception as e:
            errors.append(str(e))
    if errors:
        print("endpoints that did not answer:", " | ".join(errors))
    if len(results) < 2:
        sys.exit("Need two working endpoints; nothing written.")
    print("prices read from:", " and ".join(name for name, _ in results))
    (ua, a), (ub, b) = results
    rows = {}
    for ts, day in sorted(targets.items()):
        ra, rb = a.get(ts, {}), b.get(ts, {})
        if len(ra) < len(FEEDS) or len(rb) < len(FEEDS):
            print(f"{day}: a feed has no update at or before the close yet; skipped")
            continue
        if any(ra[k][2] != rb[k][2] or ra[k][0] != rb[k][0] for k, _, _ in FEEDS):
            sys.exit(f"{day}: {ua} and {ub} disagree; nothing written")
        row = {"date": day}
        stale = []
        for key, _, hb in FEEDS:
            price, updated, rid = ra[key]
            row[key] = repr(price)
            row[key + "_updated"] = datetime.fromtimestamp(updated, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            row[key + "_round"] = str(rid)
            # gold markets close at weekends, so the gold feed is not judged by its heartbeat
            if key != "xau_usd" and ts - updated > 2 * hb:
                stale.append(key)
        row["stale"] = " ".join(stale)
        rows[day] = row
    return rows


PRICE_COLS = ["date"] + [c for k, _, _ in FEEDS for c in (k, k + "_updated", k + "_round")] + ["stale"]


def read_prices():
    path = os.path.join(DATA, "prices.csv")
    if not os.path.exists(path):
        return {}
    with open(path, newline="") as f:
        return {r["date"]: r for r in csv.DictReader(f)}


def write_csv(name, cols, rows):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name), "w", newline="") as f:
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def calculate(prices, targets, trim):
    """Methodology section 4. prices: rows sorted by date, starting at the effective date."""
    out, level, w, prev, reset_next = [], 100.0, list(targets), None, False
    for row in prices:
        p = [float(row["cbbtc_usd"]), float(row["paxg_usd"]), float(row["usdc_usd"])]
        event = ""
        if prev is None:
            event = "start"
        else:
            growth = [w[i] * p[i] / prev[i] for i in range(3)]
            total = sum(growth)
            level *= total
            w = [g / total for g in growth]          # weights drift with prices
            yearly = row["date"].endswith("-01-01")
            if yearly or reset_next:
                traded = sum(abs(w[i] - targets[i]) for i in range(3)) / 2
                level *= 1 - TRADE_COST * traded
                w = list(targets)
                event = "yearly reset" if yearly else "trim"
            reset_next = False
        if w[0] > trim:                               # closes above the trim level
            reset_next = True                         # -> back to target at the next close
            event = (event + "; " if event else "") + "bitcoin above trim level"
        out.append({"date": row["date"], "index": f"{level:.4f}",
                    "weight_bitcoin": f"{w[0]:.6f}", "weight_gold": f"{w[1]:.6f}",
                    "weight_dollars": f"{w[2]:.6f}", "event": event})
        prev = p
    return out


def checks(prices):
    """Section 5 comparisons, for information. Decisions are made and published by Celdora."""
    out = []
    for r in prices:
        c, b = float(r["cbbtc_usd"]), float(r["btc_usd"])
        g, x, u = float(r["paxg_usd"]), float(r["xau_usd"]), float(r["usdc_usd"])
        flags = []
        if abs(c / b - 1) > 0.02: flags.append("cbBTC more than 2% from BTC")
        if abs(g / x - 1) > 0.02: flags.append("PAXG more than 2% from gold")
        if u < 0.98: flags.append("USDC more than 2% below $1")
        if r.get("stale"): flags.append("stale feed: " + r["stale"])
        out.append({"date": r["date"], "cbbtc_vs_btc": f"{c / b - 1:+.4%}", "paxg_vs_gold": f"{g / x - 1:+.4%}",
                    "usdc_vs_dollar": f"{u - 1:+.4%}", "gold_feed_updated": r["xau_usd_updated"],
                    "flags": "; ".join(flags)})
    return out


def main():
    if "--check" in sys.argv:   # print the last three closes; write nothing
        now = datetime.now(timezone.utc)
        last = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        for day, row in sorted(fetch([last - timedelta(days=i) for i in range(3)]).items()):
            print(day, {k: (row[k], row[k + "_updated"]) for k, _, _ in FEEDS}, "stale:", row["stale"] or "none")
        return
    prices = read_prices()
    if "--offline" not in sys.argv:
        now = datetime.now(timezone.utc)
        last = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        need, d = [], EFFECTIVE
        while d <= last:
            if d.strftime("%Y-%m-%d") not in prices:
                need.append(d)
            d += timedelta(days=1)
        if need:
            new = fetch(need)
            prices.update(new)
            print("added:", ", ".join(sorted(new)) or "nothing")
        else:
            print("prices up to date")
    rows = [prices[k] for k in sorted(prices)]
    # the record must be continuous from the effective date
    for i, r in enumerate(rows):
        if r["date"] != (EFFECTIVE + timedelta(days=i)).strftime("%Y-%m-%d"):
            sys.exit(f"gap in prices.csv before {r['date']}")
    write_csv("prices.csv", PRICE_COLS, rows)
    cols = ["date", "index", "weight_bitcoin", "weight_gold", "weight_dollars", "event"]
    for name, (targets, trim) in INDEXES.items():
        write_csv(f"{name}.csv", cols, calculate(rows, targets, trim))
    write_csv("checks.csv", ["date", "cbbtc_vs_btc", "paxg_vs_gold", "usdc_vs_dollar", "gold_feed_updated", "flags"],
              checks(rows))
    print(f"{len(rows)} day(s) on record")


if __name__ == "__main__":
    main()
