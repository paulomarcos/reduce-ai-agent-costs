"""Score the run: triage accuracy, cost per task, cost per correct task. Local only, no API calls."""
import collections, json, statistics, sys
from pathlib import Path
import yaml

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/main")
YN = {True: "yes", False: "no"}
norm = lambda v: YN.get(v, str(v)) if isinstance(v, bool) else str(v)
raw = yaml.safe_load(open("data/triage_labels.yaml"))
REPLY = {"T1_angry_bilingual_email": ("yes", []), "T2_order_status_chat": ("yes", []), "T3_b2b_quote_request": ("yes", []),
         "P4_damage_claim_form": ("yes", ["no"])}   # a claim form a customer emailed in: a reply is defensible, so is none
labels = {}
for item, qs in raw.items():
    L = {}
    for q in ("team", "urgency", "human_approval"):
        v = qs[q]
        L[q] = (norm(v["answer"]), [norm(x) for x in v.get("also_ok", [])]) if isinstance(v, dict) else (norm(v), [])
    L["reply_needed"] = REPLY.get(item, ("no", []))
    labels[item] = L

res = [r for r in map(json.loads, (OUT / "results.jsonl").open()) if r["ok"]]
calls = [json.loads(l) for l in (OUT / "calls.jsonl").open()]
ok_attempts = {(r["vendor"], r["build"], r["item"], r["attempt"]) for r in res}
cost = collections.defaultdict(float); ncalls = collections.Counter(); tok = collections.defaultdict(lambda: [0, 0, 0])
for c in calls:
    k = (c["vendor"], c["build"], c["task"], c["attempt"])
    if k in ok_attempts:   # only the attempt that succeeded counts
        cost[k[:3]] += c["cost_usd"]; ncalls[k[:3]] += 1
        t = tok[k[:3]]; t[0] += c["input_tokens"]; t[1] += c["cached_tokens"]; t[2] += c["output_tokens"]

rows, wrong = [], []
groups = collections.defaultdict(list)
for r in res:
    groups[(r["vendor"], r["build"])].append(r)
for (vn, b), rs in sorted(groups.items(), key=lambda x: (x[0][1], x[0][0])):
    strict = lenient = n = items_all_right = 0
    for r in rs:
        a, L = r["answer"] or {}, labels[r["item"]]
        all_ok = True
        for q, (ans, ok) in L.items():
            got = str(a.get(q, "")).strip().lower()
            n += 1; strict += got == ans; lenient += got == ans or got in ok
            if not (got == ans or got in ok):
                all_ok = False; wrong.append((vn, b, r["item"], q, got, ans))
        items_all_right += all_ok
    c = [cost[(vn, b, r["item"])] for r in rs]
    rows.append(dict(vendor=vn, build=b, tasks=len(rs), triage_strict=round(100 * strict / n, 1), triage_lenient=round(100 * lenient / n, 1),
                     items_fully_right=items_all_right, calls_per_task=round(statistics.mean(ncalls[(vn, b, r["item"])] for r in rs), 2),
                     input_tok=round(statistics.mean(tok[(vn, b, r["item"])][0] for r in rs)), cached_tok=round(statistics.mean(tok[(vn, b, r["item"])][1] for r in rs)),
                     output_tok=round(statistics.mean(tok[(vn, b, r["item"])][2] for r in rs)),
                     cost_per_task=round(statistics.mean(c), 5), cost_per_1000=round(1000 * statistics.mean(c), 2),
                     cost_per_correct_item_per_1000=round(1000 * sum(c) / max(items_all_right, 1), 2),
                     seconds_median=round(statistics.median(r["seconds"] for r in rs), 1),
                     escalated=sum(1 for r in rs if r["meta"].get("escalated")), hit_cap=sum(1 for r in rs if r["meta"].get("hit_cap"))))
json.dump({"rows": rows, "wrong": wrong}, open(OUT / "score.json", "w"), indent=1, ensure_ascii=False)
hdr = ["vendor", "build", "tasks", "triage_lenient", "items_fully_right", "calls_per_task", "input_tok", "cached_tok", "output_tok", "cost_per_1000", "cost_per_correct_item_per_1000", "seconds_median", "escalated", "hit_cap"]
print(" | ".join(hdr))
for r in rows:
    print(" | ".join(str(r[h]) for h in hdr))
