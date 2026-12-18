import csv
from datetime import date, timedelta

import pytest

from analysis.clean import describe_merchant
from analysis.detect import add_months, detect_subscriptions
from analysis.infer import Fee, analyze, explain_charge, load_fees
from analysis.parsers import Transaction, UnsupportedFormat, parse_statement

from .conftest import LABELS_CSV


def _labels():
    with open(LABELS_CSV, encoding="utf-8") as f:
        return {row["승인번호"]: row for row in csv.DictReader(f)}


# --- 파서 ---


def test_parser_drops_card_number(demo_transactions):
    assert len(demo_transactions) > 100
    assert all("9410" not in repr(t) for t in demo_transactions)


@pytest.mark.parametrize(
    "filename, data",
    [
        ("sample.pdf", b"%PDF-1.4"),
        ("missing_amount.csv", "이용일자,가맹점명,승인번호\n2026-05-01,GS25,1\n".encode()),
        ("empty.csv", "이용일자,가맹점명,이용금액\n".encode()),
        ("bad_amount.csv", "이용일자,가맹점명,이용금액\n2026-05-01,GS25,abc\n".encode()),
    ],
)
def test_parser_rejects_unsupported(filename, data):
    with pytest.raises(UnsupportedFormat) as e:
        parse_statement(filename, data)
    assert str(e.value) == "지원하지 않는 명세서 형식입니다"


def test_parser_reads_cp949():
    data = "이용일자,가맹점명,이용금액\n2026.05.01,토스페이먼츠,\"14,900원\"\n".encode("cp949")
    assert parse_statement("a.csv", data) == [Transaction(date(2026, 5, 1), "토스페이먼츠", 14900)]


def test_parser_reads_card_file_with_preamble_and_summary_row():
    # 현대카드 이용내역 형태: 제목·안내 줄 → 머리글 → 거래 → 합계 줄. 카드번호 열은 읽지 않는다
    lines = [
        "가상카드 이용내역,,,,",
        ",,,,",
        "이용 내역,,,,",
        "이용일,카드번호,가맹점명,승인금액,이용금액",
        "2026.01.02,1234-****-****-5678,가상마트,\"12,000\",\"12,000\"",
        "2026.01.05,1234-****-****-5678,가상마트,\"-12,000\",\"-12,000\"",
        "합 계,,,\"0\",\"0\"",
        ",,,,",
    ]
    result = parse_statement("card.CSV", "\n".join(lines).encode("cp949"))
    assert result == [
        Transaction(date(2026, 1, 2), "가상마트", 12000),
        Transaction(date(2026, 1, 5), "가상마트", -12000),
    ]


# --- 해외(외화) 결제: 환율로 금액이 매달 달라진다 ---


def _fx_monthly(merchant, amounts, first=date(2026, 6, 15), gaps=None):
    day, txs = first, []
    for i, amount in enumerate(amounts):
        txs.append(Transaction(day, merchant, amount))
        day += timedelta(days=(gaps or [30] * len(amounts))[i])
    return txs


def test_foreign_monthly_with_changing_amounts_is_one_subscription():
    # 가상의 해외 서비스: 환율로 금액이 ±7% 안에서 흔들리고 승인일이 24~36일 간격으로 밀린다
    txs = _fx_monthly("FAKEAI* PLUS SUB", [31000, 33000, 29800, 31900, 30500, 32100], gaps=[24, 36, 31, 30, 31, 30])
    found = detect_subscriptions(txs)
    assert len(found) == 1
    assert found[0].cycle == "monthly" and found[0].variable_amount and len(found[0].charges) == 6
    assert len(found[0].price_history) == 1  # 환율 변동은 요금 변경이 아니다


def test_foreign_changing_amounts_make_no_price_change_alert(fees):
    txs = _fx_monthly("FAKEAI* PLUS SUB", [31000, 33000, 29800, 31900, 30500, 32100])
    result = analyze(txs, fees)
    assert len(result["subscriptions"]) == 1
    assert not [a for a in result["alerts"] if a["type"] == "price_change"]


def test_changing_amounts_without_foreign_signal_are_not_a_subscription():
    # 한글 가맹점은 금액이 달라지면 구독이 아니다 (편의점·식당처럼 우연히 한 달 간격이 되는 소비)
    assert detect_subscriptions(_fx_monthly("가상식당", [31000, 33000, 29800, 31900, 30500, 32100])) == []


def test_foreign_amounts_beyond_ten_percent_are_not_grouped():
    assert detect_subscriptions(_fx_monthly("FAKESHOP* ORDER", [10000, 15000, 22000, 9000, 30000])) == []


def test_foreign_needs_three_charges():
    assert detect_subscriptions(_fx_monthly("FAKEAI* PLUS SUB", [31000, 32000])) == []


def test_exact_amount_foreign_subscription_unchanged():
    found = detect_subscriptions(_fx_monthly("FAKEAI* PLUS SUB", [14900] * 4, gaps=[30, 31, 30, 31]))
    assert len(found) == 1 and not found[0].variable_amount


# --- 가맹점 정제 ---


@pytest.mark.parametrize(
    "raw, intermediary, channel, hint",
    [
        ("토스페이먼츠(주)", "토스페이먼츠", "pg", None),
        ("PAYPAL *SPOTIFY", "PayPal", "pg", "SPOTIFY"),
        ("APPLE.COM/BILL", "APPLE.COM/BILL", "apple", None),
        ("GOOGLE*SPEAK", "GOOGLE", "google", "SPEAK"),
        ("NETFLIX.COM", None, None, None),
        ("피클플러스", "피클플러스", "share", None),
        ("이체 김OO", None, None, None),
    ],
)
def test_describe_merchant(raw, intermediary, channel, hint):
    info = describe_merchant(raw)
    assert (info.intermediary, info.channel, info.hint) == (intermediary, channel, hint)


# --- 반복 결제 탐지 (정답 라벨 기준) ---


def test_detects_exactly_labeled_subscriptions(demo_transactions):
    labels = _labels()
    detected = {tx.approval_no for sub in detect_subscriptions(demo_transactions) for tx in sub.charges}
    expected = {no for no, row in labels.items() if row["구독여부"] == "Y"}
    assert detected == expected  # 정밀도·재현율 1.0


def test_subscription_services_match_labels(demo_transactions, fees):
    labels = _labels()
    result = analyze(demo_transactions, fees)
    assert len(result["subscriptions"]) == 8
    for sub in result["subscriptions"]:
        services = {labels[tx]["서비스"] for tx in _approvals(demo_transactions, sub)}
        assert len(services) == 1
        assert services.pop() in [c["service"] for c in sub["candidates"]]


def _approvals(transactions, sub):
    return [t.approval_no for t in transactions if t.merchant == sub["merchant"] and t.amount in
            {h["amount"] for h in sub["price_history"]}]


def test_price_increase_merged_into_one_subscription(demo_transactions, fees):
    netflix = next(s for s in analyze(demo_transactions, fees)["subscriptions"] if s["service"] == "Netflix")
    assert [h["amount"] for h in netflix["price_history"]] == [13500, 17000]
    assert netflix["amount"] == 17000
    assert netflix["charge_count"] == 6
    # 구독료 추이 그래프가 쓰는 실제 결제 내역 (오래된 순)
    assert [c["amount"] for c in netflix["charges"]] == [13500] * 3 + [17000] * 3
    assert netflix["charges"][0]["date"] == "2026-05-03"


def test_monthly_total_and_next_dates(demo_transactions, fees):
    result = analyze(demo_transactions, fees)
    assert result["monthly_total"] == 14900 + 17000 + 11990 + 4400 + 7890 + 9900 + 29000 + 4900
    youtube = next(s for s in result["subscriptions"] if s["service"] == "YouTube Premium")
    assert youtube["next_payment_date"] == "2026-11-15"


def test_add_months_clamps_day():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 12, 15), 1) == date(2027, 1, 15)


# --- 출처 추적 (UAT 시나리오 2) ---


def test_explain_toss_14900_is_youtube_premium(demo_transactions, fees):
    result = explain_charge("토스페이먼츠", 14900, demo_transactions, fees)
    assert result["is_subscription"] is True
    assert result["confidence"] == "high"
    assert [c["service"] for c in result["candidates"]] == ["YouTube Premium"]
    assert any("14,900" in e for e in result["evidence"])
    assert any("매월" in e for e in result["evidence"])


def test_explain_kg_inicis_one_off_is_not_subscription(demo_transactions, fees):
    result = explain_charge("KG이니시스", 23170, demo_transactions, fees)
    assert result["found"] is True
    assert result["is_subscription"] is False
    assert result["confidence"] == "low"
    assert result["candidates"] == []


def test_explain_ambiguous_price_is_medium(demo_transactions, fees):
    result = explain_charge("NICE페이", 9900, demo_transactions, fees)
    assert result["confidence"] == "medium"
    assert {"Disney+", "Canva", "CapCut"} <= {c["service"] for c in result["candidates"]}


def test_explain_unknown_charge(demo_transactions, fees):
    assert explain_charge("없는가맹점", 1000, demo_transactions, fees)["found"] is False


def test_user_alias_wins(demo_transactions, fees):
    result = explain_charge("NICE페이", 9900, demo_transactions, fees, aliases={"NICE페이": "Disney+"})
    assert result["confidence"] == "high"
    assert result["candidates"][0]["service"] == "Disney+"


def test_llm_used_only_when_rules_fail(fees):
    txs = [Transaction(date(2026, m, 5), "KCP 알수없는상점", 7777) for m in (5, 6, 7)]
    calls = []

    def fake_llm(merchant, amount, cycle, dates, fees):
        calls.append(merchant)
        return [{"service": "Mystery", "confidence": "low", "reason": "추정"}]

    result = analyze(txs, fees, llm=fake_llm)
    assert calls == ["KCP 알수없는상점"]
    assert result["subscriptions"][0]["candidates"][0]["service"] == "Mystery"


def test_alias_for_amount_only(demo_transactions, fees):
    aliases = {("NICE페이", 9900): "Disney+", ("NICE페이", 1): "Other"}
    result = explain_charge("NICE페이", 9900, demo_transactions, fees, aliases=aliases)
    assert result["candidates"][0]["service"] == "Disney+"


# --- 해지 안내 ---


def test_cancel_info_by_payment_channel(demo_transactions, fees):
    subs = {s["service"]: s for s in analyze(demo_transactions, fees)["subscriptions"]}
    assert subs["Speak"]["cancel"]["via"] == "google_play"
    assert subs["iCloud+"]["cancel"]["via"] == "app_store"
    assert subs["Netflix"]["cancel"] == {"via": "web", "url": "https://www.netflix.com/account/membership/cancel",
                                         "host": "www.netflix.com", "verified": True, "steps": None}
    assert subs["Speak"]["cancel"]["host"] == "play.google.com"
    assert subs["Speak"]["cancel"]["steps"]


def test_cancel_info_without_web_url_gives_app_steps(fees):
    from analysis.infer import cancel_info

    info = cancel_info("없는서비스", None, fees)
    assert info["via"] == "app" and info["url"] is None
    assert "없는서비스" in info["steps"]


# --- 구독 상태 · 알림 · 비중 ---


def _monthly(merchant, amount, months, day=5, year=2026):
    return [Transaction(date(year, m, day), merchant, amount) for m in months]


def test_demo_subscriptions_are_active_with_share(demo_transactions, fees):
    result = analyze(demo_transactions, fees)
    assert {s["status"] for s in result["subscriptions"]} == {"active"}
    assert sum(s["share"] for s in result["subscriptions"]) == pytest.approx(100, abs=0.5)
    assert result["as_of"] == max(t.date for t in demo_transactions).isoformat()


def test_missed_payment_is_lapsed_not_cancelled(fees):
    # 1~6월 매달 결제, 7월 결제 없음. 기준일 7/20 이면 예상일 7/5 + 7일이 지났다.
    txs = _monthly("NETFLIX.COM", 13500, range(1, 7)) + [Transaction(date(2026, 7, 20), "GS25", 1000)]
    result = analyze(txs, fees)
    netflix = result["subscriptions"][0]
    assert (netflix["status"], netflix["missed_cycles"]) == ("lapsed", 1)
    assert result["monthly_total"] == 13500  # 한 번 빠진 건 잔액 부족일 수도 있어 합계에 남긴다
    assert any(a["type"] == "lapsed" for a in result["alerts"])


def test_long_stopped_subscription_leaves_total(fees):
    # 1~3월 결제 후 끊김. 첫 명세서에 이미 해지한 구독의 기록이 남아 있는 경우.
    txs = _monthly("NETFLIX.COM", 13500, range(1, 4)) + [Transaction(date(2026, 9, 30), "GS25", 1000)]
    result = analyze(txs, fees)
    assert result["subscriptions"][0]["missed_cycles"] >= 2
    assert result["monthly_total"] == 0


def test_user_cancel_survives_old_charges(fees):
    txs = _monthly("NETFLIX.COM", 13500, range(1, 7))
    states = {"NETFLIX.COM": ("cancelled", date(2026, 6, 20))}
    result = analyze(txs, fees, states=states)
    netflix = result["subscriptions"][0]
    assert netflix["status"] == "cancelled"
    assert netflix["share"] is None
    assert result["monthly_total"] == 0
    assert result["alerts"] == []


def test_charge_after_cancel_is_flagged(fees):
    txs = _monthly("NETFLIX.COM", 13500, range(1, 8))
    states = {"NETFLIX.COM": ("cancelled", date(2026, 6, 20))}
    result = analyze(txs, fees, states=states)
    netflix = result["subscriptions"][0]
    assert netflix["status"] == "active" and netflix["recharged_after_cancel"]
    assert result["alerts"][0]["type"] == "recharged_after_cancel"


def test_price_change_alert(demo_transactions, fees):
    alerts = analyze(demo_transactions, fees)["alerts"]
    netflix = next(a for a in alerts if a["type"] == "price_change")
    assert (netflix["service"], netflix["before"], netflix["after"]) == ("Netflix", 13500, 17000)
    assert alerts.index(netflix) < next(i for i, a in enumerate(alerts) if a["type"] == "needs_review")


def test_no_cancel_until_service_confirmed(demo_transactions, fees):
    nice = next(s for s in analyze(demo_transactions, fees)["subscriptions"] if s["merchant"] == "NICE페이")
    assert nice["confidence"] == "medium"
    assert nice["cancel"] is None


def test_subscriptions_sorted_by_next_payment(demo_transactions, fees):
    dates = [s["next_payment_date"] for s in analyze(demo_transactions, fees)["subscriptions"]]
    assert dates == sorted(dates)


# --- 주기 밖 결제 ---


def test_extra_charge_does_not_break_subscription():
    txs = [Transaction(date(2026, m, 26), "NICE페이", 9900) for m in range(5, 11)]
    txs.append(Transaction(date(2026, 10, 29), "NICE페이", 9900))
    [sub] = detect_subscriptions(txs)
    assert sub.cycle == "monthly"
    assert len(sub.charges) == 6
    assert sub.next_date == date(2026, 11, 26)


def test_frequent_same_price_purchases_are_not_subscription():
    """매일 같은 가격의 커피 중 한 달 간격인 두 잔을 구독으로 오인하지 않는다."""
    txs = [Transaction(date(2026, 5, 1) + timedelta(days=d), "스타벅스", 4500) for d in range(45)]
    assert detect_subscriptions(txs) == []


def test_parser_reads_card_and_transfer_mix():
    data = (
        "거래일자,구분,결제수단,내용,금액,메모\n"
        "2026.04.07,카드결제,KB국민 신용 7730,NETFLIX.COM,\"13,500\",\n"
        "2026.04.21,자동이체,신한 입출금 ***-***-118204,SKT 통신요금,\"49,000\",고정비\n"
    ).encode()
    assert parse_statement("mix.csv", data) == [
        Transaction(date(2026, 4, 7), "NETFLIX.COM", 13500, pay_type="card"),
        Transaction(date(2026, 4, 21), "SKT 통신요금", 49000, pay_type="transfer"),
    ]


def test_parser_image_keeps_spending_only():
    calls = []

    def reader(data, mime_type):
        calls.append(mime_type)
        return [
            {"date": "2026-10-15", "merchant": "GOOGLE*YOUTUBE", "amount": 14900},
            {"date": "2026-10-10", "merchant": "아르바이트 급여", "amount": -820000},  # 입금
            {"date": "언젠가", "merchant": "깨진 줄", "amount": 1000},  # 잘못 읽힌 줄은 건너뜀
        ]

    assert parse_statement("capture.PNG", b"img", reader) == [Transaction(date(2026, 10, 15), "GOOGLE*YOUTUBE", 14900)]
    assert calls == ["image/png"]


@pytest.mark.parametrize(
    "reader, reason",
    [
        (None, "GEMINI_API_KEY"),  # 키 없음
        (lambda data, mime: None, "읽지 못했습니다"),  # Gemini 실패
        (lambda data, mime: [], "찾지 못했습니다"),  # 거래 목록이 아닌 이미지
    ],
)
def test_parser_image_failures(reader, reason):
    with pytest.raises(UnsupportedFormat) as e:
        parse_statement("capture.jpg", b"img", reader)
    assert reason in e.value.reason


def test_gemini_inferer_caches_success_only(monkeypatch):
    from types import SimpleNamespace

    from analysis.llm import GeminiInferer

    monkeypatch.setattr(GeminiInferer, "_cache", {})
    replies = [None, '{"candidates": [{"service": "Melon", "confidence": "medium", "reason": "r"}]}']
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        text = replies[len(calls) - 1]
        return SimpleNamespace(status="completed" if text else "failed", output_text=text)

    inferer = GeminiInferer(client=SimpleNamespace(interactions=SimpleNamespace(create=create)), model="m")
    args = ("멜론 정기결제", 10900, "monthly", ["2026-04-16", "2026-05-16"], [])
    assert inferer(*args) == []  # 실패는 캐시하지 않음
    assert inferer(*args)[0]["service"] == "Melon"
    assert inferer(*args)[0]["service"] == "Melon"
    assert len(calls) == 2


# --- 금액 일치는 PG사·앱마켓에서만 확정 근거 ---


def _identify_one(merchant, amount, fees, llm=None):
    (sub,) = analyze(_monthly(merchant, amount, range(1, 5)), fees, llm=llm)["subscriptions"]
    return sub


def test_direct_merchant_not_confirmed_by_price_alone(fees):
    # 헬스장 10,900원은 Wavve 스탠다드와 금액만 같다. 이름이 다르므로 확정하지 않는다.
    sub = _identify_one("에이블짐 정기결제", 10900, fees)
    assert sub["confidence"] == "low"
    assert sub["service"] == "에이블짐 정기결제"
    assert [c["service"] for c in sub["candidates"]] == ["Wavve"]
    assert "가맹점 이름과 맞지 않아" in sub["evidence"][-1]


def test_direct_merchant_asks_llm_before_price_guess(fees):
    def fake_llm(merchant, amount, cycle, dates, fees):
        return [{"service": "Able Gym", "confidence": "medium", "reason": "가맹점명이 헬스장"}]

    sub = _identify_one("에이블짐 정기결제", 10900, fees, llm=fake_llm)
    assert [c["service"] for c in sub["candidates"]] == ["Able Gym"]


def test_pg_merchant_still_uses_price(fees):
    sub = _identify_one("토스페이먼츠", 10900, fees)
    assert (sub["service"], sub["confidence"]) == ("Wavve", "high")


@pytest.mark.parametrize(
    "merchant, amount, service, plan",
    [
        ("디즈니플러스", 13900, "Disney+", "프리미엄"),  # 한글 표기
        ("왓챠", 7900, "WATCHA", "베이직"),
        ("밀리의서재", 11900, "Millie Library", "전자책 월 정기구독 - 웹"),
        ("카카오", 3900, "Kakao Emoticon Plus", "웹 구독"),  # 브랜드가 같은 요금 중에서 금액으로
        ("ADOBE *PHOTOGPHY", 26400, "Adobe", "포토그래피 플랜"),  # 직접 결제는 * 앞도 이름
    ],
)
def test_direct_merchant_confirmed_by_name(fees, merchant, amount, service, plan):
    sub = _identify_one(merchant, amount, fees)
    assert (sub["service"], sub["plan"], sub["confidence"]) == (service, plan, "high")


# --- 결제경로·공유 구독 (구독료 표 확장) ---


def test_route_column_overrides_plan_name_guess():
    # 요금제명에 "iOS" 가 없어도 결제경로 열이 app_store 면 앱마켓 요금이다
    assert Fee("X", "월간", 1000, "KRW", "monthly", route="app_store").channel == "apple"
    assert Fee("X", "월간", 1000, "KRW", "monthly", route="share").channel == "share"
    assert Fee("X", "월간", 1000, "KRW", "monthly", route="telecom").channel is None
    # 열이 비어 있으면 예전처럼 요금제명으로 추측한다
    assert Fee("X", "Android 앱 구독", 1000, "KRW", "monthly").channel == "google"


def test_old_csv_without_new_columns_still_loads(tmp_path):
    path = tmp_path / "fees.csv"
    path.write_text("서비스,요금제,가격,통화,결제주기,비고,해지 관리 URL\nNetflix,프리미엄,17000,KRW,월,,\n",
                    encoding="utf-8-sig")
    (fee,) = load_fees(path)
    assert (fee.route, fee.category, fee.max_members, fee.share_platform) == ("", "", None, "")
    assert fee.channel is None


def test_fee_table_rows_are_consistent(fees):
    routes = {"web", "app_store", "google_play", "share", "telecom"}
    for f in fees:
        assert f.route in routes, f
        assert f.category, f
        assert (f.route == "share") == bool(f.share_platform), f
        assert f.max_members is None or f.max_members >= 2, f


def test_app_store_price_matches_only_app_store_billing(fees):
    # TVING iOS 프리미엄 19,500원 (웹 17,000원 + 앱마켓 수수료)
    sub = _identify_one("APPLE.COM/BILL", 19500, fees)
    assert {c["service"] for c in sub["candidates"]} >= {"TVING", "YouTube Premium"}
    assert all(c["confidence"] == "medium" for c in sub["candidates"])
    # 같은 금액도 PG사 결제에서는 앱마켓 요금이 후보가 되지 않는다
    sub = _identify_one("토스페이먼츠", 19500, fees)
    assert sub["candidates"] == []


def test_app_store_plan_preferred_for_named_service(fees):
    sub = _identify_one("APPLE.COM/BILL *WAVVE", 16000, fees)
    assert (sub["service"], sub["plan"]) == ("Wavve", "프리미엄(iOS 앱)")
    assert sub["cancel"]["via"] == "app_store"


def test_share_platform_charge_is_identified(fees):
    sub = _identify_one("피클플러스", 9990, fees)
    assert (sub["service"], sub["plan"], sub["confidence"]) == ("Netflix", "프리미엄 공유 파티원(피클플러스)", "high")
    assert any("공유 구독" in e for e in sub["evidence"])
    # 해지는 넷플릭스가 아니라 대행사에서 파티를 나가야 한다
    assert sub["cancel"]["via"] == "share"
    assert sub["cancel"]["host"] == "pickle.plus"
    assert "파티 나가기" in sub["cancel"]["steps"]


def test_share_platform_does_not_match_full_web_price(fees):
    # 공유 대행사 결제 17,000원을 넷플릭스·티빙 원가로 보지 않는다
    sub = _identify_one("피클플러스", 17000, fees)
    assert sub["candidates"] == []


def test_split_transfer_is_only_a_low_guess(fees):
    # 지인에게 매달 4,250원 이체 = 17,000원 프리미엄을 4명이 나눔
    sub = _identify_one("이체 김OO", 4250, fees)
    assert sub["confidence"] == "low"
    assert sub["service"] == "이체 김OO"  # 확정하지 않는다
    assert {"Netflix", "TVING"} <= {c["service"] for c in sub["candidates"]}
    assert any("÷ 4명" in e for e in sub["evidence"])


def test_split_transfer_allows_rounding(fees):
    # 17,000원 ÷ 3 = 5,666.7원 -> 5,700원으로 반올림해 보냄
    sub = _identify_one("이체 김OO", 5700, fees)
    assert any("÷ 3명" in e for e in sub["evidence"])


def test_split_not_applied_to_named_merchant(fees):
    sub = _identify_one("동네세탁소", 4250, fees)
    assert sub["candidates"] == []


def test_new_korean_merchant_names(fees):
    sub = _identify_one("멜론 정기결제", 10900, fees)
    assert (sub["service"], sub["confidence"]) == ("Melon", "high")
    # 멜론은 App Store 요금만 표에 있다. 직접 결제한 구독에 App Store 해지 링크를 주지 않는다
    assert sub["cancel"]["via"] == "app"


# --- Claude 공급자 ---


def _claude_client(text, stop_reason="end_turn", error=None):
    from types import SimpleNamespace

    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        if error:
            raise error
        return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])

    return SimpleNamespace(messages=SimpleNamespace(create=create)), calls


def test_claude_inferer_returns_candidates_and_caches(monkeypatch):
    import json

    from analysis.llm import ClaudeInferer

    monkeypatch.setattr(ClaudeInferer, "_cache", {})
    body = json.dumps({"candidates": [{"service": "Disney+", "confidence": "medium", "reason": "r"}] * 4})
    client, calls = _claude_client(body)
    inferer = ClaudeInferer(client=client, model="m")
    assert len(inferer("NICE페이", 9900, "monthly", ["2026-05-26"], [])) == 3  # 최대 3개
    inferer("NICE페이", 9900, "monthly", ["2026-06-26"], [])  # 결제일이 달라도 캐시
    assert len(calls) == 1
    fmt = calls[0]["output_config"]["format"]
    assert fmt["type"] == "json_schema" and "maxItems" not in json.dumps(fmt["schema"])
    assert "temperature" not in calls[0] and "thinking" not in calls[0]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_claude_inferer_gives_up_without_caching(stop_reason, monkeypatch):
    from analysis.llm import ClaudeInferer

    monkeypatch.setattr(ClaudeInferer, "_cache", {})
    client, calls = _claude_client("{}", stop_reason)
    assert ClaudeInferer(client=client, model="m")("X", 1000, "monthly", [], []) == []


def test_claude_quota_and_credit_errors_are_flagged():
    from analysis.llm import ClaudeInferer

    class Err(Exception):
        status_code = 429

    client, _ = _claude_client("", error=Err("rate limited"))
    inferer = ClaudeInferer(client=client, model="m")
    assert inferer("X", 1000, "monthly", [], []) == [] and inferer.quota_exceeded is True

    client, _ = _claude_client("", error=Exception("Your credit balance is too low"))
    inferer = ClaudeInferer(client=client, model="m")
    inferer("X", 1000, "monthly", [], [])
    assert inferer.quota_exceeded is True


def test_claude_statement_reader_and_unsupported_image():
    import json

    from analysis.llm import ClaudeStatementReader

    rows = [{"date": "2026-05-01", "merchant": "NETFLIX.COM", "amount": 13500}]
    client, calls = _claude_client(json.dumps({"transactions": rows}))
    reader = ClaudeStatementReader(client=client, model="m")
    assert reader(b"png-bytes", "image/png") == rows
    assert calls[0]["messages"][0]["content"][0]["type"] == "image"
    assert reader(b"heic", "image/heic") is None  # 변환할 수 없는 HEIC 는 호출하지 않는다
    assert reader(b"gif?", "image/tiff") is None  # 지원하지 않는 형식도 호출하지 않는다
    assert len(calls) == 1


def test_claude_statement_reader_converts_heic_to_jpeg():
    import base64
    import io
    import json

    import pillow_heif
    from PIL import Image

    from analysis.llm import ClaudeStatementReader

    pillow_heif.register_heif_opener()
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, format="HEIF")
    rows = [{"date": "2026-05-01", "merchant": "NETFLIX.COM", "amount": 13500}]
    client, calls = _claude_client(json.dumps({"transactions": rows}))
    reader = ClaudeStatementReader(client=client, model="m")
    assert reader(buf.getvalue(), "image/heic") == rows
    source = calls[0]["messages"][0]["content"][0]["source"]
    assert source["media_type"] == "image/jpeg"
    assert base64.b64decode(source["data"])[:2] == b"\xff\xd8"  # JPEG 시그니처


def test_provider_selection(monkeypatch):
    from analysis import llm

    assert llm.provider() == "gemini" and llm.make_inferer() is None  # 키 없음
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert llm.provider() == "anthropic"  # Claude 키만 있으면 Claude
    assert isinstance(llm.make_inferer(), llm.ClaudeInferer)
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert llm.provider() == "gemini"  # 둘 다 있으면 명시하지 않는 한 Gemini
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert llm.provider() == "anthropic"


def test_parse_foreign_amounts():
    from analysis.parsers import parse_foreign

    assert parse_foreign("$20.00") == (20.0, "USD")
    assert parse_foreign("USD 20.00") == (20.0, "USD")
    assert parse_foreign("1,200", "jpy") == (1200.0, "JPY")
    assert parse_foreign("20.00", "KRW") == (None, "")  # 원화는 외화가 아니다
    assert parse_foreign("") == (None, "")
    assert parse_foreign("abc", "USD") == (None, "")


def test_parser_reads_optional_foreign_columns():
    from analysis.parsers import parse_statement

    csv_text = ("이용일자,가맹점명,이용금액,외화금액,통화\n"
                "2026-05-01,ANTHROPIC,\"28,650\",20.00,USD\n"
                "2026-05-02,스타벅스,\"4,500\",,\n").encode()
    first, second = parse_statement("a.csv", csv_text)
    assert (first.foreign_amount, first.foreign_currency) == (20.0, "USD")
    assert (second.foreign_amount, second.foreign_currency) == (None, "")
