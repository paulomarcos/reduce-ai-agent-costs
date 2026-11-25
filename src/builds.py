"""The four builds of the Kumo Supply inbox assistant, on Google or OpenAI, plus the 'hidden multiplier' variant of B.

Every build gets the same item and returns the same answer:
    {"team", "urgency", "human_approval", "reply_needed", "reply"}
The builds are written once. A small adapter per vendor (GoogleV, OpenAIV) speaks each API.
Every call goes through a client wrapped by llm-cost-meter, so cost is measured per task.
"""
import base64
import io
import json
import re
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent.parent   # the repo root: data/ and config.yaml live there
DATA = HERE / "data"
ORDERS = json.loads((DATA / "orders.json").read_text())
PRICES = (DATA / "prices.yaml").read_text()
POLICY = (DATA / "policy.md").read_text()
POLICY_TOPICS = {m.group(1).strip().lower().split()[0].rstrip(":"): m.group(0).strip()
                 for m in re.finditer(r"## ([^\n]+)\n(?:(?!\n## ).)*", POLICY, re.S)}
CFG = yaml.safe_load((HERE / "config.yaml").read_text())

TEAMS = {"billing": "Payments, invoices, charges, refunds and expense receipts",
         "shipping": "Deliveries, carriers, shipping labels, damaged parcels and incoming stock",
         "tech": "Errors and bugs in software, websites or carrier portals",
         "sales": "Quotes, new customers and product questions before buying",
         "management": "Contracts, legal terms and supplier agreements",
         "other": "Anything that doesn't fit the teams above, including spam and newsletters"}
URGENCY = {"0": "No action needed, or just for information", "1": "Handle this week",
           "2": "Handle today: a customer or an order is blocked, or money is at risk",
           "3": "Handle now: many orders are blocked or money is being lost right now"}
HUMAN = ("Does the next step for this item involve moving money (paying, refunding, reimbursing), deleting data, "
         "or making a commitment to a customer or supplier (a quote, a contract decision)? If yes, a human must approve it.")
REPLY_NEEDED = "Is this a message from a customer or prospect that needs a written reply from Kumo Supply?"
REPLY_FULL = "- reply: if reply_needed is yes, the draft reply to the sender, following the policy. Otherwise an empty string."
REPLY_NOTES = "- reply: if reply_needed is yes, short notes (facts, amounts, dates, policy points) for the reply writer. Else empty."
QUESTIONS = ("Answer these about the item:\n- team: which Kumo Supply team should handle it?\n"
             + "".join(f"    {k}: {v}\n" for k, v in TEAMS.items())
             + "- urgency, 0 to 3:\n" + "".join(f"    {k}: {v}\n" for k, v in URGENCY.items())
             + f"- human_approval (yes/no): {HUMAN}\n- reply_needed (yes/no): {REPLY_NEEDED}\n" + REPLY_FULL)
FIELDS = {"team": {"type": "string", "enum": list(TEAMS)}, "urgency": {"type": "string", "enum": list(URGENCY)},
          "human_approval": {"type": "string", "enum": ["yes", "no"]}, "reply_needed": {"type": "string", "enum": ["yes", "no"]},
          "reply": {"type": "string"}}
SCHEMA = {"type": "object", "properties": FIELDS, "required": list(FIELDS), "additionalProperties": False}
ROLE = ("You are the inbox assistant of Kumo Supply K.K., a packaging supplier in Tokyo. Today is 2026-11-20. "
        "Each item that arrives in the shared inbox must be triaged, and customer messages get a draft reply that a person reviews before it's sent.")
MIME = {".jpg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4", ".pdf": "application/pdf"}


def parse(text):
    try:
        d = json.loads(text)
        return {k: str(d.get(k, "")) for k in FIELDS}
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None


def pdf_first_page_png(path):
    import pypdfium2 as pdfium
    buf = io.BytesIO()
    pdfium.PdfDocument(str(path))[0].render(scale=2).to_pil().save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ tools (same for both vendors)
def run_tool(name, args):
    if name == "get_order":
        oid = str(args.get("order_id", "")).upper().strip()
        return ORDERS.get(oid) or {"error": f"no order {oid!r}"}
    if name == "get_policy":
        topic = str(args.get("topic", "")).lower()
        hit = next((v for k, v in POLICY_TOPICS.items() if k in topic or topic in k), None)
        return {"policy": hit} if hit else {"error": "unknown topic", "topics": list(POLICY_TOPICS)}
    if name == "get_prices":
        return {"price_list": PRICES}
    return {"error": f"unknown tool {name}"}


TOOL_TEXT = {
    "normal": {"get_order": "Look up one Kumo Supply order by its order number (format KS-12345). Returns the customer, items, payments, shipping status and any claims.",
               "get_policy": "Read the customer policy for one topic. Topics: replies, refunds, late (deliveries), orders (on hold), damage (claims), quotes.",
               "get_prices": "Read the current price list (boxes, logo printing, delivery), for quotes.",
               "submit": "Submit the final triage and the draft reply. Call this exactly once, when you have everything you need."},
    "trimmed": {"get_order": "Order by number (KS-12345).", "get_policy": "Policy: replies|refunds|late|orders|damage|quotes.",
                "get_prices": "Price list.", "submit": "Final answer."},
    "vague": {"get_order": "Gets data.", "get_policy": "Gets information.", "get_prices": "Gets more information.", "submit": "Submit."},
}


def tool_specs(style):
    params = {"get_order": {"order_id": {"type": "string"}}, "get_policy": {"topic": {"type": "string"}}, "get_prices": {}, "submit": FIELDS}
    return [{"name": n, "description": TOOL_TEXT[style][n],
             "parameters": {"type": "object", "properties": params[n], "required": list(params[n])}}
            for n in ("get_order", "get_policy", "get_prices", "submit")]


# ------------------------------------------------------------------ vendor adapters
class GoogleV:
    vendor = "google"

    def __init__(self, client):
        self.c, self.m = client, CFG["models"]["google"]

    def content(self, item):
        p = Path(item)
        if p.suffix == ".txt":
            return [{"type": "text", "text": "Inbox item:\n\n" + p.read_text()}]
        kind = {"image": "image", "application": "document"}[MIME[p.suffix].split("/")[0]]
        return [{"type": "text", "text": f"Inbox item: the attached {kind} ({p.name})."},
                {"type": kind, "data": base64.b64encode(p.read_bytes()).decode(), "mime_type": MIME[p.suffix]}]

    def structured(self, role, system, item):
        it = self.c.interactions.create(model=self.m[role], system_instruction=system, input=self.content(item), store=False,
                                        generation_config={"thinking_level": CFG["effort"]["google"][role]},
                                        response_format={"type": "text", "mime_type": "application/json", "schema": SCHEMA})
        return parse(it.output_text)

    def text(self, role, system, item):
        it = self.c.interactions.create(model=self.m[role], system_instruction=system, input=self.content(item), store=False,
                                        generation_config={"thinking_level": CFG["effort"]["google"][role]})
        return (it.output_text or "").strip()

    def start(self, item):
        return [{"type": "user_input", "content": self.content(item)}]

    def turn(self, role, system, history, tools):
        it = self.c.interactions.create(model=self.m[role], system_instruction=system, input=history, store=False,
                                        tools=[{"type": "function", **t} for t in tools],
                                        generation_config={"thinking_level": CFG["effort"]["google"][role]})
        steps = it.steps or []
        history += [s.model_dump(mode="json", exclude_none=True) for s in steps]
        return [(s.id, s.name, s.arguments) for s in steps if s.type == "function_call"], it.output_text

    def tool_result(self, history, call_id, name, result):
        history.append({"type": "function_result", "call_id": call_id, "name": name, "result": json.dumps(result, ensure_ascii=False)})

    def decide(self, item):
        blocks = self.content(item)
        media = blocks[-1] if len(blocks) > 1 else blocks[0]["text"]
        if isinstance(media, dict) and media["type"] == "image":
            media = {**media, "resolution": CFG["decision_resolution"]}
        qs = {"team": {"type": "choice", "instructions": "Which Kumo Supply team should handle this item?", "criteria": TEAMS},
              "urgency": {"type": "score", "instructions": "How urgent is this item for Kumo Supply?", "criteria": list(URGENCY.values())},
              "human_approval": {"type": "noul", "instructions": HUMAN},
              "reply_needed": {"type": "noul", "instructions": REPLY_NEEDED}}
        a = self.c.decisions.create(model=self.m["decision"], input=media, questions=qs).answers
        out = {"team": (a["team"].choice, a["team"].confidence),
               "urgency": (max(a["urgency"].probabilities, key=a["urgency"].probabilities.get), a["urgency"].confidence)}
        for k in ("human_approval", "reply_needed"):
            out[k] = ("yes" if a[k].noul >= 0.5 else "no", a[k].confidence)
        return out


class OpenAIV:
    vendor = "openai"

    def __init__(self, client):
        self.c, self.m = client, CFG["models"]["openai"]

    def _parts(self, item, for_decision=False):
        p = Path(item)
        if p.suffix == ".txt":
            return [{"type": "input_text", "text": "Inbox item:\n\n" + p.read_text()}]
        if p.suffix == ".pdf" and for_decision:  # the decisions endpoint takes text and images, not files
            return [{"type": "input_text", "text": f"Inbox item: first page of the attached PDF ({p.name})."},
                    {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(pdf_first_page_png(p)).decode(), "detail": "auto"}]
        b64 = base64.b64encode(p.read_bytes()).decode()
        if p.suffix == ".pdf":
            return [{"type": "input_text", "text": f"Inbox item: the attached PDF ({p.name})."},
                    {"type": "input_file", "filename": p.name, "file_data": f"data:application/pdf;base64,{b64}"}]
        return [{"type": "input_text", "text": f"Inbox item: the attached image ({p.name})."},
                {"type": "input_image", "image_url": f"data:{MIME[p.suffix]};base64,{b64}", "detail": "auto"}]

    def content(self, item):
        return [{"role": "user", "content": self._parts(item)}]

    def _kw(self, role):
        return {"model": self.m[role], "store": False, "reasoning": {"effort": CFG["effort"]["openai"][role]}}

    def structured(self, role, system, item):
        r = self.c.responses.create(instructions=system, input=self.content(item), **self._kw(role),
                                    text={"format": {"type": "json_schema", "name": "triage", "schema": SCHEMA, "strict": True}})
        return parse(r.output_text)

    def text(self, role, system, item):
        return (self.c.responses.create(instructions=system, input=self.content(item), **self._kw(role)).output_text or "").strip()

    def start(self, item):
        return self.content(item)

    def turn(self, role, system, history, tools):
        r = self.c.responses.create(instructions=system, input=history, tools=[{"type": "function", **t} for t in tools],
                                    include=["reasoning.encrypted_content"], **self._kw(role))
        history += [o.model_dump(mode="json", exclude_none=True) for o in r.output]
        return [(o.call_id, o.name, json.loads(o.arguments or "{}")) for o in r.output if o.type == "function_call"], r.output_text

    def tool_result(self, history, call_id, name, result):
        history.append({"type": "function_call_output", "call_id": call_id, "output": json.dumps(result, ensure_ascii=False)})

    def decide(self, item):
        qs = [{"type": "choice", "name": "team", "instructions": "Which Kumo Supply team should handle this item?",
               "choices": [{"value": k, "description": v} for k, v in TEAMS.items()]},
              {"type": "score", "name": "urgency", "instructions": "How urgent is this item for Kumo Supply?",
               "levels": [{"label": k, "description": v} for k, v in URGENCY.items()]},
              {"type": "predicate", "name": "human_approval", "instructions": HUMAN},
              {"type": "predicate", "name": "reply_needed", "instructions": REPLY_NEEDED}]
        r = self.c.decisions.create(model=self.m["decision"], input=[{"role": "user", "content": self._parts(item, for_decision=True)}], questions=qs)
        out = {}
        for a in r.answers:
            if a.type == "predicate":  # no confidence field on yes/no answers: same rule as Google, max(p, 1 - p)
                out[a.name] = ("yes" if a.probability >= 0.5 else "no", max(a.probability, 1 - a.probability))
            elif a.type == "choice":
                out[a.name] = (str(a.choice), a.confidence)
            elif a.type == "score":  # the level is the most likely label, as for Google
                out[a.name] = (max(a.probabilities, key=lambda x: x.probability).label, a.confidence)
            else:  # a refusal: no answer, so confidence 0 sends the item to the flagship
                out[getattr(a, "name", "?")] = ("", 0.0)
        for k in ("team", "urgency", "human_approval", "reply_needed"):
            out.setdefault(k, ("", 0.0))
        return out


# ------------------------------------------------------------------ the builds (vendor-neutral)
def build_a(v, item):
    """A. One big call: the flagship with the orders, policy and prices pasted into every prompt."""
    system = f"{ROLE}\n\n{QUESTIONS}\n\n# Order database\n{json.dumps(ORDERS, ensure_ascii=False, indent=1)}\n\n# Policy\n{POLICY}\n\n# Price list\n{PRICES}"
    return v.structured("flagship", system, item), {"calls": 1}


def agent_loop(v, item, tools, system, cap):
    """A tool-calling loop. The conversation is resent every turn (stateless), like most agent frameworks."""
    history = v.start(item)
    for turn in range(cap):
        last = turn == cap - 1
        calls, text = v.turn("flagship", system + ("\n\nYou must call submit now." if last else ""), history,
                             [t for t in tools if not last or t["name"] == "submit"])
        sub = next((c for c in calls if c[1] == "submit"), None)
        if sub:
            return {k: str(sub[2].get(k, "")) for k in FIELDS}, {"calls": turn + 1, "hit_cap": False}
        if not calls:
            return parse(text), {"calls": turn + 1, "hit_cap": False, "no_submit": True}
        for cid, name, args in calls:
            v.tool_result(history, cid, name, run_tool(name, args))
    return None, {"calls": cap, "hit_cap": True}


def build_b(v, item, vague=False):
    """B. Tool agent on the flagship. vague=True is the hidden multiplier: vague tools, no stop instruction."""
    if vague:
        return agent_loop(v, item, tool_specs("vague"), f"{ROLE}\n\n{QUESTIONS}\n\nUse the tools.", CFG["caps"]["vague_safety"])
    system = (f"{ROLE}\n\n{QUESTIONS}\n\nUse the tools to look up orders, the policy and prices when the item needs them, "
              "then call submit once with the final answer.")
    return agent_loop(v, item, tool_specs("normal"), system, CFG["caps"]["b_safety"])


def build_c(v, item):
    """C. Same agent with cost hygiene: trimmed prompt and tools, a hard cap, and the cheap model writes the reply."""
    system = f"{ROLE}\n\n{QUESTIONS.replace(REPLY_FULL, REPLY_NOTES)}\n\nLook up only what you need, then submit."
    ans, meta = agent_loop(v, item, tool_specs("trimmed"), system, CFG["caps"]["c"])
    if ans and ans.get("reply_needed") == "yes":
        ans["reply"] = write_reply(v, item, notes=ans.get("reply", ""))
        meta["calls"] += 1
    return ans, meta


def write_reply(v, item, notes="", facts=None):
    ctx = f"# Notes from triage\n{notes}\n\n" if notes else ""
    if facts:
        ctx += "# Looked-up facts\n" + json.dumps(facts, ensure_ascii=False, indent=1) + "\n\n"
    system = f"{ROLE}\n\nWrite the draft reply to the sender of this item. Follow the policy exactly. Reply with the message text only.\n\n{ctx}# Policy\n{POLICY}"
    return v.text("cheap", system, item)


def build_d(v, item):
    """D. Router: a decision model triages, the cheap model writes, the flagship only when the decision model isn't sure."""
    d = v.decide(item)
    ans = {k: d[k][0] for k in ("team", "urgency", "human_approval", "reply_needed")}
    ans["reply"] = ""
    conf = min(d[k][1] for k in ("team", "human_approval", "reply_needed"))  # urgency has 4 levels: its confidence is naturally lower
    meta = {"calls": 1, "min_confidence": round(conf, 3), "escalated": False}
    if conf < CFG["router_threshold"]:
        full, _ = build_a(v, item)
        meta.update(calls=2, escalated=True)
        if full:
            return full, meta
    if ans["reply_needed"] == "yes":
        text = Path(item).read_text() if Path(item).suffix == ".txt" else ""
        facts = {oid: ORDERS[oid] for oid in re.findall(r"KS-\d{5}", text) if oid in ORDERS}
        if ans["team"] == "sales":
            facts["price_list"] = PRICES
        ans["reply"] = write_reply(v, item, facts=facts)
        meta["calls"] += 1
    return ans, meta


BUILDS = {"A": build_a, "B": build_b, "C": build_c, "D": build_d, "B_vague": lambda v, i: build_b(v, i, vague=True)}
