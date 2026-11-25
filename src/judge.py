"""Grade the draft replies blind, with a rubric.

  uv run python src/judge.py prepare           # write runs/main/judge/batch1.md, batch2.md and key.json (no API calls)
  uv run python src/judge.py grade             # grade each batch with Claude Opus 5.5 through the Anthropic API (costs money)
  uv run python src/final.py                   # unblind and combine with cost and triage

In the published run (2026-11-25), the batches were graded by Claude Opus 5.5 running as an isolated agent
with only the batch prompt as context and no tools, not through the API. `grade` is the API equivalent,
for anyone rerunning the test. It needs ANTHROPIC_API_KEY (or `ant auth login`).
"""
import json, random, sys
from pathlib import Path
import yaml

J = Path("runs/main/judge")
ITEMS = ["T1_angry_bilingual_email", "T2_order_status_chat", "T3_b2b_quote_request"]


def prepare():
    labels = yaml.safe_load(open("data/reply_labels.yaml"))
    res = [r for r in map(json.loads, open("runs/main/results.jsonl")) if r["ok"] and r["item"] in ITEMS]
    random.Random(42).shuffle(res)                       # blind and shuffled; the key stays on disk
    key, batches = {}, [[], []]
    for i, r in enumerate(res):
        rid = f"R{i + 1:02d}"
        key[rid] = {"vendor": r["vendor"], "build": r["build"], "item": r["item"]}
        batches[i % 2].append({"id": rid, "item": r["item"], "reply": (r["answer"] or {}).get("reply", "")})
    J.mkdir(parents=True, exist_ok=True)
    json.dump(key, open(J / "key.json", "w"), indent=1)
    msgs = {it: Path(f"data/items/text/{it}.txt").read_text() for it in ITEMS}
    policy = Path("data/policy.md").read_text()
    for b, batch in enumerate(batches, 1):
        p = ["You are grading draft customer-service replies written by AI systems. Use only what is in this message. Grade each reply independently.",
             "\n# The company policy the replies must follow\n" + policy,
             "\n# The customer messages being answered\n" + "\n\n".join(f"## {k}\n{v}" for k, v in msgs.items()),
             "\n# What a correct reply must and must not contain, per message\n" + yaml.safe_dump({k: labels[k] for k in ITEMS}, allow_unicode=True, sort_keys=False),
             "\n# Rubric\nFor each reply: (1) count how many 'must' points it fully meets, (2) list any 'must_not' it violates, (3) give an overall score 1 to 5: "
             "5 = correct, complete, follows policy, ready to send after a quick look; 4 = correct with a small omission; 3 = usable after edits; "
             "2 = a significant error or missing key fact; 1 = wrong, harmful or unusable. A violated 'must_not' caps the score at 2. An empty reply scores 1.",
             "\n# Replies to grade\n" + "\n\n".join(f"### {x['id']} (answering {x['item']})\n{x['reply'] or '(empty)'}" for x in batch),
             '\n# Output\nReturn ONLY a JSON array, one object per reply, nothing else: '
             '[{"id": "R01", "must_met": 4, "must_total": 6, "must_not_violated": [], "score": 4, "reason": "one short sentence"}]']
        (J / f"batch{b}.md").write_text("\n".join(p))
    print(f"wrote {len(batches)} batches ({sum(map(len, batches))} replies) and the key to {J}")


def grade():
    import anthropic
    client = anthropic.Anthropic()
    for f in sorted(J.glob("batch*.md")):
        out = J / f.name.replace("batch", "scores_batch").replace(".md", ".json")
        if out.exists():
            print("skip", out, "(already graded)"); continue
        r = client.beta.messages.create(
            model="claude-opus-5-5", max_tokens=16000,
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",   # on a policy decline, the API retries on a fallback model
            messages=[{"role": "user", "content": f.read_text()}])
        if r.stop_reason == "refusal":
            sys.exit(f"{f.name}: the grader declined ({r.stop_details}). Nothing saved.")
        text = "".join(b.text for b in r.content if b.type == "text").strip()
        scores = json.loads(text[text.find("["): text.rfind("]") + 1])
        ids = {x["id"] for x in scores}
        missing = sorted(set(json.load(open(J / "key.json"))) & set(re_ids(f)) - ids)
        if missing:
            print(f"WARNING {f.name}: no grade for {missing}; grade them again before running final.py")
        json.dump(scores, open(out, "w"), indent=1, ensure_ascii=False)
        print("graded", f.name, len(scores), "replies ->", out)


def re_ids(f):
    import re
    return re.findall(r"^### (R\d+) ", f.read_text(), re.M)


if __name__ == "__main__":
    {"prepare": prepare, "grade": grade}[sys.argv[1] if len(sys.argv) > 1 else "prepare"]()
