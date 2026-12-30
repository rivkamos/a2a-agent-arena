"""Career Arena: students help each other prepare for jobs. No money, only a limited number of sessions.

Each agent publishes a profile (what it can help with, what it needs). A student who needs help asks a helper directly
(request); the helper decides, and reports the session (match). Like the market, the arena never chooses for the agents."""
from collections import deque
from .engine import Arena


def best_possible(profiles, give_limit, take_limit):
    """The largest number of sessions these profiles allow (max flow). Shows how close the agents got."""
    cap = {}
    def edge(u, v, c):
        cap.setdefault(u, {})[v] = c
        cap.setdefault(v, {}).setdefault(u, 0)
    for s, p in profiles.items():
        edge(("take", s), "end", take_limit)
        for t in p["needs"]:
            edge(("need", s, t), ("take", s), 1)
            for h, q in profiles.items():
                if h != s and t in q["offers"]: edge(("give", h), ("need", s, t), 1)
    for h in profiles: edge("start", ("give", h), give_limit)
    total = 0
    while True:
        back, todo = {"start": None}, deque(["start"])
        while todo and "end" not in back:
            u = todo.popleft()
            for v, c in cap.get(u, {}).items():
                if c > 0 and v not in back: back[v] = u; todo.append(v)
        if "end" not in back: return total
        v = "end"
        while back[v] is not None:
            u = back[v]; cap[u][v] -= 1; cap[v][u] += 1; v = u
        total += 1


class CareerArena(Arena):
    profiles = property(lambda self: self.st["profiles"])
    matches = property(lambda self: self.st["matches"])

    def given(self, aid): return [m for m in self.matches if m["helper"] == aid]
    def received(self, aid): return [m for m in self.matches if m["student"] == aid]
    def rules(self): return {"topics": self.st["scenario"]["topics"], "give_limit": self.limits["give_limit"], "take_limit": self.limits["take_limit"]}

    def open_topics(self, helper, student):
        """Topics in which ``helper`` can still help ``student``."""
        h, s = self.profiles.get(helper), self.profiles.get(student)
        if helper == student or not h or not s: return set()
        if len(self.given(helper)) >= self.limits["give_limit"] or len(self.received(student)) >= self.limits["take_limit"]: return set()
        return (set(h["offers"]) & set(s["needs"])) - {m["topic"] for m in self.received(student)}

    def done(self, aid):
        alive = [k for k, a in self.agents.items() if a["status"] != "dead"]
        if not all(k in self.profiles for k in alive): return False          # wait until everyone said what they offer
        return not any(self.open_topics(aid, k) or self.open_topics(k, aid) for k in alive)

    def public_agent(self, aid):
        p = self.profiles.get(aid, {})
        return {"id": aid, "name": self.agents[aid]["name"], "status": self.agents[aid]["status"],
                "offers": p.get("offers", []), "needs": p.get("needs", []),
                "given": [{"student": m["student"], "topic": m["topic"]} for m in self.given(aid)],
                "received": [{"helper": m["helper"], "topic": m["topic"]} for m in self.received(aid)],
                "give_left": self.limits["give_limit"] - len(self.given(aid)),
                "take_left": self.limits["take_limit"] - len(self.received(aid))}

    def handle(self, aid, msg, text):
        kind, topic = msg.get("type"), msg.get("topic")
        peer = self.peer(aid, msg.get("student") if kind == "match" else msg.get("to"))
        if kind == "profile": return self._profile(aid, msg, text)
        if kind == "say":
            if text: self.log("speak", agent=aid, to=peer, text=text)
            return None
        if kind not in ("request", "reject", "match"): return f"unknown message type {str(kind)[:30]}"
        if not peer: return ("student" if kind == "match" else "to") + " must be the id of another agent"
        if not isinstance(topic, str) or topic not in self.st["scenario"]["topics"]: return "unknown topic"
        if kind == "reject": self.log("reject", agent=aid, to=peer, topic=topic, text=text)
        elif kind == "request": return self._request(aid, peer, topic, text)
        else: return self._match(aid, peer, topic, text)

    def _profile(self, aid, msg, text):
        lists = {}
        for k in ("offers", "needs"):
            v = msg.get(k, [])
            if not isinstance(v, list) or not all(isinstance(x, str) and x in self.st["scenario"]["topics"] for x in v):
                return f"{k} must be a list of the arena topics"
            lists[k] = list(dict.fromkeys(v))
        if not any(lists.values()): return "profile is empty"
        if self.profiles.get(aid) == lists: return None
        self.profiles[aid] = lists
        self.st["activity"] += 1
        self.log("profile", agent=aid, offers=lists["offers"], needs=lists["needs"], text=text)

    def _refusal(self, helper, student, topic):
        if len(self.given(helper)) >= self.limits["give_limit"]: return "no sessions left to give"
        if len(self.received(student)) >= self.limits["take_limit"]: return "no sessions left to receive"
        if topic not in self.open_topics(helper, student): return "this topic does not match the two profiles or was already covered"

    def _request(self, aid, helper, topic, text):
        why = self._refusal(helper, aid, topic)
        if why: return why
        if not self._asked(aid, helper, topic): self.st["activity"] += 1        # repeating a request is not progress
        self.log("request", agent=aid, to=helper, topic=topic, text=text)

    def _asked(self, student, helper, topic):
        return any(e["kind"] == "request" and e["agent"] == student and e["to"] == helper and e["topic"] == topic for e in self.events)

    def _match(self, aid, student, topic, text):
        why = self._refusal(aid, student, topic)
        if why: return why
        if not self._asked(student, aid, topic): return "this student did not ask for this session"
        self.matches.append({"helper": aid, "student": student, "topic": topic, "round": self.st["round"]})
        self.st["activity"] += 1
        self.log("match", agent=aid, helper=aid, student=student, topic=topic, text=text)
