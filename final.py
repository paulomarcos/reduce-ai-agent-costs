"""Combine cost, triage and the blinded reply grades into the final table. Local only."""
import collections, json, statistics
from pathlib import Path
J = Path("runs/main/judge")
key = json.load(open(J / "key.json"))
grades = {g["id"]: g for f in ("scores_batch1.json", "scores_batch2.json") for g in json.load(open(J / f))}
assert len(grades) == len(key) == 28, (len(grades), len(key))
sc = json.load(open("runs/main/score.json"))
res = {(r["vendor"], r["build"], r["item"]): r for r in map(json.loads, open("runs/main/results.jsonl")) if r["ok"]}
wrong = {(w[0], w[1], w[2]) for w in sc["wrong"]}
reply = collections.defaultdict(dict)
for rid, k in key.items():
    reply[(k["vendor"], k["build"])][k["item"]] = grades[rid]
calls = [json.loads(l) for l in open("runs/main/calls.jsonl")]
okatt = {(r["vendor"], r["build"], r["item"], r["attempt"]) for r in res.values()}
cost = collections.defaultdict(float)
for c in calls:
    if (c["vendor"], c["build"], c["task"], c["attempt"]) in okatt:
        cost[(c["vendor"], c["build"], c["task"])] += c["cost_usd"]
rows = []
for r in sc["rows"]:
    vb = (r["vendor"], r["build"]); g = reply[vb]
    items = [k[2] for k in res if k[:2] == vb]
    correct = sum(1 for it in items if (vb[0], vb[1], it) not in wrong and (it not in g or g[it]["score"] >= 4))
    total_cost = sum(cost[(vb[0], vb[1], it)] for it in items)
    r2 = {**r, "reply_score_mean": round(statistics.mean(x["score"] for x in g.values()), 2) if g else None,
          "replies_ready": f"{sum(1 for x in g.values() if x['score'] >= 4)}/{len(g)}",
          "tasks_correct": f"{correct}/{len(items)}",
          "cost_per_1000_correct": round(1000 * total_cost / correct, 2) if correct else None}
    rows.append(r2)
json.dump(rows, open("runs/main/final.json", "w"), indent=1)
h = ["vendor", "build", "cost_per_1000", "triage_lenient", "reply_score_mean", "replies_ready", "tasks_correct", "cost_per_1000_correct", "calls_per_task", "output_tok", "seconds_median"]
print(" | ".join(h))
for r in rows:
    print(" | ".join(str(r[x]) for x in h))
