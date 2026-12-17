"""12/17 기능: 고정 지출 분리, 중복 구독 알림, 직접 추가한 구독·무료 체험 알림."""

from datetime import date

import pytest

from analysis.infer import Fee, analyze
from analysis.parsers import Transaction

TODAY = date(2026, 12, 16)


@pytest.fixture
def fees():
    return [
        Fee("YouTube Premium", "Premium", 14900, "KRW", "monthly", cancel_url="https://www.youtube.com/paid_memberships",
            route="web", category="OTT"),
        Fee("Netflix", "스탠다드", 13500, "KRW", "monthly", cancel_url="https://www.netflix.com/account/membership/cancel",
            route="web", category="OTT"),
        Fee("Spotify", "Premium", 11990, "KRW", "monthly", route="web", category="음악"),
        Fee("Apple Music", "개인", 11000, "KRW", "monthly", route="web", category="음악"),
        Fee("Claude", "Pro 월 결제", 20, "USD", "monthly", route="web", category="AI"),
        Fee("Claude", "Max 5x", 100, "USD", "monthly", route="web", category="AI"),
        Fee("Claude", "Pro 월 결제(iOS 앱)", 33000, "KRW", "monthly", route="app_store", category="AI"),
    ]


def _monthly(merchant, amount, pay_type="", months=range(5, 9)):
    return [Transaction(date(2026, m, 5), merchant, amount, pay_type=pay_type) for m in months]


def _by_merchant(result):
    return {s["merchant"]: s for s in result["subscriptions"]}


def test_transfer_without_candidates_is_fixed_and_not_in_total(fees):
    txs = _monthly("월세 이체", 450000, "transfer") + _monthly("NETFLIX.COM", 13500, "card")
    result = analyze(txs, fees, today=TODAY)
    subs = _by_merchant(result)
    assert subs["월세 이체"]["kind"] == "fixed"
    assert subs["NETFLIX.COM"]["kind"] == "subscription"
    assert result["monthly_total"] == 13500
    assert result["fixed_total"] == 450000
    assert subs["월세 이체"]["share"] is None
    assert not [a for a in result["alerts"] if a["type"] == "needs_review" and a["merchant"] == "월세 이체"]


def test_card_telecom_is_fixed_by_keyword(fees):
    result = analyze(_monthly("SKT 통신요금", 49000, "card"), fees, today=TODAY)
    assert result["subscriptions"][0]["kind"] == "fixed"


def test_user_can_move_row_between_kinds(fees):
    txs = _monthly("월세 이체", 450000, "transfer")
    result = analyze(txs, fees, kinds={"월세 이체": "subscription"}, today=TODAY)
    assert result["subscriptions"][0]["kind"] == "subscription"
    result = analyze(_monthly("NETFLIX.COM", 13500, "card"), fees, kinds={"NETFLIX.COM": "fixed"}, today=TODAY)
    assert result["monthly_total"] == 0 and result["fixed_total"] == 13500


def test_same_service_two_routes_alerts(fees):
    txs = _monthly("GOOGLE*YOUTUBE", 14900) + _monthly("APPLE.COM/BILL", 14900)
    # 두 경로 모두 YouTube 로 확정되도록 사용자가 확인한 매핑을 준다
    aliases = {"GOOGLE*YOUTUBE": "YouTube Premium", "APPLE.COM/BILL": "YouTube Premium"}
    alerts = analyze(txs, fees, aliases, today=TODAY)["alerts"]
    dup = [a for a in alerts if a["type"] == "duplicate_service"]
    assert len(dup) == 1 and dup[0]["service"] == "YouTube Premium"


def test_same_category_alerts_but_other_categories_do_not(fees):
    txs = _monthly("PAYPAL *SPOTIFY", 11990) + _monthly("APPLE MUSIC", 11000) + _monthly("NETFLIX.COM", 13500)
    alerts = analyze(txs, fees, today=TODAY)["alerts"]
    dup = [a for a in alerts if a["type"] == "duplicate_category"]
    assert [a["category"] for a in dup] == ["음악"]  # OTT 는 Netflix 하나뿐이라 알리지 않는다


def test_trial_alert_window_and_not_in_total(fees):
    manual = [{"id": 1, "service": "netflix", "amount": None, "cycle": "monthly",
               "next_payment_date": date(2026, 12, 18), "is_trial": True}]
    result = analyze([], fees, manual=manual, today=TODAY)
    (sub,) = result["subscriptions"]
    assert sub["service"] == "Netflix" and sub["amount"] == 13500  # 표에서 이름·금액을 채운다
    assert sub["cancel"]["url"].startswith("https://www.netflix.com")
    assert result["monthly_total"] == 0  # 아직 내지 않는 무료 체험
    (alert,) = [a for a in result["alerts"] if a["type"] == "trial_ending"]
    assert alert["days_left"] == 2

    far = [{**manual[0], "next_payment_date": date(2026, 12, 25)}]
    assert not [a for a in analyze([], fees, manual=far, today=TODAY)["alerts"] if a["type"] == "trial_ending"]
    past = [{**manual[0], "next_payment_date": date(2026, 12, 10)}]
    assert [a for a in analyze([], fees, manual=past, today=TODAY)["alerts"] if a["type"] == "trial_ending"]


def test_manual_merges_with_detected_subscription(fees):
    manual = [{"id": 1, "service": "Netflix", "amount": 13500, "cycle": "monthly",
               "next_payment_date": date(2026, 12, 20), "is_trial": False}]
    result = analyze(_monthly("NETFLIX.COM", 13500), fees, manual=manual, today=TODAY)
    assert len(result["subscriptions"]) == 1
    assert result["subscriptions"][0]["manual_merged"] is True


def _usd_monthly(merchant, amount, foreign=None):
    return [Transaction(date(2026, m, 5), merchant, amount, "", "card",
                        foreign_amount=foreign, foreign_currency="USD" if foreign else "")
            for m in (7, 8, 9, 10)]


def test_foreign_amount_from_statement_is_shown_as_is(fees):
    from analysis.extras import foreign_amount

    txs = _usd_monthly("ANTHROPIC", 28650, foreign=20.0)
    assert foreign_amount(txs, None, None, "monthly", 28650, fees) == {"amount": 20.0, "currency": "USD", "estimated": False}


def test_foreign_amount_estimated_from_usd_fee_table(fees):
    from analysis.extras import foreign_amount

    # 20달러 요금(Claude Pro)에 부가세·환율이 더해진 청구액
    assert foreign_amount([], "Claude", None, "monthly", 30800, fees) == {"amount": 20, "currency": "USD", "estimated": True}
    # 달러 요금제와 거리가 먼 금액, 달러 요금이 없는 서비스, 원화 요금제와 맞은 경우에는 추정하지 않는다
    assert foreign_amount([], "Claude", None, "monthly", 60000, fees) is None
    assert foreign_amount([], "Netflix", None, "monthly", 30800, fees) is None
    assert foreign_amount([], "Claude", "Pro 월 결제(iOS 앱)", "monthly", 33000, fees) is None


def test_analyze_adds_foreign_field(fees):
    result = analyze(_usd_monthly("ANTHROPIC", 28650, foreign=20.0), fees, today=TODAY)
    assert result["subscriptions"][0]["foreign"] == {"amount": 20.0, "currency": "USD", "estimated": False}
    assert analyze(_monthly("NETFLIX.COM", 13500, "card"), fees, today=TODAY)["subscriptions"][0]["foreign"] is None
