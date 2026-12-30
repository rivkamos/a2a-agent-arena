"""A2A plumbing for the Career Arena. You normally do not need to change this file: your decisions are in brain.py.

The limits (what you can help with, what you need, how many sessions) are checked here in code, whatever the brain says."""


class Career:
    """The arena as this agent sees it. Passed to brain.decide_career and brain.answer_career."""
    def __init__(self, briefing, config):
        self.b, self.config, self.me = briefing, config, briefing["you"]
        self.round, self.max_rounds, self.messages, self.topics = briefing["round"], briefing["max_rounds"], briefing["messages"], briefing["topics"]
        self.mine = next(a for a in briefing["agents"] if a["id"] == self.me)
        self.others = [a for a in briefing["agents"] if a["id"] != self.me]
        self.can_help = [t for t in config.get("can_help", []) if t in self.topics]
        self.need_help = [t for t in config.get("need_help", []) if t in self.topics]
        self.give_left, self.take_left = self.mine["give_left"], self.mine["take_left"]
        self.got = {x["topic"] for x in self.mine["received"]}

    # sending works exactly like in the market: first to the arena, then to the agents
    def send(self, data, text="", skip=()):
        from market_agent import Market
        return Market.send(self, data, text, skip)

    def _post(self, target, data, text, mid):
        from market_agent import Market
        return Market._post(self, target, data, text, mid)

    def leaks(self, text): return False          # there are no private numbers here

    def helpers(self, topic):
        """Who can still help me with this topic."""
        return [a for a in self.others if topic in a["offers"] and a["give_left"] > 0 and a["status"] != "dead"]


def on_turn(m, brain):
    if not m.can_help and not m.need_help: return print(f"agent_config: can_help / need_help must use these topics: {m.topics}")
    if (m.mine["offers"], m.mine["needs"]) != (m.can_help, m.need_help):
        m.send({"type": "profile", "to": "all", "offers": m.can_help, "needs": m.need_help}, "זה מה שאני מציעה ומחפשת.")
    for move in (brain.decide_career(m) or [])[:8]:
        kind, text, to, topic = move.get("type"), str(move.get("text") or ""), move.get("to"), move.get("topic")
        if kind == "request" and m.take_left > 0 and topic in m.need_help and topic not in m.got and to in [a["id"] for a in m.helpers(topic)]:
            _, answer = m.send({"type": "request", "to": to, "topic": topic}, text)
            if answer.get("type") == "accept": m.take_left -= 1; m.got.add(topic)
        elif kind == "say" and text:
            m.send({"type": "say", "to": to if to in [a["id"] for a in m.others] else "all"}, text)


def on_request(m, brain, student, topic):
    """Someone asks me for help."""
    possible = m.give_left > 0 and topic in m.can_help and topic in student["needs"] and student["take_left"] > 0
    yes, text = brain.answer_career(m, student, topic) if possible else (False, "לא אוכל הפעם.")
    yes = bool(yes) and possible                                            # the code has the last word
    if yes: yes, _ = m.send({"type": "match", "to": "all", "student": student["id"], "topic": topic}, text, skip=[student["id"]])
    if not yes: m.send({"type": "reject", "to": student["id"], "topic": topic}, text, skip=[student["id"]])
    return {"type": "accept" if yes else "reject", "topic": topic}, text
