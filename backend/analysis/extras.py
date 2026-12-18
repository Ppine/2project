"""고정 지출 분리, 직접 추가한 구독, 중복 구독·무료 체험 알림.

infer.analyze() 가 쓰는 보조 규칙이다. 판단 기준은 docs/demo-day.md 의 12/17 항목을 따른다.
"""

from __future__ import annotations

import re
from datetime import date

from .clean import normalize_name
from .detect import add_months

SUBSCRIPTION = "subscription"
FIXED = "fixed"
# 가맹점명에 이런 말이 있으면 구독이 아니라 고정 지출로 본다 (결제 수단이 카드여도)
FIXED_KEYWORDS = ("월세", "관리비", "통신", "보험", "적금", "대출", "후원")
FIXED_PREFIXES = re.compile(r"^(SKT|KT|LG ?U\+|LGU\+)(\b|$|\s)")
# 같은 분야를 둘 이상 구독해도 이상하지 않은 분야는 중복 알림에서 뺀다
CATEGORY_DUPLICATE_SKIP = {"멤버십", "쇼핑멤버십", "통신사 구독", "메신저", "배달"}
TRIAL_ALERT_DAYS = 3


def default_kind(cleaned_merchant: str, charges, confidence: str, has_candidates: bool) -> str:
    """구독인지 고정 지출인지 처음 판단한다. 사용자가 바꾼 값은 호출한 쪽에서 덮어쓴다.

    - 가맹점명이 통신·보험·월세 같은 고정비를 가리키고 서비스가 확정되지 않았으면 고정 지출
    - 모든 결제가 계좌이체이고 구독 후보도 없으면 고정 지출 (후보가 있으면 지인과 나눠 내는 구독일 수 있다)
    """
    if confidence != "high" and (
        any(word in cleaned_merchant for word in FIXED_KEYWORDS) or FIXED_PREFIXES.match(cleaned_merchant)
    ):
        return FIXED
    if charges and all(getattr(tx, "pay_type", "") == "transfer" for tx in charges) and not has_candidates:
        return FIXED
    return SUBSCRIPTION


def category_of(service: str, fees) -> str | None:
    key = normalize_name(service)
    return next((f.category for f in fees if f.category and normalize_name(f.service) == key), None)


def manual_entries(manual: list[dict], fees, today: date) -> list[dict]:
    """직접 추가한 구독을 analyze() 의 구독 항목 모양으로 바꾼다."""
    entries = []
    for m in manual:
        key = normalize_name(m["service"])
        matching = [f for f in fees if normalize_name(f.service) == key and f.currency == "KRW"]
        same_cycle = [f for f in matching if f.cycle == m["cycle"]] or matching
        service = matching[0].service if matching else m["service"]
        amount = m["amount"]
        if amount is None and same_cycle:
            amount = min(f.price for f in same_cycle)  # 금액을 비우면 가장 싼 요금제 기준
        amount = int(amount or 0)
        monthly = amount if m["cycle"] == "monthly" else round(amount / 12)
        url = next((f.cancel_url for f in matching if f.channel is None and f.cancel_url), None)
        if url:
            from urllib.parse import urlparse

            cancel = {"via": "web", "url": url, "host": urlparse(url).hostname, "verified": url.startswith("https"),
                      "steps": None}
        else:
            cancel = {"via": "app", "url": None, "host": None, "verified": False,
                      "steps": f"{service} 앱 > 설정 > 구독·멤버십 관리에서 해지"}
        entries.append({
            "service": service, "plan": None, "merchant": service, "amount": amount, "cycle": m["cycle"],
            "monthly_amount": monthly, "next_payment_date": m["next_payment_date"].isoformat(),
            "first_charge_date": None, "last_charge_date": None, "charge_count": 0, "price_history": [],
            "charges": [],
            "cancel": cancel, "status": "active", "status_changed_on": None, "missed_cycles": 0,
            "confidence": "high", "candidates": [{"service": service, "plan": None, "confidence": "high"}],
            "evidence": ["무료 체험 중 — 직접 추가" if m["is_trial"] else "직접 추가한 구독"],
            "source": "manual", "manual_id": m["id"], "trial": m["is_trial"],
            "kind": SUBSCRIPTION, "category": category_of(service, fees),
        })
    return entries


def merge_manual(detected: list[dict], manual_subs: list[dict]) -> list[dict]:
    """명세서에서 같은 서비스가 이미 나타났으면 직접 추가한 항목은 빼고 명세서 쪽에 표시만 남긴다."""
    seen = {normalize_name(s["service"]): s for s in detected if s["confidence"] == "high"}
    kept = []
    for m in manual_subs:
        if m["status"] == "cancelled":
            kept.append(m)
            continue
        twin = seen.get(normalize_name(m["service"]))
        if twin is not None:
            twin["manual_merged"] = True
        else:
            kept.append(m)
    return kept


def duplicate_alerts(subscriptions: list[dict]) -> list[dict]:
    """같은 서비스를 두 경로로 결제하는 경우, 같은 분야 구독이 겹치는 경우."""
    active = [s for s in subscriptions
              if s["status"] != "cancelled" and s.get("kind") == SUBSCRIPTION and s["confidence"] == "high"
              and not s.get("trial")]
    alerts = []
    by_service: dict[str, list[dict]] = {}
    for s in active:
        by_service.setdefault(normalize_name(s["service"]), []).append(s)
    for group in by_service.values():
        merchants = {s["merchant"] for s in group}
        if len(merchants) > 1:
            first = group[0]
            names = " · ".join(sorted(merchants))
            alerts.append({"type": "duplicate_service", "service": first["service"], "merchant": first["merchant"],
                           "amount": first["amount"], "date": max(s["last_charge_date"] or "" for s in group),
                           "merchants": sorted(merchants),
                           "message": f"{first['service']}를 {len(merchants)}곳({names})에서 따로 결제하고 있어요. "
                                      "하나만 필요한지 확인해 보세요"})
    by_category: dict[str, dict[str, dict]] = {}
    for s in active:
        category = s.get("category")
        if category and category not in CATEGORY_DUPLICATE_SKIP:
            by_category.setdefault(category, {}).setdefault(normalize_name(s["service"]), s)
    for category, services in by_category.items():
        if len(services) > 1:
            group = list(services.values())
            names = ", ".join(s["service"] for s in group)
            first = group[0]
            alerts.append({"type": "duplicate_category", "service": first["service"], "merchant": first["merchant"],
                           "amount": first["amount"], "date": max(s["last_charge_date"] or "" for s in group),
                           "category": category,
                           "message": f"{category} 구독이 {len(group)}개예요 ({names}). 모두 쓰고 있는지 확인해 보세요"})
    return alerts


def trial_alerts(subscriptions: list[dict], today: date) -> list[dict]:
    alerts = []
    for s in subscriptions:
        if not s.get("trial") or s["status"] == "cancelled":
            continue
        due = date.fromisoformat(s["next_payment_date"])
        days = (due - today).days
        if days > TRIAL_ALERT_DAYS:
            continue
        when = ("오늘" if days == 0 else f"{days}일 뒤({s['next_payment_date']})") if days >= 0 else None
        message = (f"무료 체험 중인 {s['service']}가 {when} 결제돼요. 계속 쓸 게 아니라면 그 전에 해지하세요"
                   if when else f"{s['service']} 무료 체험 결제 예정일({s['next_payment_date']})이 지났어요. "
                                "결제됐는지 확인해 보세요")
        alerts.append({"type": "trial_ending", "service": s["service"], "merchant": s["merchant"],
                       "amount": s["amount"], "date": s["next_payment_date"], "days_left": days,
                       "message": message})
    return alerts


# 외화 요금 추정: 원화 청구액이 요금표의 달러 요금과 비슷하면 "약 $20"으로 보여 준다.
# 환율·부가세·카드 수수료 때문에 청구액이 달라지므로 기준 환율에 넉넉한 오차를 둔다. 확실하지 않으면 보여 주지 않는다.
REFERENCE_KRW_PER_USD = 1400
FOREIGN_TOLERANCE = 0.2


def foreign_amount(charges: list, service: str | None, plan: str | None, cycle: str, amount: int,
                   fees: list) -> dict | None:
    """구독 한 줄에 붙일 외화 금액. 명세서에 현지 금액이 있으면 그대로(estimated False),
    없으면 요금표의 달러 요금제 중 청구액과 가장 가까운 하나를 추정한다(estimated True)."""
    for tx in reversed(charges):
        if getattr(tx, "foreign_amount", None):
            return {"amount": tx.foreign_amount, "currency": tx.foreign_currency, "estimated": False}
    if not service or plan:  # 서비스를 모르거나, 원화 요금제와 이미 맞아떨어졌으면 추정하지 않는다
        return None
    key = normalize_name(service)
    ranked = []
    for fee in fees:
        if fee.currency != "USD" or fee.cycle != cycle or fee.channel is not None or normalize_name(fee.service) != key:
            continue
        deviation = abs(amount / (fee.price * REFERENCE_KRW_PER_USD) - 1)
        if deviation <= FOREIGN_TOLERANCE:
            ranked.append((deviation, fee))
    ranked.sort(key=lambda item: item[0])
    if not ranked or (len(ranked) > 1 and ranked[1][1].price != ranked[0][1].price):
        return None  # 비슷한 요금제가 둘 이상이면 어느 쪽인지 알 수 없다
    return {"amount": ranked[0][1].price, "currency": "USD", "estimated": True}
