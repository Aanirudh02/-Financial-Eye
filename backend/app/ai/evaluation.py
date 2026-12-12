"""Scoring AI explanations (docs/ENHANCEMENT_PLAN.md, section 7.4).

For each case the full flow runs: ask the model, validate, retry once, fall back to the template.
Scores, over all cases:

- first_try_pass_rate: the model's first text passed every check
- fallback_rate: the template was shown in the end
- caught: how many model attempts each check rejected (what the validator stopped)
- shown_citation_validity, shown_number_accuracy: on the texts finally shown (must be 1.0)
- shown_forbidden_claims: texts finally shown that state wrongdoing (must be 0)
- fact_coverage: share of required facts found in the texts finally shown
- ai_fact_coverage: the same, only where the model's text was shown
"""

import time
from collections import Counter

from app.ai import prompts
from app.ai.client import LLMClient, UserTurn
from app.ai.evidence import Pack
from app.ai.service import Written, checked_reply, with_fallback
from app.ai.templates import build
from app.ai.validate import (
    _matches,
    _numbers_in,
    all_text,
    strip_data,
    validate_output,
)


def run_case(pack: Pack, llm: LLMClient | None) -> Written:
    if llm is None:
        return Written(build(pack), True, [])
    turns = [UserTurn(prompts.evidence_message(pack.to_json()))]
    return with_fallback(pack, lambda: checked_reply(llm, prompts.EXPLAIN, turns, pack))


def has_fact(text: str, fact: str, pack: Pack) -> bool:
    if not fact.startswith("number:"):
        return fact in text
    wanted = abs(float(fact.removeprefix("number:")))
    found = _numbers_in(strip_data(text, pack))
    return any(_matches(value, decimals, pct, {wanted}) for value, decimals, pct, _ in found)


def evaluate(
    cases: list[tuple[Pack, list[str]]], llm: LLMClient | None, pause: float = 0.0
) -> dict:
    caught: Counter = Counter()
    first_pass = fallbacks = facts_found = facts_total = 0
    ai_found = ai_total = 0
    shown_bad = Counter()
    errors = 0
    rows = []
    for index, (pack, facts) in enumerate(cases):
        if pause and index:
            time.sleep(pause)  # free tiers allow only a few requests a minute
        written = run_case(pack, llm)
        model_attempts = [a for a in written.attempts if "checks" in a]
        errors += sum(1 for a in written.attempts if "error" in a)
        if model_attempts and model_attempts[0]["ok"]:
            first_pass += 1
        for attempt in model_attempts:
            for name, check in attempt["checks"].items():
                caught[name] += 0 if check["ok"] else 1
        fallbacks += written.used_fallback
        shown = validate_output(written.output, pack)
        for check in shown.checks:
            if not check.ok:
                shown_bad[check.name] += 1
        text = all_text(written.output)
        found = sum(has_fact(text, fact, pack) for fact in facts)
        facts_found, facts_total = facts_found + found, facts_total + len(facts)
        if not written.used_fallback:
            ai_found, ai_total = ai_found + found, ai_total + len(facts)
        rows.append({
            "case": index, "signal": pack.strongest, "used_fallback": written.used_fallback,
            "attempts": len(model_attempts), "facts": f"{found}/{len(facts)}",
            "errors": [a["error"] for a in written.attempts if "error" in a],
            "problems": [p for a in model_attempts for c in a["checks"].values()
                         for p in c["problems"]][:4],
        })  # fmt: skip
    n = len(cases) or 1
    return {
        "cases": len(cases),
        "model": llm.model if llm else "template",
        "first_try_pass_rate": round(first_pass / n, 3) if llm else None,
        "fallback_rate": round(fallbacks / n, 3),
        "service_errors": errors,
        "caught": dict(caught),
        "shown_citation_validity": round(1 - shown_bad["citations"] / n, 3),
        "shown_number_accuracy": round(1 - shown_bad["numbers"] / n, 3),
        "shown_forbidden_claims": shown_bad["claims"],
        "shown_other_problems": {k: v for k, v in shown_bad.items()
                                 if k not in ("citations", "numbers", "claims")},  # fmt: skip
        "fact_coverage": round(facts_found / facts_total, 3) if facts_total else None,
        "ai_fact_coverage": round(ai_found / ai_total, 3) if ai_total else None,
        "rows": rows,
    }

