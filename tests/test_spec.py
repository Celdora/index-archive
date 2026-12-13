"""The spec file must agree with the archive script.

python3 tests/test_spec.py            compares the file with scripts/archive.py
python3 tests/test_spec.py --online   also reads each token's decimals and symbol from Ethereum
"""
import json, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import archive as A

spec = json.load(open(os.path.join(A.ROOT, "celdora-index.json")))
PARTS = ("bitcoin", "gold", "dollars")

assert spec["base"]["level"] == 100 and spec["base"]["date"] == A.EFFECTIVE.strftime("%Y-%m-%d")
assert spec["calculation"]["trade_cost"] == A.TRADE_COST
assert set(spec["indexes"]) == set(A.INDEXES)
for name, (targets, trim) in A.INDEXES.items():
    s = spec["indexes"][name]
    assert tuple(s["targets"][p] for p in PARTS) == targets, name
    assert abs(sum(s["targets"].values()) - 1) < 1e-9, name
    assert s["trim_above"] == {"bitcoin": trim}, name

eth = [c for c in spec["chains"] if c["chain_id"] == 1]
assert len(eth) == 1 and eth[0]["status"] == "reference"
feeds = {k: a for k, a, _ in A.FEEDS}
for key, addr in eth[0]["price_feeds"].items():
    assert feeds[key] == addr, key
assert set(eth[0]["tokens"]) == set(PARTS)
for part, t in eth[0]["tokens"].items():
    assert re.fullmatch(r"0x[0-9a-fA-F]{40}", t["address"]), part
    assert t["source"].startswith("https://"), part

if "--online" in sys.argv:
    def text(res):  # decode an ABI string
        h = res[2:]; n = int(h[64:128], 16)
        return bytes.fromhex(h[128:128 + 2 * n]).decode()
    seen = 0
    for url in A.RPCS:
        rpc = A.Rpc(url)
        try:
            for part, t in eth[0]["tokens"].items():
                assert rpc.decimals(t["address"]) == t["decimals"], (part, "decimals")
                assert text(rpc.call(t["address"], "0x95d89b41")) == t["symbol"], (part, "symbol")
        except RuntimeError as e:
            print("skipped", e); continue
        print("on-chain match at", rpc.name); seen += 1
        if seen == 2: break
    assert seen == 2, "two endpoints must answer"
print("spec ok")
