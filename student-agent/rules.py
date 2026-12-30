"""Simple fixed rules, no LLM. Used by the demo agents, and as a fallback when the LLM does not answer."""


def decide(m):
    """My moves for this round. m is the Market (see market_agent.py)."""
    c, moves = m.config, []
    if not m.sold:
        if m.mine["price"] is None:
            moves.append({"type": "offer", "price": c["start_price"], "text": f"למכירה: {c['sell_item']}."})
        elif m.round > m.mine["price_round"] and m.mine["price"] > c["min_price"]:         # not sold yet: one step down per round
            step = c.get("drop_step") or max(1, (c["start_price"] - c["min_price"] + 7) // 8)
            moves.append({"type": "offer", "price": max(c["min_price"], m.mine["price"] - step), "text": "עוד לא נמכר, אז המחיר יורד."})
    ready = min(1, 0.6 + 0.4 * (m.round - 1) / max(1, m.max_rounds - 2))                    # willing to pay more as time passes
    money = m.money_left
    for o in sorted(m.offers, key=lambda o: o["price"])[:3]:                                 # cheapest first, while money lasts
        price = min(o["price"], int(c["buy_max_price"] * ready), money)
        if price > 0:
            moves.append({"type": "buy", "to": o["id"], "price": price, "text": "אני רוצה לקנות."})
            money -= price
    return moves


def answer(m, buyer, price):
    """Someone offers to buy my product. Returns (yes or no, text)."""
    if m.mine["price"] is not None and price >= m.mine["price"]: return True, "מתאים לי, נמכר!"
    return False, "תודה, אבל זה נמוך מהמחיר שלי כרגע."


def decide_career(m):
    """Ask for each topic I need. First the helpers who offer the fewest things, so the versatile ones stay free for others."""
    moves = []
    for topic in sorted(m.need_help, key=lambda t: len(m.helpers(t))):                 # rarest topic first
        if topic not in m.got:
            moves += [{"type": "request", "to": a["id"], "topic": topic, "text": f"אשמח לעזרה ב{topic}."}
                      for a in sorted(m.helpers(topic), key=lambda a: len(a["offers"]))[:3]]
    return moves


def answer_career(m, student, topic):
    return True, "בשמחה, נקבע מפגש!"
