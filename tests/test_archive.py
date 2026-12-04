import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import archive as A

class Fake:
    """A feed with rounds at given times; round 3 is missing."""
    def __init__(s, rounds): s.r = rounds
    def latest(s, feed): k = max(s.r); return {"round": (2 << 64) | k, "answer": s.r[k][0], "updated": s.r[k][1]}
    def round(s, feed, rid):
        k = rid & A.MASK64
        return {"round": rid, "answer": s.r[k][0], "updated": s.r[k][1]} if k in s.r else None

rounds = {1: (100, 1000), 2: (110, 2000), 4: (120, 4000), 5: (130, 5000), 6: (140, 6000)}
got = A.closes_at_or_before(Fake(rounds), "x", [5500, 4000, 3500, 999, 7000])
assert got[7000]["answer"] == 140 and got[5500]["answer"] == 130 and got[4000]["answer"] == 120
assert got[3500]["answer"] == 110 and 999 not in got, got

def rows(ps, start="2026-12-30"):
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    return [{"date": str(d0 + timedelta(days=i)), "cbbtc_usd": str(b), "paxg_usd": str(g), "usdc_usd": "1"} for i, (b, g) in enumerate(ps)]

# drift: bitcoin +10% on a 15/45/40 mix -> index 101.5
o = A.calculate(rows([(100, 100), (110, 100)]), (0.15, 0.45, 0.40), 0.25)
assert o[0]["index"] == "100.0000" and o[0]["event"] == "start" and o[1]["index"] == "101.5000", o
assert abs(float(o[1]["weight_bitcoin"]) - 0.165 / 1.015) < 1e-6
# yearly reset on Jan 1 with cost
o = A.calculate(rows([(100, 100), (110, 100), (110, 100)]), (0.15, 0.45, 0.40), 0.25)
assert o[2]["date"] == "2027-01-01" and o[2]["event"] == "yearly reset" and o[2]["weight_bitcoin"] == "0.150000"
w = [0.165 / 1.015, 0.45 / 1.015, 0.40 / 1.015]; traded = sum(abs(a - b) for a, b in zip(w, (0.15, 0.45, 0.40))) / 2
assert abs(float(o[2]["index"]) - 101.5 * (1 - 0.003 * traded)) < 1e-3, o[2]
# trim: bitcoin doubles -> share 26.1% > 25% -> reset at the next close
o = A.calculate(rows([(100, 100), (200, 100), (200, 100), (200, 100)], "2027-03-01"), (0.15, 0.45, 0.40), 0.25)
assert "above trim" in o[1]["event"] and o[2]["event"] == "trim" and o[2]["weight_bitcoin"] == "0.150000" and o[3]["event"] == "", o
print("ok")
