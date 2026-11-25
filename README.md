# Reduce AI agent costs: the same agent, built 4 ways

One inbox assistant, built four ways and run on two vendors, with every token measured: what each design costs per task, and per *correct* task.

**Read more:** the write-up, with diagrams and what to do about it, is on the ReachMind blog: **[How to reduce AI agent costs: 4 builds, real bills compared](https://www.reachmind.co/blog/reduce-ai-agent-costs/)**.

## Results in one line

A **router** (a decision model triages; a cheap model writes; the strong model steps in only when the decision model isn't sure) cost **5 to 6 times less per correct task** than one big call to the strong model, with replies as good. Tuning the tool agent saved little, and its replies got worse.

Tested on 2026-11-25, one run. Total API cost of the whole test, both vendors: **$0.63**.

## The four builds

| Build | What it does |
|---|---|
| A. One big call | The strong model gets the item plus the whole order database, policy and price list, and answers in one call |
| B. Tool agent | The strong model works in a loop with tools (`get_order`, `get_policy`, `get_prices`, `submit`) and looks up only what it needs |
| C. Tuned agent | B with a trimmed prompt, short tool descriptions, a cap of 4 rounds, and the cheap model writing the reply from the strong model's notes |
| D. Router | A decision model triages with a confidence; the cheap model writes the reply from the real order data; the strong model handles the item only when the decision model is unsure |

| Role | Google | OpenAI |
|---|---|---|
| Strong model | gemini-4-hydrogen | gpt-6.2-sol |
| Cheap model | gemini-3.5-flash-lite | gpt-6-luna |
| Decision model | gemini-decision-1 | gpt-6-luna (decisions endpoint) |

## Results (11 items, one run; Google / OpenAI)

| Build | Cost per 1,000 tasks | Tasks fully right | Reply quality (1 to 5) | Cost per 1,000 correct tasks |
|---|---|---|---|---|
| A. One big call | $9.39 / $7.68 | 11/11 / 8/11 | 4 / 4.67 | **$9.39 / $10.55** |
| B. Tool agent | $7.63 / $6.35 | 10/11 / 8/11 | 4.33 / 5 | **$8.39 / $8.73** |
| C. Tuned agent | $7.38 / $5.49 | 10/11 / 6/11 | 4 / 3.67 | **$8.12 / $10.07** |
| D. Router | $1.26 / $1.58 | 9/11 / 8/11 | 4.67 / 4.33 | **$1.54 / $2.17** |

A task is **correct** when all four triage answers are right (team, urgency, needs a human, needs a reply) and, for customer messages, the draft reply scores at least 4 of 5.

**The hidden multiplier:** on the same two emails, vague tool descriptions ("Gets data.") made build B cost $12.69 instead of $9.42 per 1,000 on Google, and $9.48 instead of $8.49 on OpenAI.

## How the replies were graded

Blind, against a written rubric (`data/reply_labels.yaml`: the facts each reply must and must not contain, plus the policy). `src/judge.py prepare` hides the build and vendor behind random IDs and shuffles the order. In the published run, Claude Opus 5.5 graded the two batches as an isolated agent with only the batch prompt as context and no tools. `src/judge.py grade` does the same through the Anthropic API, for anyone rerunning the test.

## Reproduce it

You need Python 3.12+, [uv](https://docs.astral.sh/uv/), and paid API keys for Google (Gemini) and OpenAI. The full run cost us $0.63; the runner has a hard stop per vendor.

1. Clone this repo **and** [llm-cost-meter](https://github.com/paulomarcos/llm-cost-meter) next to it (the cost meter is a path dependency for now):
   ```bash
   git clone https://github.com/paulomarcos/reduce-ai-agent-costs.git
   git clone https://github.com/paulomarcos/llm-cost-meter.git
   cd reduce-ai-agent-costs && uv sync
   ```
2. Put your keys in `.env` (git-ignored, never commit it):
   ```
   GEMINI_API_KEY=...
   OPENAI_API_KEY=...
   ```
3. Check the models and prices in `config.yaml` and `prices.yaml` against the vendors' pricing pages. They change fast.
4. Pilot (8 tasks, about $0.07), then the full run (92 tasks):
   ```bash
   uv run python src/run.py --pilot
   uv run python src/run.py --builds A,B,C,D
   uv run python src/run.py --builds B_vague --items T1_angry_bilingual_email,T2_order_status_chat
   ```
5. Score, grade and combine:
   ```bash
   uv run python src/score.py
   uv run python src/judge.py prepare && uv run --extra judge python src/judge.py grade
   uv run python src/final.py
   ```

## What's in here

```
src/
  builds.py        the four builds, written once, with an adapter per vendor (GoogleV, OpenAIV)
  run.py           runs every build on every item; resumable; hard budget stop per vendor
  score.py         triage accuracy, cost per task, cost per correct task
  judge.py         blinded reply grading (prepare the batches, grade through the API)
  final.py         unblinds the grades and builds the final table
  export_blog.py   exports the numbers used on the blog page
config.yaml        models, effort settings, caps, budgets
prices.yaml        USD per 1M tokens, dated
data/              the 15 Kumo Supply items (the screen recordings aren't used), order database, policy, price list, labels
runs/main/         calls.jsonl (every API call), results.jsonl (every answer), score.json, final.json, judge/
runs/pilot/        the pilot run, including the two bugs it caught
```

## Limits

- 11 items from one fictional company, one run: patterns, not universal numbers.
- Reply quality rests on 3 customer messages per build and one AI grader.
- One triage label is a judgment call (the order-status chat, labelled shipping; OpenAI sent it to tech, defensibly).
- No screen recordings: the OpenAI models used don't take video input.
- Prices change. Every number is dated 2026-11-25.

## Licence

MIT. The Kumo Supply items are synthetic, made by the author for the [Decisions API test](https://github.com/paulomarcos/gemini-decisions-api-vs-llm).
