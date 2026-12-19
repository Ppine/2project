import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from ledger.models import AgentToken, Statement, Transaction

from .conftest import DEMO_CSV

pytestmark = pytest.mark.django_db


PASSWORD = "dongguma-pass-2026"


@pytest.fixture(autouse=True)
def service_fees():
    call_command("load_service_fees", verbosity=0)
    cache.clear()  # 로그인 시도 횟수 제한 카운터 초기화


def make_user(username="alice"):
    return get_user_model().objects.create_user(username=username, password=PASSWORD)


@pytest.fixture
def user():
    return make_user()


@pytest.fixture
def client(user):
    """로그인한 웹 대시보드 사용자."""
    c = APIClient()
    c.force_login(user)
    return c


@pytest.fixture
def anon():
    return APIClient()


@pytest.fixture
def token(user):
    _, raw = AgentToken.issue(user, "test")
    return raw


@pytest.fixture
def app_auth(user):
    _, raw = AgentToken.issue(user, "phone", AgentToken.APP)
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


def notify(client, auth, text, id="n1", posted_at=1792052580000):  # 2026-10-15 14:23 KST
    payload = {"id": id, "posted_at": posted_at, "title": "[데모카드] 승인", "text": text}
    return client.post("/api/notifications/", payload, format="json", **auth)


def upload(client, name, data):
    return client.post("/api/statements/", {"file": SimpleUploadedFile(name, data)}, format="multipart")


def test_upload_demo_statement_returns_subscriptions(client):
    response = upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    assert response.status_code == 201
    body = response.json()
    assert len(body["subscriptions"]) == 8
    assert body["monthly_total"] == 99980
    assert not any(s["merchant"].startswith("GS25") for s in body["subscriptions"])


def test_bank_period_remains_when_last_transaction_is_income(client, user):
    text = ("조회기간: 2026.08.01 ~ 2026.11.30\n"
            "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점\n"
            "2026-08-03,12:00:00,체크카드,17000,0,NETFLIX.COM,10000,\n"
            "2026-09-03,12:00:00,체크카드,17000,0,NETFLIX.COM,10000,\n"
            "2026-10-03,12:00:00,체크카드,17000,0,NETFLIX.COM,10000,\n"
            "2026-11-20,12:00:00,입금,0,100000,급여,110000,\n")
    result = upload(client, "bank.csv", text.encode())
    assert result.status_code == 201
    body = result.json()
    assert body["statement"]["transactions"] == 3
    assert body["statements"][0]["period_end"] == "2026-11-30"
    assert body["statements"][0]["period_basis"] == "reported"
    assert body["as_of"] == "2026-11-30"
    assert not Transaction.objects.filter(owner=user, merchant="급여").exists()
    assert all(t.pay_type == "card" for t in Transaction.objects.filter(owner=user))
    assert upload(client, "again.csv", text.encode()).json()["statement"]["added"] == 0
    assert Statement.objects.filter(owner=user).count() == 1


def test_bank_only_income_can_extend_coverage_without_storing_income(client, user):
    text = ("조회기간: 2026.11.01 ~ 2026.11.30\n"
            "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점\n"
            "2026-11-20,12:00:00,입금,0,100000,급여,110000,\n")
    response = upload(client, "income.csv", text.encode())
    assert response.status_code == 201
    assert Statement.objects.get(owner=user).coverage_end.isoformat() == "2026-11-30"
    assert not Transaction.objects.filter(owner=user).exists()


@pytest.mark.parametrize("name, data", [("sample.pdf", b"%PDF"), ("x.csv", "이용일자,가맹점명\n".encode())])
def test_upload_unsupported_format(client, name, data):
    response = upload(client, name, data)
    assert response.status_code == 400
    assert response.json()["detail"] == "지원하지 않는 명세서 형식입니다"


def test_subscriptions_require_token(client, anon):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    for headers, error in (({}, "auth_required"), ({"HTTP_AUTHORIZATION": "Bearer wrong"}, "invalid_token")):
        response = anon.get("/api/subscriptions/", **headers)
        assert response.status_code == 401
        assert response.json()["error"] == error
        assert "subscriptions" not in response.json()


def test_revoked_token_rejected(anon, token):
    AgentToken.objects.update(revoked=True)
    assert anon.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 401


def test_confirm_token_permissions_and_scope(client, anon, user, token, app_auth):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    row = Transaction.objects.filter(owner=user).first()
    _, raw = AgentToken.issue(user, "confirm", AgentToken.CONFIRM)
    auth = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
    payload = {"merchant": row.merchant, "amount": row.amount, "service": "확인 서비스"}
    assert anon.get("/api/subscriptions/", **auth).status_code == 200
    assert anon.post("/api/merchant-aliases/", payload, format="json", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 403
    assert anon.post("/api/merchant-aliases/", payload, format="json", **app_auth).status_code == 403
    assert anon.post("/api/merchant-aliases/", {"merchant": row.merchant, "service": "확인"}, format="json", **auth).status_code == 400
    assert anon.post("/api/merchant-aliases/", {**payload, "merchant": "없는 가맹점"}, format="json", **auth).status_code == 404
    assert anon.post("/api/merchant-aliases/", payload, format="json", **auth).status_code == 200
    assert anon.delete("/api/merchant-aliases/", **auth).status_code == 403
    assert anon.delete("/api/statements/", **auth).status_code == 403


def test_subscriptions_with_token(client, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    response = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 200
    assert len(response.json()["subscriptions"]) == 8


def test_explain_charge_api(client, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
    body = client.get("/api/charges/explain/", {"merchant": "토스페이먼츠", "amount": "14,900"}, **auth).json()
    assert body["candidates"][0]["service"] == "YouTube Premium"
    assert client.get("/api/charges/explain/", {"merchant": "x"}, **auth).status_code == 400


def test_no_statement_yet(client, token):
    response = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 404


def test_subscriptions_include_cancel(client, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    subs = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").json()["subscriptions"]
    assert next(s for s in subs if s["service"] == "Speak")["cancel"]["via"] == "google_play"


# --- 결제 알림 수집 ---


def test_notification_saved_and_deduplicated(client, app_auth):
    text = "본인3381 14,900원 일시불 10/15 14:22 토스페이먼츠 누적1,234,000원"
    first = notify(client, app_auth, text)
    assert first.status_code == 201
    assert first.json()["charge"] == {"date": "2026-10-15", "merchant": "토스페이먼츠", "amount": 14900}
    assert notify(client, app_auth, text).json() == {"saved": False, "reason": "duplicate"}
    assert Transaction.objects.filter(source=Transaction.NOTIFICATION).count() == 1


def test_notification_extends_subscription(client, app_auth):
    """명세서 다음 달 결제가 알림으로 들어오면 같은 구독으로 묶이고 다음 결제일이 밀린다."""
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    body = notify(client, app_auth, "본인3381 4,900원 일시불 11/01 08:00 네이버플러스멤버십",
                  posted_at=1793491200000).json()  # 2026-11-01 KST
    assert body["subscription"]["service"] == "Naver Plus Membership"
    assert body["subscription"]["next_payment_date"] == "2026-12-01"


def test_notification_already_in_statement_not_double_counted(client, app_auth, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    last_naver = Transaction.objects.filter(merchant="네이버플러스멤버십").last()
    d = last_naver.date
    notify(client, app_auth, f"본인3381 4,900원 일시불 {d.month}/{d.day} 08:00 네이버플러스멤버십",
           posted_at=1792052580000)
    body = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").json()
    assert len(body["subscriptions"]) == 8
    assert body["monthly_total"] == 99980


def test_notification_ignores_non_charge(client, app_auth):
    assert notify(client, app_auth, "10월 캐시백 이벤트").json() == {"saved": False, "reason": "not_a_charge"}
    assert notify(client, app_auth, "x", id="").status_code == 400


def test_read_token_cannot_send_notifications(anon, token):
    response = notify(anon, {"HTTP_AUTHORIZATION": f"Bearer {token}"}, "본인 1,000원 일시불 10/15 14:22 A")
    assert response.status_code == 403
    assert anon.post("/api/notifications/", {}, format="json").status_code == 401


# --- 불분명 결제 확인 ---


def test_confirm_alias_makes_charge_cancellable(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    response = client.post("/api/merchant-aliases/", {"merchant": "NICE페이", "amount": 9900, "service": "Disney+"},
                           format="json")
    assert response.status_code == 200
    disney = next(s for s in response.json()["subscriptions"] if s["merchant"] == "NICE페이")
    assert (disney["service"], disney["confidence"]) == ("Disney+", "high")
    assert disney["cancel"]["via"] == "web"
    assert client.post("/api/merchant-aliases/", {"merchant": "NICE페이"}, format="json").status_code == 400


def test_service_candidate_search_corrects_typos_to_catalog_names(client):
    response = client.get("/api/service-candidates/?q=netflx")
    assert response.status_code == 200
    assert response.json()["candidates"][0]["service"] == "Netflix"
    assert response.json()["candidates"][0]["similarity"] >= 80

    korean = client.get("/api/service-candidates/?q=%EB%84%B7%ED%94%8C%EB%A6%AD%EC%8A%A4")
    assert korean.json()["candidates"][0]["service"] == "Netflix"
    assert client.get("/api/service-candidates/?q=zzqqrandom").json()["candidates"] == []


def test_reset_aliases_clears_confirmed_services(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    client.post("/api/merchant-aliases/", {"merchant": "NICE페이", "amount": 9900, "service": "Disney+"},
                format="json")
    response = client.delete("/api/merchant-aliases/")
    assert response.status_code == 200
    assert response.json() == {"deleted": 1}
    subs = upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes()).json()["subscriptions"]
    nice = next(s for s in subs if s["merchant"] == "NICE페이")
    assert nice["confidence"] != "high"


def test_off_cycle_notification_keeps_subscription(client, app_auth, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    body = notify(client, app_auth, "본인3381 9,900원 일시불 10/29 14:22 NICE페이",
                  posted_at=1793251200000).json()  # 2026-10-29 KST
    assert body["saved"] is True
    assert body["subscription"] is None  # 정기 결제가 아닌 일회성 결제
    subs = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").json()["subscriptions"]
    assert len(subs) == 8


# --- 명세서 누적·관리 ---


def _csv(rows):
    lines = ["이용일자,이용카드,가맹점명,이용금액,승인번호"] + [",".join(r) for r in rows]
    return "\n".join(lines).encode()


def test_statements_accumulate_without_duplicates(client):
    first = upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes()).json()
    again = upload(client, "again.csv", DEMO_CSV.read_bytes()).json()
    assert again["statement"]["added"] == 0
    assert again["statement"]["skipped"] == first["statement"]["transactions"]
    assert again["transactions"] == first["transactions"]
    assert len(again["statements"]) == 1  # 새 거래가 없는 업로드는 목록에 남기지 않는다


def test_dashboard_get_returns_statements_and_analysis(client):
    assert client.get("/api/statements/").json() == {"statements": []}
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    body = client.get("/api/statements/").json()
    assert len(body["statements"]) == 1 and len(body["subscriptions"]) == 8


def test_row_with_extra_columns_is_rejected(client):
    response = upload(client, "bad.csv", _csv([("2026-10-01", "카드", "GS25", "1,000", "")]))
    assert response.status_code == 400


def test_same_day_same_amount_charges_kept(client):
    rows = [("2026-10-01", "카드", "GS25", "1000", ""), ("2026-10-01", "카드", "GS25", "1000", "")]
    body = upload(client, "a.csv", _csv(rows)).json()
    assert body["statement"]["added"] == 2
    more = rows + [("2026-10-01", "카드", "GS25", "1000", "")]
    assert upload(client, "b.csv", _csv(more)).json()["statement"]["added"] == 1


def test_delete_one_statement_keeps_others(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    extra = upload(client, "extra.csv", _csv([("2026-10-27", "카드", "올리브영", "12000", "999")])).json()
    statements = client.get("/api/statements/").json()["statements"]
    assert statements[0]["filename"] == "extra.csv"  # 최근 업로드부터
    assert statements[1]["period_start"] and statements[1]["period_end"]

    response = client.delete(f"/api/statements/{statements[0]['id']}/")
    assert response.status_code == 200
    body = response.json()
    assert body["transactions"] == extra["transactions"] - 1
    assert len(body["statements"]) == 1
    assert client.delete(f"/api/statements/{statements[0]['id']}/").status_code == 404


def test_delete_all_statements(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    assert client.delete("/api/statements/").status_code == 200
    assert not Transaction.objects.exists()


# --- 구독 상태 표시 ---


def test_mark_cancelled_survives_reupload(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    body = client.post("/api/subscriptions/state/", {"merchant": "NETFLIX.COM", "amount": 17000,
                                                    "status": "cancelled"}, format="json").json()
    netflix = next(s for s in body["subscriptions"] if s["service"] == "Netflix")
    assert netflix["status"] == "cancelled"
    assert body["monthly_total"] == 99980 - 17000

    again = upload(client, "again.csv", DEMO_CSV.read_bytes()).json()
    assert next(s for s in again["subscriptions"] if s["service"] == "Netflix")["status"] == "cancelled"

    body = client.post("/api/subscriptions/state/", {"merchant": "NETFLIX.COM", "status": "active"},
                       format="json").json()
    assert body["monthly_total"] == 99980


def test_pg_cancel_is_per_amount(client):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    body = client.post("/api/subscriptions/state/", {"merchant": "토스페이먼츠", "amount": 14900,
                                                    "status": "cancelled"}, format="json").json()
    toss = [s for s in body["subscriptions"] if s["merchant"] == "토스페이먼츠"]
    assert [s["status"] for s in toss] == ["cancelled"]


def test_subscription_state_validation(client):
    bad = [{"merchant": "NETFLIX.COM", "status": "paused"}, {"status": "cancelled"},
           {"merchant": "NETFLIX.COM", "status": "cancelled", "amount": "abc"}]
    for payload in bad:
        assert client.post("/api/subscriptions/state/", payload, format="json").status_code == 400


def test_notifications_do_not_mark_others_lapsed(client, app_auth, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    # 명세서 이후 한참 뒤의 알림 한 건이 다른 구독을 '결제 확인 안 됨'으로 만들지 않는다
    notify(client, app_auth, "본인3381 5,000원 일시불 12/20 14:22 GS25", posted_at=1797744000000)  # 2026-12-20
    subs = client.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").json()["subscriptions"]
    assert {s["status"] for s in subs} == {"active"}


# --- 로그인 · 계정별 데이터 분리 ---


DASHBOARD_WRITES = [
    ("post", "/api/statements/"),
    ("delete", "/api/statements/"),
    ("delete", "/api/statements/1/"),
    ("post", "/api/subscriptions/state/"),
    ("delete", "/api/subscriptions/state/"),
    ("post", "/api/merchant-aliases/"),
    ("delete", "/api/merchant-aliases/"),
]


def test_dashboard_requires_login(anon):
    assert anon.get("/api/statements/").status_code == 401
    assert anon.get("/api/service-candidates/?q=netflx").status_code == 401
    for method, path in DASHBOARD_WRITES:
        response = getattr(anon, method)(path, {}, format="json")
        assert response.status_code == 401, (method, path)
        assert response.json()["error"] == "auth_required"


def test_read_token_cannot_change_dashboard_data(client, anon, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
    assert len(anon.get("/api/statements/", **auth).json()["statements"]) == 1  # 읽기는 된다
    for method, path in DASHBOARD_WRITES:
        assert getattr(anon, method)(path, {}, format="json", **auth).status_code == 403, (method, path)
    assert Statement.objects.count() == 1


def test_users_see_only_their_own_data(client, user):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    alice_statement = Statement.objects.get(owner=user)
    client.post("/api/subscriptions/state/", {"merchant": "NETFLIX.COM", "status": "cancelled"}, format="json")

    bob = APIClient()
    bob.force_login(make_user("bob"))
    assert bob.get("/api/statements/").json() == {"statements": []}
    _, bob_token = AgentToken.issue(get_user_model().objects.get(username="bob"), "bob-agent")
    assert bob.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {bob_token}").status_code == 404

    # 다른 사용자의 명세서는 지울 수 없고, 전체 삭제도 자기 것만 지운다
    assert bob.delete(f"/api/statements/{alice_statement.id}/").status_code == 404
    bob.delete("/api/statements/")
    bob.delete("/api/subscriptions/state/")
    body = client.get("/api/statements/").json()
    assert len(body["statements"]) == 1
    assert next(s for s in body["subscriptions"] if s["service"] == "Netflix")["status"] == "cancelled"

    # 같은 명세서를 올려도 사용자마다 따로 저장된다 (중복 제거는 자기 데이터 안에서만)
    assert upload(bob, DEMO_CSV.name, DEMO_CSV.read_bytes()).json()["statement"]["skipped"] == 0


def test_token_reads_only_owner_data(client, anon, token):
    upload(client, DEMO_CSV.name, DEMO_CSV.read_bytes())
    other = make_user("carol")
    _, other_token = AgentToken.issue(other, "carol-agent")
    assert anon.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 200
    assert anon.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {other_token}").status_code == 404


def test_same_notification_id_per_user(client, app_auth):
    text = "본인3381 14,900원 일시불 10/15 14:22 토스페이먼츠"
    assert notify(client, app_auth, text).status_code == 201
    _, other_app = AgentToken.issue(make_user("dave"), "dave-phone", AgentToken.APP)
    assert notify(APIClient(), {"HTTP_AUTHORIZATION": f"Bearer {other_app}"}, text).status_code == 201


def test_token_of_inactive_user_rejected(anon, user, token):
    user.is_active = False
    user.save()
    assert anon.get("/api/subscriptions/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 401


# --- 회원가입 · 로그인 · 로그아웃 ---


def test_signup_login_logout_flow(anon):
    assert anon.get("/api/auth/me/").json() == {"user": None}
    response = anon.post("/api/auth/signup/", {"username": "erin", "password": PASSWORD}, format="json")
    assert response.status_code == 201
    assert anon.get("/api/auth/me/").json() == {"user": {"username": "erin"}}
    assert anon.get("/api/statements/").status_code == 200

    assert anon.post("/api/auth/logout/").status_code == 200
    assert anon.get("/api/statements/").status_code == 401

    bad = anon.post("/api/auth/login/", {"username": "erin", "password": "wrong-password"}, format="json")
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_credentials"
    unknown = anon.post("/api/auth/login/", {"username": "nobody", "password": PASSWORD}, format="json")
    assert unknown.json() == bad.json()  # 아이디가 있는지 알려 주지 않는다
    assert anon.post("/api/auth/login/", {"username": "erin", "password": PASSWORD}, format="json").status_code == 200
    assert anon.get("/api/statements/").status_code == 200


def test_signup_validation(anon, user):
    weak = anon.post("/api/auth/signup/", {"username": "frank", "password": "1234"}, format="json")
    assert weak.status_code == 400 and "password" in weak.json()["fields"]
    taken = anon.post("/api/auth/signup/", {"username": user.username, "password": PASSWORD}, format="json")
    assert taken.status_code == 400 and taken.json()["error"] == "taken"
    bad_name = anon.post("/api/auth/signup/", {"username": "a b<script>", "password": PASSWORD}, format="json")
    assert bad_name.status_code == 400 and "username" in bad_name.json()["fields"]


def test_signup_requires_invite_code_when_configured(anon, monkeypatch):
    monkeypatch.setenv("INVITE_CODE", "snulion")
    assert anon.get("/api/auth/me/").json() == {"user": None, "invite_required": True}
    for body in ({}, {"invite_code": "wrong"}, {"invite_code": "SNULION"}):
        response = anon.post("/api/auth/signup/", {"username": "gina", "password": PASSWORD, **body}, format="json")
        assert response.status_code == 400 and response.json()["error"] == "invite_code"
        assert "invite_code" in response.json()["fields"]
    ok = anon.post("/api/auth/signup/", {"username": "gina", "password": PASSWORD, "invite_code": " snulion "},
                   format="json")
    assert ok.status_code == 201
    # 로그인은 초대 코드가 필요 없다
    anon.post("/api/auth/logout/")
    assert anon.post("/api/auth/login/", {"username": "gina", "password": PASSWORD}, format="json").status_code == 200


def test_signup_is_open_without_invite_code(anon, monkeypatch):
    monkeypatch.delenv("INVITE_CODE", raising=False)
    assert "invite_required" not in anon.get("/api/auth/me/").json()
    assert anon.post("/api/auth/signup/", {"username": "hana", "password": PASSWORD}, format="json").status_code == 201


def test_login_is_rate_limited(anon, user):
    codes = [anon.post("/api/auth/login/", {"username": user.username, "password": "nope-nope-1"},
                       format="json").status_code for _ in range(11)]
    assert codes[:10] == [400] * 10
    assert codes[10] == 429


def test_csrf_required_for_session_requests(user):
    browser = APIClient(enforce_csrf_checks=True)
    # 로그인 폼도 CSRF 토큰 없이는 거절 (로그인 CSRF 방지)
    assert browser.post("/api/auth/login/", {"username": user.username, "password": PASSWORD},
                        format="json").status_code == 403
    browser.get("/api/auth/me/")
    csrf = browser.cookies["csrftoken"].value
    assert browser.post("/api/auth/login/", {"username": user.username, "password": PASSWORD}, format="json",
                        HTTP_X_CSRFTOKEN=csrf).status_code == 200

    # 로그인 뒤 CSRF 토큰이 바뀐다. 토큰 없는 변경 요청은 거절된다
    assert browser.delete("/api/statements/").status_code == 403
    csrf = browser.cookies["csrftoken"].value
    assert browser.delete("/api/statements/", HTTP_X_CSRFTOKEN=csrf).status_code == 200


def test_upload_image_without_gemini_key(client):
    response = upload(client, "capture.png", b"\x89PNG")
    assert response.status_code == 400
    assert "GEMINI_API_KEY" in response.json()["reason"]


def test_dashboard_get_never_calls_gemini_and_upload_stores_result(client, monkeypatch):
    """조회는 저장된 추론만 읽고, 업로드 때 한 번만 Gemini 를 불러 저장한다."""
    from analysis import llm as llm_mod
    from ledger.models import InferenceResult

    calls = []

    class Fake(llm_mod.QuotaTracker):
        def __call__(self, merchant, amount, cycle, dates, fees):
            calls.append(merchant)
            return [{"service": "테스트서비스", "confidence": "medium", "reason": "r"}]

    monkeypatch.setattr(llm_mod.GeminiInferer, "from_env", classmethod(lambda cls: Fake()))
    upload(client, "demo.csv", DEMO_CSV.read_bytes())
    uploaded_calls = len(calls)
    assert uploaded_calls == InferenceResult.objects.count()

    client.get("/api/statements/")
    client.get("/api/statements/")
    assert len(calls) == uploaded_calls  # 조회로는 늘지 않는다


def test_upload_reports_quota_exceeded(client, monkeypatch):
    from analysis import llm as llm_mod

    class Fake(llm_mod.QuotaTracker):
        quota_exceeded = True

        def __call__(self, *args):
            return []

    monkeypatch.setattr(llm_mod.GeminiInferer, "from_env", classmethod(lambda cls: Fake()))
    res = upload(client, "demo.csv", DEMO_CSV.read_bytes())
    assert res.json()["llm_quota_exceeded"] is True


def test_manual_subscription_api_and_kind_toggle(client):
    body = {"service": "Netflix", "cycle": "monthly", "next_payment_date": "2026-12-18", "is_trial": True}
    res = client.post("/api/subscriptions/manual/", body, format="json")
    assert res.status_code == 201
    sub = res.json()["subscriptions"][0]
    assert sub["source"] == "manual" and sub["trial"] is True

    bad = client.post("/api/subscriptions/manual/", {**body, "next_payment_date": "내일"}, format="json")
    assert bad.status_code == 400

    # 다른 사용자는 볼 수 없다
    other = APIClient()
    other.force_login(make_user("bob"))
    assert other.get("/api/subscriptions/").status_code == 404

    deleted = client.delete(f"/api/subscriptions/manual/?id={sub['manual_id']}")
    assert deleted.status_code == 200
    assert client.delete("/api/subscriptions/manual/?id=999999").status_code == 404


def test_manual_cancellation_persists_and_can_be_undone(client):
    from datetime import date, timedelta

    body = {"service": "Netflix", "amount": 13500, "cycle": "monthly",
            "next_payment_date": (date.today() + timedelta(days=1)).isoformat(), "is_trial": True}
    sub = client.post("/api/subscriptions/manual/", body, format="json").json()["subscriptions"][0]
    state = {"merchant": sub["merchant"], "amount": sub["amount"], "manual_id": sub["manual_id"],
             "status": "cancelled"}
    result = client.post("/api/subscriptions/state/", state, format="json").json()
    assert result["subscriptions"][0]["status"] == "cancelled"
    assert not any(a["type"] == "trial_ending" for a in result["alerts"])
    assert client.get("/api/subscriptions/").json()["subscriptions"][0]["status"] == "cancelled"

    other = APIClient()
    other.force_login(make_user("other_manual_owner"))
    assert other.post("/api/subscriptions/state/", state, format="json").status_code == 404
    restored = client.post("/api/subscriptions/state/", {**state, "status": "active"}, format="json").json()
    assert restored["subscriptions"][0]["status"] == "active"
    assert any(a["type"] == "trial_ending" for a in restored["alerts"])


def test_kind_override_persists(client):
    upload(client, "demo.csv", DEMO_CSV.read_bytes())
    res = client.post("/api/subscriptions/kind/", {"merchant": "NETFLIX.COM", "kind": "fixed"}, format="json")
    assert res.status_code == 200
    netflix = next(s for s in res.json()["subscriptions"] if s["merchant"] == "NETFLIX.COM")
    assert netflix["kind"] == "fixed"
    assert client.post("/api/subscriptions/kind/", {"merchant": "x", "kind": "weird"}, format="json").status_code == 400
