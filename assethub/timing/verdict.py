"""条件の結果だけから、買い時の区分を決める（006-SPEC-10、006-SPEC-11）。"""

from dataclasses import dataclass

from assethub.timing.conditions import MET, Conditions, Finding

BUY = "買い時"
WAIT = "待つ"
AVOID = "見送り"
UNDECIDABLE = "判定できない"


@dataclass(frozen=True)
class Verdict:
    kind: str
    # 区分の理由にした条件。
    reasons: tuple[Finding, ...]
    note: str


def decide(x_conditions: Conditions) -> Verdict:
    """上から順に見て、最初に当たった区分にする。"""
    p_avoided = pickMet(x_conditions.avoid)
    if p_avoided:
        return Verdict(AVOID, p_avoided, "見送りの条件に当てはまる")
    p_unknown = pickUnknown(x_conditions.avoid)
    if p_unknown:
        return Verdict(UNDECIDABLE, p_unknown, "見送りの条件を確かめられない")
    p_crash = x_conditions.crash
    if p_crash.status == MET:
        return Verdict(WAIT, (p_crash,), "急落から日がたっていない")
    if not p_crash.isKnown:
        return Verdict(UNDECIDABLE, (p_crash,), "急落かどうかを確かめられない")
    p_supply = pickMet(x_conditions.supply)
    p_entry = pickMet(x_conditions.entry)
    if len(pickUnknown(x_conditions.supply)) == len(x_conditions.supply):
        return Verdict(WAIT, x_conditions.supply, "需給を確かめられない")
    if p_supply and p_entry:
        return Verdict(BUY, p_supply + p_entry, "需給と買い場の条件がそろっている")
    # そろっていない側の条件を、全部出す。
    p_lacking = ()
    if not p_supply:
        p_lacking += x_conditions.supply
    if not p_entry:
        p_lacking += x_conditions.entry
    p_note = "足りない条件がある"
    if pickUnknown(p_lacking):
        p_note += "（確かめられない条件を含む）"
    return Verdict(WAIT, p_lacking, p_note)


def pickMet(x_findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    return tuple(each for each in x_findings if each.status == MET)


def pickUnknown(x_findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    return tuple(each for each in x_findings if not each.isKnown)
