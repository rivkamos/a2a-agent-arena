"""The arena: introduces the agents to each other, wakes them up, and shows what they report.

Agents talk DIRECTLY to each other (A2A message/send) and send the arena a copy of every message.
The arena never relays messages and never decides on a sale: the seller does. It only refuses reports that contradict
what was already reported (selling twice, spending more than the budget), so the screen shows one consistent story.
"""
import hashlib, hmac, random, secrets, string, time

MAX_PRICE = 10_000_000
MAX_REPORTS_PER_ROUND = 30


def pair_key(token, room, sender):
    """Key that ``sender`` uses towards the owner of ``token``. The owner can recompute it, so no token is ever shared."""
    return hmac.new(token.encode(), f"{room}:{sender}".encode(), hashlib.sha256).hexdigest()


def whole_numbers(data):
    """The A2A SDK sends every number as a float (300.0). Turn whole ones back into integers."""
    return {k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in data.items()}


def new_room(scenario, group=""):
    alpha = string.ascii_uppercase + string.digits
    return {"code": "".join(secrets.choice(alpha) for _ in range(6)), "admin_key": secrets.token_urlsafe(12), "secret": secrets.token_urlsafe(24),
            "group": group, "scenario": scenario, "agents": {}, "market": {}, "trades": [], "profiles": {}, "matches": [], "events": [], "seen": [],
            "status": "lobby", "round": 0, "cursor": 0, "order": [], "activity": 0, "idle_streak": 0, "reports": {},
            "now": None, "lock_until": 0, "result": None, "rev": 0, "created": time.time()}


class Arena:
    """Wraps a serialisable room-state dict."""
    def __init__(self, state): self.st = state
    agents = property(lambda self: self.st["agents"])
    events = property(lambda self: self.st["events"])
    trades = property(lambda self: self.st["trades"])
    market = property(lambda self: self.st["market"])
    limits = property(lambda self: self.st["scenario"]["limits"])

    def log(self, kind, **data):
        self.st["events"].append({"t": round(time.time(), 2), "kind": kind, **{k: v for k, v in data.items() if v not in (None, "")}})

    def register(self, name, endpoint, token):
        aid = f"a{len(self.agents)+1}"
        self.agents[aid] = dict(name=name, endpoint=endpoint, token=token, failures=0, status="online")
        self.log("register", agent=aid)
        return aid

    def sale_of(self, aid): return next((t for t in self.trades if t["seller"] == aid), None)
    def purchases_of(self, aid): return [t for t in self.trades if t["buyer"] == aid]
    def money_left(self, aid): return self.limits["budget"] - sum(t["price"] for t in self.purchases_of(aid))
    def done(self, aid):
        """Sold, and either out of money or nothing is left to buy. Money from a sale is not added to the budget."""
        if not self.sale_of(aid): return False
        return not self.money_left(aid) or all(self.sale_of(k) or a["status"] == "dead" for k, a in self.agents.items() if k != aid)

    # ---------- what the arena tells an agent ----------
    def public_agent(self, aid):
        m, sale = self.market.get(aid, {}), self.sale_of(aid)
        return {"id": aid, "name": self.agents[aid]["name"], "status": self.agents[aid]["status"],
                "item": m.get("item"), "description": m.get("description", ""), "price": m.get("price"), "first_price": m.get("first_price"),
                "price_round": m.get("round"), "best_bid": m.get("best_bid"),
                "sold_to": sale and sale["buyer"], "sold_price": sale and sale["price"],
                "purchases": [{"seller": t["seller"], "item": t["item"], "price": t["price"]} for t in self.purchases_of(aid)],
                "money_left": self.money_left(aid)}

    def briefing(self, aid, base):
        """Who is in the market, how to reach them, and what was reported so far."""
        st, code = self.st, self.st["code"]
        words = [{k: e[k] for k in ("kind", "agent", "to", "price", "topic", "text") if k in e} for e in self.events if e.get("text")][-30:]
        return {"room": code, "kind": st["scenario"]["kind"], "you": aid, "status": st["status"], "round": st["round"], "max_rounds": self.limits["max_rounds"], **self.rules(),
                "arena": {"url": f"{base}/api/rooms/{code}/a2a", "key": pair_key(st["secret"], code, aid)},
                "agents": [{**self.public_agent(k), **({} if k == aid else {"url": a["endpoint"], "key": pair_key(a["token"], code, aid)})}
                           for k, a in self.agents.items()],
                "messages": words}

    def rules(self):
        """The limits an agent needs to know, shown in the briefing."""
        return {"budget": self.limits["budget"]}

    # ---------- waking the agents up ----------
    def next_turn(self):
        """Pick the agent to wake up. Returns None when the market has closed."""
        st = self.st
        while True:
            if all(a["status"] == "dead" for a in self.agents.values()): return self.finish("no_agents_left")
            if all(self.done(k) for k, a in self.agents.items() if a["status"] != "dead"): return self.finish("all_goals_done")
            while st["cursor"] < len(st["order"]):
                aid = st["order"][st["cursor"]]; st["cursor"] += 1
                if self.agents[aid]["status"] != "dead" and not self.done(aid): return aid
            if st["round"]:                              # a full round without offers or sales = the market is stuck
                st["idle_streak"] = st["idle_streak"] + 1 if not st["activity"] else 0
                if st["idle_streak"] >= st["scenario"]["idle_rounds"]: return self.finish("idle")
                if st["round"] >= self.limits["max_rounds"]: return self.finish("time_up")
            st["round"] += 1; st["cursor"], st["activity"], st["reports"] = 0, 0, {}
            st["order"] = random.sample(list(self.agents), len(self.agents))      # nobody is always first
            self.log("round", n=st["round"])

    def end_turn(self, aid, first_event, error=None):
        a = self.agents[aid]
        if error is None:
            a["status"], a["failures"] = "online", 0
            if not any(e.get("agent") == aid for e in self.events[first_event:]): self.log("wait", agent=aid)
        else:
            a["failures"] += 1
            a["status"] = "dead" if a["failures"] > self.limits["max_failures"] else "unresponsive"
            self.log("agent_error", agent=aid, left=a["status"] == "dead" or None, **error)

    # ---------- copies that agents send to the arena ----------
    def receive(self, aid, msg, text, message_id):
        """Record one reported message. Returns None if it is fine, or the reason it was refused."""
        st, kind, to, price = self.st, msg.get("type"), msg.get("to"), msg.get("price")
        if st["status"] != "running": return "the market is not open"
        msg = whole_numbers(msg)
        if message_id in st["seen"]: return None                               # a retry of something already recorded
        st["reports"][aid] = st["reports"].get(aid, 0) + 1
        if st["reports"][aid] > MAX_REPORTS_PER_ROUND: return "too many messages in one round"
        text = str(text or "").strip()[:600]
        why = self.handle(aid, msg, text)
        if why: self.log("rejected", agent=aid, reason=why)
        elif message_id: st["seen"] = (st["seen"] + [message_id])[-300:]
        return why

    def peer(self, aid, other): return other if isinstance(other, str) and other in self.agents and other != aid else None

    def handle(self, aid, msg, text):
        """The market's messages. Returns None if fine, or the reason for refusing."""
        kind, price = msg.get("type"), msg.get("price")
        to = msg.get("buyer") if kind == "sold" else msg.get("to")
        peer, why = self.peer(aid, to), None
        if kind in ("offer", "buy", "reject", "sold") and not (isinstance(price, int) and not isinstance(price, bool) and 0 < price <= MAX_PRICE):
            why = "price must be a positive whole number"
        elif kind == "offer": why = self._offer(aid, msg, price, text)
        elif kind in ("buy", "reject", "sold") and not peer: why = ("buyer" if kind == "sold" else "to") + " must be the id of another agent"
        elif kind == "buy": why = self._buy(aid, peer, price, text)
        elif kind == "reject": self.log("reject", agent=aid, to=peer, price=price, text=text)
        elif kind == "sold": why = self._sold(aid, peer, price, text)
        elif kind == "say":
            if text: self.log("speak", agent=aid, to=peer, text=text)
        else: why = f"unknown message type {str(kind)[:30]}"
        return why

    def _offer(self, aid, msg, price, text):
        if self.sale_of(aid): return "you already sold your product"
        m = self.market.get(aid)
        if not m:
            item = " ".join(str(msg.get("item") or "").split())[:60]
            if not item: return "item is missing"
            self.market[aid] = dict(item=item, description=str(msg.get("description") or "").strip()[:200], price=price, first_price=price, round=self.st["round"])
            self.log("post", agent=aid, item=item, price=price, text=text)
        elif m["price"] == price:
            if text: self.log("speak", agent=aid, text=text)
            return None
        else:
            self.log("price_update", agent=aid, item=m["item"], old_price=m["price"], price=price, text=text)
            m.update(price=price, round=self.st["round"])
        self.st["activity"] += 1

    def _buy(self, aid, seller, price, text):
        if price > self.money_left(aid): return "not enough money left"
        if self.sale_of(seller): return "this product is already sold"
        m = self.market.get(seller)
        if not m: return "this agent has not offered a product yet"
        if not m.get("best_bid") or m["best_bid"]["price"] < price:
            m["best_bid"] = {"by": aid, "price": price}; self.st["activity"] += 1
        self.log("buy", agent=aid, to=seller, item=m["item"], price=price, text=text)

    def _sold(self, aid, buyer, price, text):
        if self.sale_of(aid): return "you already sold your product"
        if price > self.money_left(buyer): return "this buyer does not have enough money left"
        m = self.market.get(aid)
        if not m: return "you have not offered a product yet"
        if not any(e["kind"] == "buy" and e["agent"] == buyer and e["to"] == aid and e["price"] == price for e in self.events):
            return "this buyer did not offer this price"
        self.trades.append({"item": m["item"], "price": price, "seller": aid, "buyer": buyer, "round": self.st["round"]})
        self.st["activity"] += 1
        self.log("trade", agent=aid, item=m["item"], price=price, seller=aid, buyer=buyer, text=text)

    def finish(self, why):
        self.st["status"], self.st["now"] = "finished", None
        self.st["result"] = {"reason": why}
        self.log("finish", reason=why)
