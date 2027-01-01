"""Replay one Crisp history in memory without network calls or sending replies.

Message times are a proxy for arrival times. Network and processing delays,
account checks, model output and delivery failures are deliberately not simulated.
Historical bot messages are excluded so they cannot seed the new bot's memory.
"""

import math

from dialogue import context_summary, decide_turn, duplicate_operator_event, observe_paused_turn, remember_turn
from navigation import record_operator, site_for_url, source_site
from support import REPEAT_SECONDS, is_image, is_operator_reply, payment_context_at, record_handoff
from turns import MULTI_MISS_REPLY, contains_secret, is_repeat, plan_batch, record_reply, skip_model, urgent_request


def _apply(session, content, decision, now):
    """Apply local, AI-disabled delivery policy. Only simulated sends reserve cooldowns."""
    if decision.silent:
        if decision.handoff:
            return decision, "handoff", False
        remember_turn(session, content, decision, now)
        handled = decision.topic in {"确认或致谢", "确认或补充"} and any(c.isalnum() for c in content)
        return decision, "handled" if handled else "pending", False

    paid = payment_context_at(content, now, session.get("lastPaymentAt"))
    if paid is None:
        session.pop("lastPaymentAt", None)
    else:
        session["lastPaymentAt"] = paid

    missed = session.get("lastMissAt")
    recent_miss = missed is not None and 0 <= now - missed < REPEAT_SECONDS
    if decision.content is None:
        if skip_model(content):
            return decision, "pending", False
        if not recent_miss:
            session["lastMissAt"] = now
            return decision, "pending", False
    if recent_miss and (decision.content is None or decision.topic in {"问候", "在线咨询"}):
        decision = MULTI_MISS_REPLY

    session.pop("lastMissAt", None)
    repeat = is_repeat(session, decision, now)
    remember_turn(session, content, decision, now, repeat=repeat)
    if repeat:
        return decision, "handled", True
    record_reply(session, decision, now)
    return decision, "handoff" if decision.handoff else "answered", False


def _history(items):
    rows = []
    sessions = set()
    for index, item in enumerate(items):
        if item.get("session_id") is not None:
            sessions.add(item["session_id"])
            if len(sessions) > 1:
                raise ValueError("Replay requires a single conversation")
        stamp = item.get("timestamp")
        if not isinstance(stamp, int) or isinstance(stamp, bool) or stamp < 0:
            raise ValueError("Replay requires a millisecond timestamp on every event")
        rows.append((stamp, index, item))
    # Ties keep the caller's event order. Indices always refer to the caller's input.
    return sorted(rows)


def replay_session(items, rules, *, delay=2.0, max_wait=6.0, max_count=8, site_url=None):
    """Return per-batch decisions for one conversation. Delays are in seconds.

    Each input item is a Crisp message with timestamp (integer milliseconds),
    from, type and content. An operator message counts as a human intervention
    unless user.nickname identifies the bot. Attachments need only their MIME type.
    site_url or a user event's last_page selects the local navigation snapshot.
    Neither live portal pages nor visitor records are requested during replay.
    Returned rows contain original zero-based indices, decision timestamp (ms),
    outcome (answered, handoff, handled, pending or paused), topic, handoff,
    repeat, reply and the structured summary. No customer text is copied out.
    """
    if not all(math.isfinite(v) and v >= 0 for v in (delay, max_wait)):
        raise ValueError("Replay delays must be finite and nonnegative")
    if not isinstance(max_count, int) or max_count < 1:
        raise ValueError("Batch size must be a positive integer")
    delay_ms, wait_ms = round(delay * 1000), round(max_wait * 1000)
    session, seen, operator_events = {}, {}, {}
    results, pending = [], []
    deadline = None

    def flush(stamp, *, hold=False, redact=False):
        if not pending:
            return
        now = stamp / 1000
        parts = [row[2]["content"] for row in pending]
        site = source_site(*(row[2] for row in reversed(pending))) or site_for_url(site_url)
        plan = plan_batch(parts, session, rules, now, redact=redact or any(row[3] for row in pending), site=site)
        decision = plan.decision
        content = plan.content(parts)
        if hold or session.get("manualUntil", 0) > now:
            if not hold:
                observe_paused_turn(session, content)
            outcome, repeat = "paused", False
        else:
            plan.apply_boundary(session, parts, now)
            decision, outcome, repeat = _apply(session, content, decision, now)
        handoff = outcome == "handoff"
        summary = context_summary(session, now, handoff_text=content if handoff and not decision.silent else None)
        results.append({
            "indices": [row[1] for row in pending], "timestamp": stamp,
            "outcome": outcome, "topic": decision.topic, "handoff": handoff,
            "repeat": repeat, "reply": decision.content if outcome in {"answered", "handoff"} else None,
            "summary": summary,
        })
        if handoff:
            record_handoff(session, None, now, decision=decision)
        pending.clear()

    for stamp, index, item in _history(items):
        if pending and stamp >= deadline:
            flush(deadline)
        now = stamp / 1000
        source, kind = item.get("from"), item.get("type")
        if is_operator_reply(item):
            if duplicate_operator_event(operator_events, item):
                continue
            record_operator(session, item.get("content") if kind == "text" else None, now)
            # The operator updates the topic before the released batch can run.
            flush(stamp, hold=True)
            continue
        if source != "user":
            continue
        if item.get("fingerprint") is not None:
            key = stamp, item["fingerprint"]
            if key in seen:
                continue
            seen[key] = True
            if len(seen) > 64:
                del seen[next(iter(seen))]
        if kind != "text" or not isinstance(item.get("content"), str):
            flush(stamp)
            image = is_image(item)
            if image:
                session["lastImageAt"] = now
            results.append({
                "indices": [index], "timestamp": stamp, "outcome": "pending",
                "topic": "图片" if image else "附件", "handoff": False, "repeat": False,
                "reply": None, "summary": context_summary(session, now),
            })
            continue
        paused = session.get("manualUntil", 0) > now
        decision = decide_turn(item["content"], session, rules, now)
        urgent = urgent_request(decision)
        split_secret = (decision.topic == "人工" and bool(pending)
                        and contains_secret([row[2]["content"] for row in pending] + [item["content"]]))
        if urgent or paused:
            flush(stamp, hold=True, redact=split_secret)
        pending.append((stamp, index, item, decision.topic == "敏感资料" or split_secret))
        deadline = min(stamp + delay_ms, pending[0][0] + wait_ms)
        if urgent or paused or len(pending) >= max_count or deadline <= stamp:
            flush(stamp)
    if pending:
        flush(deadline)
    return results
