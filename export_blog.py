"""Export the results for the blog page (no typed numbers). Local only, no API calls."""
import collections, json, sys
from pathlib import Path
import yaml
SITE = Path(sys.argv[1])
P = yaml.safe_load(open("prices.yaml"))["models"]
CFG = yaml.safe_load(open("config.yaml"))
final = json.load(open("runs/main/final.json"))
res = {(r["vendor"], r["build"], r["item"]): r for r in map(json.loads, open("runs/main/results.jsonl")) if r["ok"]}
ok = {(r["vendor"], r["build"], r["item"], r["attempt"]) for r in res.values()}
calls = [c for c in map(json.loads, open("runs/main/calls.jsonl")) if (c["vendor"], c["build"], c["task"], c["attempt"]) in ok]
split = collections.defaultdict(lambda: {"input": 0.0, "output": 0.0, "tasks": set()})
per_item = collections.defaultdict(lambda: {"calls": 0, "cost": 0.0, "tokens": 0})
cached_total = 0
for c in calls:
    p = P[c["model"]]; vb = (c["vendor"], c["build"])
    split[vb]["input"] += ((c["input_tokens"] - c["cached_tokens"]) * p["input"] + c["cached_tokens"] * p.get("cached_input", p["input"])) / 1e6
    split[vb]["output"] += c["output_tokens"] * p["output"] / 1e6
    split[vb]["tasks"].add(c["task"])
    k = (c["vendor"], c["build"], c["task"]); per_item[k]["calls"] += 1; per_item[k]["cost"] += c["cost_usd"]; per_item[k]["tokens"] += c["input_tokens"] + c["output_tokens"]
    cached_total += c["cached_tokens"]
two = ["T1_angry_bilingual_email", "T2_order_status_chat"]
vague = {v: {b: {"calls": sum(per_item[(v, b, i)]["calls"] for i in two) / 2,
                 "cost_per_1000": round(1000 * sum(per_item[(v, b, i)]["cost"] for i in two) / 2, 2),
                 "tokens": sum(per_item[(v, b, i)]["tokens"] for i in two)} for b in ("B", "B_vague")} for v in ("google", "openai")}
cache = {v: {"cached_tokens": 0, "input_tokens": 0, "saved_usd": 0.0, "discount_pct": None} for v in ("google", "openai")}
for c in calls:
    p = P[c["model"]]
    cache[c["vendor"]]["cached_tokens"] += c["cached_tokens"]; cache[c["vendor"]]["input_tokens"] += c["input_tokens"]
    if c["cached_tokens"]:
        cache[c["vendor"]]["saved_usd"] += c["cached_tokens"] * (p["input"] - p["cached_input"]) / 1e6
        cache[c["vendor"]]["discount_pct"] = round(100 * (1 - p["cached_input"] / p["input"]))
        cache[c["vendor"]].setdefault("models", set()).add(c["model"])
for v in cache:
    cache[v]["models"] = sorted(cache[v].get("models", []))
    cache[v]["saved_usd"] = round(cache[v]["saved_usd"], 4)
    cache[v]["share_pct"] = round(100 * cache[v]["cached_tokens"] / max(cache[v]["input_tokens"], 1), 1)
spend = collections.defaultdict(float)
for d in ("runs/main", "runs/pilot"):
    for c in map(json.loads, open(f"{d}/calls.jsonl")):
        spend[c["vendor"]] += c["cost_usd"]
reply = lambda v, b, i: (res[(v, b, i)]["answer"] or {}).get("reply", "")
out = {
    "date": "2026-11-25",
    "rows": {f'{r["vendor"]}:{r["build"]}': {**r, "cost_split": {k: round(1000 * split[(r["vendor"], r["build"])][k] / len(split[(r["vendor"], r["build"])]["tasks"]), 2) for k in ("input", "output")}} for r in final},
    "vague": vague, "cache": cache,
    "spend": {k: round(v, 2) for k, v in spend.items()}, "spend_total": round(sum(spend.values()), 2),
    "models": CFG["models"], "prices": {m: P[m] for m in ("gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-decision-1", "gpt-6.2-sol", "gpt-6-luna")},
    "items": len({k[2] for k in res}), "cached_tokens_total": cached_total,
    "example": {"item": "T2_order_status_chat", "message": Path("data/items/text/T2_order_status_chat.txt").read_text().strip(),
                "c_reply": reply("google", "C", "T2_order_status_chat"), "d_reply": reply("google", "D", "T2_order_status_chat")},
}
dest = SITE / "content/blog/reduce-ai-agent-costs.json"
dest.write_text(json.dumps(out, indent=1, ensure_ascii=False))
print("wrote", dest)
for k, r in out["rows"].items():
    print(k, r["cost_per_1000"], r["cost_split"], r["tasks_correct"], r["cost_per_1000_correct"])
print(out["vague"], out["spend"], out["cached_tokens_total"])
