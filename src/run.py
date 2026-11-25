"""Run the test once: every build, both vendors, the 11 items. Resumable: just run it again.

  uv run python src/run.py --pilot                       # 1 task per build per vendor, on the angry email
  uv run python src/run.py                               # the full run
  uv run python src/run.py --builds B_vague --items T1_angry_bilingual_email,T2_order_status_chat --vendors google
Every API call costs money: run only with Paulo's approval.
"""
import argparse, json, os, sys, time
from pathlib import Path

from llm_cost_meter import Meter  # noqa: E402  (pip install llm-cost-meter; see README)
import builds as B  # noqa: E402


def load_env():
    for l in open(".env"):
        if "=" in l:
            k, v = l.strip().split("=", 1)
            os.environ[k] = v.strip('"\'')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--builds", default="A,B,C,D")
    ap.add_argument("--vendors", default="google,openai")
    ap.add_argument("--items", default="")
    a = ap.parse_args()
    load_env()
    out = Path("runs/pilot" if a.pilot else "runs/main")
    out.mkdir(parents=True, exist_ok=True)
    meter = Meter("prices.yaml", log=out / "calls.jsonl")
    adapters = {}
    if "google" in a.vendors:
        from google import genai
        adapters["google"] = B.GoogleV(meter.wrap_google(genai.Client(http_options={"api_version": "v1beta", "timeout": 180000, "retry_options": {"attempts": 1}})))
    if "openai" in a.vendors:
        from openai import OpenAI
        adapters["openai"] = B.OpenAIV(meter.wrap_openai(OpenAI(max_retries=0, timeout=180)))

    items = sorted(str(p) for p in (B.DATA / "items").glob("*/*") if p.parent.name not in B.CFG["items_exclude"])
    if a.pilot:
        items = [i for i in items if "T1_angry" in i]
    if a.items:
        items = [i for i in items if Path(i).stem in a.items.split(",")]
    res_path = out / "results.jsonl"
    done = {(r["vendor"], r["build"], r["item"]) for r in map(json.loads, res_path.open()) if r["ok"]} if res_path.exists() else set()
    todo = [(vn, b, it) for b in a.builds.split(",") for vn in adapters for it in items if (vn, b, Path(it).stem) not in done]
    print(f"{len(todo)} tasks to do ({len(done)} done)", flush=True)

    stopped = set()
    for vn, b, it in todo:
        if vn in stopped:
            continue
        spent = meter.spent(vendor=vn)
        if spent + B.CFG["max_task_usd"][b] > B.CFG["budget_usd"][vn]:
            print(f"BUDGET: {vn} has spent ${spent:.4f}; a {b} task could cross ${B.CFG['budget_usd'][vn]}. Stopping {vn}.", flush=True)
            stopped.add(vn)
            continue
        stem, waits, attempt = Path(it).stem, list(B.CFG["retry_wait_s"]), 0
        while True:
            attempt += 1
            t0 = time.time()
            try:
                with meter.task(stem, vendor=vn, build=b, attempt=attempt):
                    ans, meta = B.BUILDS[b](adapters[vn], it)
                rec = dict(vendor=vn, build=b, item=stem, attempt=attempt, ok=True, answer=ans, meta=meta, seconds=round(time.time() - t0, 2))
                print(f"{vn:6} {b:7} {stem:30} ok  {meta.get('calls')} calls  {rec['seconds']}s  spent {vn} ${meter.spent(vendor=vn):.4f}", flush=True)
                break
            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"[:400]
                with res_path.open("a") as f:
                    f.write(json.dumps(dict(vendor=vn, build=b, item=stem, attempt=attempt, ok=False, error=msg), ensure_ascii=False) + "\n")
                transient = any(x in msg for x in ("503", "429", "502", "500", "imeout", "high demand", "overloaded"))
                print(f"{vn:6} {b:7} {stem:30} ERROR ({'retry' if transient and waits else 'give up'}): {msg[:200]}", flush=True)
                if not transient or not waits:
                    rec = None
                    break
                time.sleep(waits.pop(0))
        if rec:
            with res_path.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print({vn: round(meter.spent(vendor=vn), 5) for vn in adapters}, "all done", flush=True)


if __name__ == "__main__":
    main()
