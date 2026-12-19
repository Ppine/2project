"""업로드·설정 보안 한도 (공개 서버 배포 전 점검 결과: 분석 DoS, 파일 크기, CSV 오류, 운영 기본값)."""

import io
import os
import subprocess
import sys
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from analysis import parsers
from analysis.detect import MAX_GROUP_SIZE, detect_subscriptions
from analysis.parsers import Transaction, UnsupportedFormat, parse_statement
from ledger import api
from ledger.models import Statement

HEADER = "이용일자,이용카드,가맹점명,이용금액,승인번호\n"
pytestmark = pytest.mark.django_db
BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def reset():
    call_command("load_service_fees", verbosity=0)
    cache.clear()  # 업로드 횟수 제한 카운터 초기화


@pytest.fixture
def client():
    c = APIClient()
    c.force_login(get_user_model().objects.create_user(username="sec", password="dongguma-pass-2026"))
    return c


def upload(client, name, data):
    return client.post("/api/statements/", {"file": SimpleUploadedFile(name, data)})


# --- A. 같은 결제가 아주 많아도 탐지가 제곱으로 느려지지 않는다 ---


def test_detection_skips_huge_groups_quickly():
    n = MAX_GROUP_SIZE * 40  # 16,000건: 상한이 없으면 수십 초가 걸린다
    same_day = [Transaction(date=date(2026, 1, 1), merchant="X", amount=1000, approval_no="", pay_type="")
                for _ in range(n)]
    started = time.time()
    assert detect_subscriptions(same_day) == []
    assert time.time() - started < 2


def test_detection_still_finds_normal_subscription():
    charges = [Transaction(date=date(2026, 1, 5) + timedelta(days=30 * i), merchant="NETFLIX.COM", amount=13500,
                           approval_no="", pay_type="") for i in range(6)]
    assert [r.cycle for r in detect_subscriptions(charges)] == ["monthly"]


# --- B. 파일 크기·거래 수 한도 ---


def test_parse_rejects_oversized_file():
    with pytest.raises(UnsupportedFormat) as error:
        parse_statement("big.csv", b"x" * (parsers.MAX_UPLOAD_BYTES + 1))
    assert "너무 큽니다" in error.value.reason


def test_parse_rejects_too_many_transactions(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_TRANSACTIONS", 3)
    rows = "".join(f"2026-01-0{i},a,GS25,\"{1000 + i}\",{i}\n" for i in range(1, 6))
    with pytest.raises(UnsupportedFormat) as error:
        parse_statement("many.csv", (HEADER + rows).encode())
    assert "너무 많습니다" in error.value.reason


def test_xlsx_zip_bomb_is_rejected(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_UNZIPPED_BYTES", 1000)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * 200_000)  # 작게 압축되지만 풀면 큼
    assert len(buffer.getvalue()) < 2000
    with pytest.raises(UnsupportedFormat) as error:
        parse_statement("bomb.xlsx", buffer.getvalue())
    assert "너무 큽니다" in error.value.reason


def test_api_rejects_oversized_upload_before_reading(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 100)
    response = upload(client, "big.csv", b"x" * 101)
    assert response.status_code == 413 and response.json()["error"] == "too_large"


def test_api_caps_transactions_per_account(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_TRANSACTIONS_PER_ACCOUNT", 2)
    rows = "".join(f"2026-01-0{i},a,GS25,\"{1000 + i}\",{i}\n" for i in range(1, 4))
    response = upload(client, "three.csv", (HEADER + rows).encode())
    assert response.status_code == 400 and response.json()["error"] == "too_many"
    assert not Statement.objects.exists()


# --- D. 읽을 수 없는 CSV 는 500 이 아니라 안내 ---


def test_csv_with_giant_field_is_unsupported_not_500(client):
    giant = HEADER + "2026-01-01,a," + "x" * 200_000 + ",1000,1\n"
    response = upload(client, "giant.csv", giant.encode())
    assert response.status_code == 400 and response.json()["error"] == "unsupported_format"


# --- E. 올리기 횟수 제한 ---


def test_upload_is_rate_limited_but_listing_is_not(client, monkeypatch):
    from rest_framework.throttling import ScopedRateThrottle

    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "upload", "3/hour")
    codes = [upload(client, "junk.csv", b"junk").status_code for _ in range(4)]
    assert codes == [400, 400, 400, 429]
    assert client.get("/api/statements/").status_code == 200  # 목록 조회는 제한하지 않는다


# --- F. 파일명·악성 문자열은 그대로 저장돼도 안전 ---


def test_long_filename_is_truncated_and_sql_text_is_stored_literally(client):
    payload = "'; DROP TABLE ledger_transaction;--<img src=x onerror=alert(1)>"
    rows = "".join(f"2026-0{m}-05,본인,{payload},\"9,900\",A{m}\n" for m in range(1, 5))
    response = upload(client, "n" * 400 + ".csv", (HEADER + rows).encode())
    assert response.status_code == 201
    assert len(response.json()["statement"]["filename"]) == 255
    assert client.get("/api/statements/").status_code == 200  # 테이블이 멀쩡하다


# --- C. 운영 설정 안전장치 ---


def load_settings(**env):
    base = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_") and k != "RENDER"}
    base.update(env, PYTHONPATH=str(BACKEND_DIR))
    return subprocess.run([sys.executable, "-c", "import config.settings"], cwd=BACKEND_DIR, env=base,
                          capture_output=True, text=True)


GOOD_KEY = "k" * 48


@pytest.mark.parametrize("env, ok", [
    ({}, True),  # 로컬 개발: 기본값으로 떠도 된다
    ({"RENDER": "1"}, False),  # 공개 서버인데 DEBUG 가 켜져 있다
    ({"RENDER": "1", "DJANGO_DEBUG": "0"}, False),  # 공개된 기본 키(.env 가 있어도 환경변수가 우선하도록 빈 값)
    ({"RENDER": "1", "DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "short"}, False),
    ({"DJANGO_SECURE_COOKIES": "1", "DJANGO_DEBUG": "1", "DJANGO_SECRET_KEY": GOOD_KEY}, False),
    ({"RENDER": "1", "DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": GOOD_KEY}, True),
])
def test_production_requires_safe_settings(env, ok):
    result = load_settings(**env)
    assert (result.returncode == 0) == ok, result.stderr[-300:]


# --- 공개 서버에서는 /admin/ 과 DRF 웹 화면을 닫는다 ---

PROBE = """
import django, json
django.setup()
from django.conf import settings
from django.urls import Resolver404, resolve
try:
    resolve('/admin/'); admin = True
except Resolver404:
    admin = False
print(json.dumps({"admin": admin, "renderers": settings.REST_FRAMEWORK.get("DEFAULT_RENDERER_CLASSES")}))
"""


def probe(**env):
    base = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_") and k != "RENDER"}
    base.update(env, PYTHONPATH=str(BACKEND_DIR), DJANGO_SETTINGS_MODULE="config.settings")
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=BACKEND_DIR, env=base, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-300:]
    import json
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_admin_and_browsable_api_closed_in_production():
    prod = probe(RENDER="1", DJANGO_DEBUG="0", DJANGO_SECRET_KEY=GOOD_KEY)
    assert prod["admin"] is False
    assert prod["renderers"] == ["rest_framework.renderers.JSONRenderer"]


def test_admin_and_browsable_api_stay_open_locally():
    local = probe()
    assert local["admin"] is True and local["renderers"] is None
