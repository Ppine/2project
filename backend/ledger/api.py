from collections import Counter
from datetime import datetime, timezone

from django.db import IntegrityError, transaction
from django.db.models import Min
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from analysis.clean import clean_merchant, describe_merchant
from analysis.infer import analyze, explain_charge, match_service_candidates
from analysis.llm import PersistentInferer, StoredInferer, make_inferer, make_statement_reader
from analysis.notifications import parse_notification

from analysis.parsers import MAX_UPLOAD_BYTES, UnsupportedFormat, parse_statement

from datetime import date

from .models import (AgentToken, ManualSubscription, MerchantAlias, ServiceFee, Statement, SubscriptionKind, SubscriptionState,
                     Transaction)
from .permissions import DashboardPermission, IsAppToken, MerchantAliasPermission

MAX_TRANSACTIONS_PER_ACCOUNT = 50000  # 한 계정에 쌓이는 거래의 상한. 1년치 여러 카드를 올려도 이보다 훨씬 작다

NO_TRANSACTIONS = {"error": "no_transactions", "detail": "아직 수집된 결제 내역이 없습니다."}


# 모든 함수는 owner(로그인한 사용자 또는 토큰 주인)의 데이터만 다룬다.


def _engine_inputs(owner, infer: bool = False):
    """infer=True(업로드)일 때만 Gemini 를 부르고 결과를 저장한다. 그 밖에는 저장된 추론 결과만 읽는다."""
    gemini = make_inferer() if infer else None
    llm = PersistentInferer(gemini) if gemini else StoredInferer()
    return ServiceFee.all_fees(), MerchantAlias.as_dict(owner), llm


def _analysis(owner, infer: bool = False) -> dict:
    fees, aliases, llm = _engine_inputs(owner, infer)
    transactions = Transaction.all_parsed(owner)
    result = analyze(transactions, fees, aliases, llm, states=SubscriptionState.as_dict(owner),
                     as_of=Transaction.coverage_end(owner), kinds=SubscriptionKind.as_dict(owner),
                     manual=[m.to_dict() for m in ManualSubscription.objects.filter(owner=owner)])
    body = {"transactions": len(transactions), **result}
    if llm.quota_exceeded:
        body["llm_quota_exceeded"] = True  # 화면에 "AI 사용 한도를 넘었어요" 안내를 띄운다
    return body


def _statements(owner) -> list[dict]:
    return [s.summary() for s in Statement.objects.filter(owner=owner)]


def _has_transactions(owner) -> bool:
    """분석할 내용이 있는가: 명세서·알림 거래가 있거나 직접 추가한 구독이 있다."""
    return (Transaction.objects.filter(owner=owner).exists()
            or ManualSubscription.objects.filter(owner=owner).exists())


class DashboardView(APIView):
    """웹 대시보드용. 로그인(세션)한 사용자는 읽고 쓰고, 에이전트 토큰은 읽기만 한다."""

    permission_classes = [DashboardPermission]


class StatementUploadView(DashboardView):
    """명세서 업로드·목록·전체 삭제. 새 명세서는 이전 명세서에 더해 쌓인다 (1년치 이력을 모으기 위해)."""

    parser_classes = [MultiPartParser]
    throttle_scope = "upload"

    def get_throttles(self):
        # 올리기(분석·LLM 호출)만 제한한다. 처음 열 때의 목록 조회까지 막으면 안 된다.
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    def get(self, request):
        """웹 대시보드가 처음 열릴 때 쓴다: 올린 명세서 목록과 (거래가 있으면) 분석 결과."""
        owner = request.user
        body = {"statements": _statements(owner)}
        if _has_transactions(owner):
            body.update(_analysis(owner))
        return Response(body)

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return Response({"error": "no_file", "detail": "명세서 파일을 선택해 주세요."}, status.HTTP_400_BAD_REQUEST)
        if upload.size > MAX_UPLOAD_BYTES:  # 다 읽기 전에 거절한다
            return Response({"error": "too_large", "detail": f"파일이 너무 큽니다. {MAX_UPLOAD_BYTES // (1024 * 1024)}MB 이하로 올려 주세요."},
                            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        reader = make_statement_reader()
        try:
            parsed = parse_statement(upload.name, upload.read(), reader)
        except UnsupportedFormat as e:
            body = {"error": "unsupported_format", "detail": str(e), "reason": e.reason}
            if reader and reader.quota_exceeded:
                body["detail"] = "AI 사용 한도를 넘어 이미지를 읽지 못했어요. 내일 다시 시도하거나 CSV 파일을 올려 주세요."
                body["llm_quota_exceeded"] = True
            return Response(body, status.HTTP_400_BAD_REQUEST)

        owner = request.user
        if Transaction.objects.filter(owner=owner).count() + len(parsed) > MAX_TRANSACTIONS_PER_ACCOUNT:
            return Response({"error": "too_many", "detail": "이 계정에 올릴 수 있는 거래 수를 넘었어요. 전체 삭제 후 다시 올려 주세요."},
                            status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            # 이미 올린 명세서와 기간이 겹치면 겹치는 거래는 건너뛴다. 같은 날 같은 금액의 결제가 실제로 여러 건일 수
            # 있어 건수로 비교한다: 이미 2건 있고 새 명세서에 3건 있으면 1건만 더한다.
            existing = Counter(
                t.dedupe_key() for t in Transaction.objects.filter(owner=owner, source=Transaction.UPLOAD))
            previous_end = Transaction.coverage_end(owner)
            previous_start_values = (
                Statement.objects.filter(owner=owner).aggregate(start=Min("coverage_start"))["start"],
                Transaction.objects.filter(owner=owner, source=Transaction.UPLOAD).aggregate(start=Min("date"))["start"],
            )
            previous_start = min((d for d in previous_start_values if d), default=None)
            statement = Statement.objects.create(owner=owner, filename=upload.name[:255],
                                                 coverage_start=getattr(parsed, "period_start", None),
                                                 coverage_end=getattr(parsed, "period_end", None),
                                                 coverage_basis=getattr(parsed, "period_basis", ""))
            new_rows = []
            for t in parsed:
                row = Transaction.from_parsed(t, owner=owner, statement=statement, source=Transaction.UPLOAD)
                key = row.dedupe_key()
                if existing[key] > 0:
                    existing[key] -= 1
                else:
                    new_rows.append(row)
            Transaction.objects.bulk_create(new_rows)
            # 신규 출금이 없어도 명세서가 더 늦은 기간을 덮으면 기간 정보를 보존한다.
            extended_coverage = ((statement.coverage_end and (previous_end is None or statement.coverage_end > previous_end))
                                 or (statement.coverage_start and (previous_start is None or statement.coverage_start < previous_start)))
            if not new_rows and not extended_coverage:
                statement.delete()

        result = _analysis(owner, infer=True)
        summary = {"filename": upload.name[:255], "transactions": len(parsed), "added": len(new_rows),
                   "skipped": len(parsed) - len(new_rows)}
        return Response({"statement": summary, "statements": _statements(owner), **result}, status.HTTP_201_CREATED)

    def delete(self, request):
        """처음부터 다시 볼 수 있도록 올린 명세서를 모두 지운다. 결제 알림으로 쌓인 거래는 남긴다."""
        deleted, _ = Statement.objects.filter(owner=request.user).delete()
        return Response({"deleted": deleted})


class StatementDetailView(DashboardView):
    """잘못 올린 명세서 하나와 그 거래만 지운다."""

    def delete(self, request, statement_id):
        owner = request.user
        # 다른 사용자의 명세서 id 는 없는 것과 같다 (404)
        deleted, _ = Statement.objects.filter(owner=owner, id=statement_id).delete()
        if not deleted:
            return Response({"error": "not_found", "detail": "명세서를 찾지 못했습니다."}, status.HTTP_404_NOT_FOUND)
        body = {"statements": _statements(owner)}
        if _has_transactions(owner):
            body.update(_analysis(owner))
        return Response(body)


class SubscriptionStateView(DashboardView):
    """사용자가 '해지했어요' / '다시 구독 중' 을 표시한다. 결제 이력과 따로 저장한다."""

    parser_classes = [JSONParser]

    def post(self, request):
        merchant = str(request.data.get("merchant", "")).strip()
        state = str(request.data.get("status", "")).strip()
        amount = request.data.get("amount")
        try:
            amount = int(str(amount).replace(",", "")) if amount is not None else None
        except ValueError:
            amount = "invalid"
        valid = {SubscriptionState.ACTIVE, SubscriptionState.CANCELLED}
        if not merchant or state not in valid or amount == "invalid":
            return Response({"error": "bad_request",
                             "detail": "merchant, status(active|cancelled) 와 amount(정수, 선택)가 필요합니다."},
                            status.HTTP_400_BAD_REQUEST)

        manual_id = request.data.get("manual_id")
        if manual_id is not None:
            if not str(manual_id).isdigit():
                return Response({"error": "bad_request", "detail": "manual_id 는 숫자여야 합니다."},
                                status.HTTP_400_BAD_REQUEST)
            manual = ManualSubscription.objects.filter(owner=request.user, id=int(manual_id)).first()
            if not manual:
                return Response({"error": "not_found", "detail": "구독을 찾지 못했습니다."},
                                status.HTTP_404_NOT_FOUND)
            key = f"__MANUAL_SUBSCRIPTION_ID__{manual.pk}"
            if state == SubscriptionState.ACTIVE:
                SubscriptionState.objects.filter(owner=request.user, cleaned_merchant=key, amount=None).delete()
            else:
                SubscriptionState.objects.update_or_create(owner=request.user, cleaned_merchant=key, amount=None,
                                                           defaults={"status": state})
            return Response(_analysis(request.user))

        info = describe_merchant(merchant)
        # 직접 결제 가맹점은 요금이 바뀌어도 같은 구독이라 금액 없이 저장한다.
        key_amount = amount if info.intermediary else None
        owner = request.user
        if state == SubscriptionState.ACTIVE:
            SubscriptionState.objects.filter(owner=owner, cleaned_merchant=info.cleaned, amount=key_amount).delete()
        else:
            SubscriptionState.objects.update_or_create(
                owner=owner, cleaned_merchant=info.cleaned, amount=key_amount, defaults={"status": state}
            )
        return Response(_analysis(owner))

    def delete(self, request):
        deleted, _ = SubscriptionState.objects.filter(owner=request.user).delete()
        return Response({"deleted": deleted})


class SubscriptionKindView(DashboardView):
    """사용자가 한 줄을 구독 ↔ 고정 지출로 옮긴다."""

    parser_classes = [JSONParser]

    def post(self, request):
        merchant = str(request.data.get("merchant", "")).strip()
        kind = str(request.data.get("kind", "")).strip()
        amount = request.data.get("amount")
        try:
            amount = int(str(amount).replace(",", "")) if amount is not None else None
        except ValueError:
            amount = "invalid"
        valid = {SubscriptionKind.SUBSCRIPTION, SubscriptionKind.FIXED}
        if not merchant or kind not in valid or amount == "invalid":
            return Response({"error": "bad_request",
                             "detail": "merchant, kind(subscription|fixed) 와 amount(정수, 선택)가 필요합니다."},
                            status.HTTP_400_BAD_REQUEST)
        info = describe_merchant(merchant)
        key_amount = amount if info.intermediary else None  # 직접 결제 가맹점은 요금이 바뀌어도 같은 줄이다
        SubscriptionKind.objects.update_or_create(owner=request.user, cleaned_merchant=info.cleaned,
                                                  amount=key_amount, defaults={"kind": kind})
        return Response(_analysis(request.user))

    def delete(self, request):
        deleted, _ = SubscriptionKind.objects.filter(owner=request.user).delete()
        return Response({"deleted": deleted})


class ManualSubscriptionView(DashboardView):
    """명세서에 없는 구독을 직접 추가·삭제한다. 무료 체험이면 결제 예정일이 가까워질 때 알림이 뜬다."""

    parser_classes = [JSONParser]

    def post(self, request):
        data = request.data
        service = str(data.get("service", "")).strip()
        cycle = str(data.get("cycle", "monthly")).strip()
        amount = data.get("amount")
        try:
            amount = int(str(amount).replace(",", "")) if amount not in (None, "") else None
            next_date = date.fromisoformat(str(data.get("next_payment_date", "")))
        except ValueError:
            amount, next_date = "invalid", None
        if (not service or len(service) > 100 or cycle not in ("monthly", "yearly") or amount == "invalid"
                or (amount is not None and amount < 0) or next_date is None):
            return Response({"error": "bad_request",
                             "detail": "service, cycle(monthly|yearly), next_payment_date(YYYY-MM-DD) 가 필요하고 "
                                       "amount 는 0 이상의 정수여야 합니다."}, status.HTTP_400_BAD_REQUEST)
        ManualSubscription.objects.create(owner=request.user, service=service, amount=amount, cycle=cycle,
                                          next_payment_date=next_date, is_trial=bool(data.get("is_trial")))
        return Response(_analysis(request.user), status.HTTP_201_CREATED)

    def delete(self, request):
        """?id=<번호> 한 건, id 가 없으면 직접 추가한 구독 전체 (데모 초기화)."""
        owner = request.user
        manual_id = request.query_params.get("id")
        rows = ManualSubscription.objects.filter(owner=owner)
        if manual_id is not None:
            if not manual_id.isdigit():
                return Response({"error": "bad_request", "detail": "id 는 숫자여야 합니다."},
                                status.HTTP_400_BAD_REQUEST)
            rows = rows.filter(id=int(manual_id))
        deleted, _ = rows.delete()
        if manual_id is not None and not deleted:
            return Response({"error": "not_found", "detail": "구독을 찾지 못했습니다."}, status.HTTP_404_NOT_FOUND)
        if manual_id is not None:
            SubscriptionState.objects.filter(owner=owner, cleaned_merchant=f"__MANUAL_SUBSCRIPTION_ID__{manual_id}").delete()
        return Response({"deleted": deleted, **(_analysis(owner) if _has_transactions(owner) else {})})


class NotificationIngestView(APIView):
    """폰 앱이 카드사 결제 알림을 보낸다. 승인 알림만 거래로 저장하고, 원문은 저장하지 않는다."""

    permission_classes = [IsAppToken]
    parser_classes = [JSONParser]

    def post(self, request):
        data = request.data
        notification_id = str(data.get("id", "")).strip()
        try:
            posted_at = datetime.fromtimestamp(int(data["posted_at"]) / 1000, tz=timezone.utc).astimezone()
        except (KeyError, TypeError, ValueError):
            posted_at = None
        if not notification_id or posted_at is None:
            return Response({"error": "bad_request", "detail": "id 와 posted_at(밀리초)이 필요합니다."},
                            status.HTTP_400_BAD_REQUEST)

        parsed = parse_notification(str(data.get("title", "")), str(data.get("text", "")), posted_at)
        if parsed is None:
            return Response({"saved": False, "reason": "not_a_charge"})
        try:
            with transaction.atomic():
                Transaction.from_parsed(
                    parsed, owner=request.user, source=Transaction.NOTIFICATION, notification_id=notification_id
                ).save()
        except IntegrityError:
            return Response({"saved": False, "reason": "duplicate"})

        result = _analysis(request.user)
        # 이 결제가 구독의 정기 결제로 묶였을 때만 구독을 돌려준다 (주기 밖 일회성 결제는 None)
        cleaned = clean_merchant(parsed.merchant)
        subscription = next(
            (s for s in result["subscriptions"]
             if clean_merchant(s["merchant"]) == cleaned and s["amount"] == parsed.amount
             and s["last_charge_date"] == parsed.date.isoformat()),
            None,
        )
        charge = {"date": parsed.date.isoformat(), "merchant": parsed.merchant, "amount": parsed.amount}
        return Response({"saved": True, "charge": charge, "subscription": subscription}, status.HTTP_201_CREATED)


class MerchantAliasView(DashboardView):
    """사용자가 불분명 결제의 실제 서비스를 확인해 준다. 다음 분석부터 그 서비스로 확정된다."""

    parser_classes = [JSONParser]
    permission_classes = [MerchantAliasPermission]

    def post(self, request):
        merchant = str(request.data.get("merchant", "")).strip()
        service = str(request.data.get("service", "")).strip()
        amount = request.data.get("amount")
        if amount is not None:
            try:
                amount = int(str(amount).replace(",", ""))
            except ValueError:
                amount = "invalid"
        if not merchant or not service or len(service) > 100 or amount == "invalid":
            return Response({"error": "bad_request", "detail": "merchant, service 와 amount(정수, 선택)가 필요합니다."},
                            status.HTTP_400_BAD_REQUEST)

        if isinstance(request.auth, AgentToken):
            if amount is None or amount <= 0:
                return Response({"error": "amount_required", "detail": "에이전트의 서비스 확인에는 결제 금액이 필요합니다."},
                                status.HTTP_400_BAD_REQUEST)
            if not Transaction.objects.filter(owner=request.user, cleaned_merchant=clean_merchant(merchant),
                                              amount=amount).exists():
                return Response({"error": "not_found", "detail": "해당 가맹점과 금액의 결제 내역이 없습니다."},
                                status.HTTP_404_NOT_FOUND)

        MerchantAlias.objects.update_or_create(
            owner=request.user, cleaned_merchant=clean_merchant(merchant), amount=amount,
            defaults={"service": service},
        )
        return Response(_analysis(request.user))

    def delete(self, request):
        """데모를 처음부터 다시 볼 수 있도록 사용자가 확인한 매핑을 모두 지운다."""
        deleted, _ = MerchantAlias.objects.filter(owner=request.user).delete()
        return Response({"deleted": deleted})


class ServiceCandidateView(DashboardView):
    """사용자가 입력한 서비스 이름과 가까운 요금표 정식 이름을 추천한다."""

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) > 100:
            return Response({"error": "bad_request", "detail": "서비스명은 100자 이내로 입력해 주세요."},
                            status.HTTP_400_BAD_REQUEST)
        candidates = match_service_candidates(query, ServiceFee.all_fees())
        return Response({"candidates": candidates})


class SubscriptionListView(APIView):
    def get(self, request):
        if not _has_transactions(request.user):
            return Response(NO_TRANSACTIONS, status.HTTP_404_NOT_FOUND)
        return Response(_analysis(request.user))


class ExplainChargeView(APIView):
    def get(self, request):
        merchant = request.query_params.get("merchant", "").strip()
        try:
            amount = int(request.query_params.get("amount", "").replace(",", ""))
        except ValueError:
            amount = None
        if not merchant or amount is None:
            return Response({"error": "bad_request", "detail": "merchant 와 amount(정수)가 필요합니다."},
                            status.HTTP_400_BAD_REQUEST)

        owner = request.user
        if not _has_transactions(owner):
            return Response(NO_TRANSACTIONS, status.HTTP_404_NOT_FOUND)
        fees, aliases, llm = _engine_inputs(owner)
        return Response(explain_charge(merchant, amount, Transaction.all_parsed(owner), fees, aliases, llm))


_SERVER_STARTED = datetime.now()


class VersionView(APIView):
    """임시 확인용: 지금 떠 있는 서버가 어떤 코드를 불러왔는지 화면 맨 아래에 보여 준다. 로그인 없이 읽을 수 있고 개인정보는 없다."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        import os
        from analysis import parsers
        return Response({
            "server_started": _SERVER_STARTED.strftime("%m-%d %H:%M:%S"),
            "parsers_saved": datetime.fromtimestamp(os.path.getmtime(parsers.__file__)).strftime("%m-%d %H:%M:%S"),
            "formats": list(parsers.FORMATS),
        })
