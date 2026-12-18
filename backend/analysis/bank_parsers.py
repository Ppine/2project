"""확인된 은행 CSV의 출금 거래를 공통 거래로 변환한다.

양식은 파일명이 아니라 충분히 구체적인 머리글 조합으로 판별한다. 계좌번호·잔액은 저장하지 않는다.
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class BankFormat:
    name: str
    required: tuple[str, ...]
    date: str
    merchant: str
    debit: str = ""
    credit: str = ""
    signed_amount: str = ""
    direction: str = ""
    type_columns: tuple[str, ...] = ()


FORMATS = (
    BankFormat("nh_personal", ("순번", "거래일시", "출금금액", "입금금액", "거래후잔액", "거래내용", "거래기록사항", "거래점", "이체메모"),
               "거래일시", "거래기록사항", "출금금액", "입금금액", type_columns=("거래내용",)),
    BankFormat("nh_business", ("거래일자", "출금금액(원)", "입금금액(원)", "거래 후 잔액(원)", "거래내용", "거래기록사항", "거래시간", "이체메모"),
               "거래일자", "거래기록사항", "출금금액(원)", "입금금액(원)", type_columns=("거래내용",)),
    BankFormat("shinhan_personal", ("거래일자", "거래시간", "적요", "출금(원)", "입금(원)", "내용", "잔액(원)", "거래점"),
               "거래일자", "내용", "출금(원)", "입금(원)", type_columns=("적요",)),
    BankFormat("shinhan_business", ("거래일시", "적요", "입금액", "출금액", "내용", "잔액", "거래점명", "입금인코드"),
               "거래일시", "내용", "출금액", "입금액", type_columns=("적요",)),
    BankFormat("kb_business", ("No", "거래일시", "의뢰인/수취인", "출금액(원)", "입금액(원)", "잔액(원)", "출금계좌메모", "적요", "처리점", "구분"),
               "거래일시", "의뢰인/수취인", "출금액(원)", "입금액(원)", type_columns=("적요", "구분")),
    BankFormat("ibk_business", ("거래일자", "은행", "계좌번호", "적요1", "입금", "출금", "잔액", "연동계좌", "취급지점"),
               "거래일자", "적요1", "출금", "입금"),
    BankFormat("hana_business", ("거래일시", "적요", "의뢰인/수취인", "입금", "출금", "거래후잔액", "구분", "거래점", "거래특이사항"),
               "거래일시", "의뢰인/수취인", "출금", "입금", type_columns=("적요", "구분")),
    BankFormat("kakao_document", ("거래일시", "구분", "거래금액", "거래 후 잔액", "거래내용(적요)", "거래기관"),
               "거래일시", "거래내용(적요)", signed_amount="거래금액", direction="구분"),
)

CARD_TYPES = {"NH체크", "체크카드", "체크카드결제", "신용카드결제", "카드결제"}
TRANSFER_TYPES = {"자동이체", "계좌이체", "타행이체", "당행이체", "인터넷당행", "인터넷타행", "스마트당행", "스마트타행"}
DATE_PATTERN = r"\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d{8}"


class BankTransactions(list):
    """기존 목록 인터페이스와 은행 명세서 기간 정보를 함께 제공한다."""

    def __init__(self, transactions, *, period_start, period_end, period_basis):
        super().__init__(transactions)
        self.period_start = period_start
        self.period_end = period_end
        self.period_basis = period_basis


def find_format(headers):
    found = [f for f in FORMATS if all(name in headers for name in f.required)]
    if len(found) > 1:
        raise ValueError("여러 은행 양식에 해당합니다. 명세서 열을 확인해 주세요")
    return found[0] if found else None


def _payment_type(values):
    # 거래처 이름은 결제 방식이 아니다. 거래 유형 열의 정확한 값만 사용한다.
    types = set()
    for value in values:
        value = re.sub(r"\s+", "", value).upper()
        if value in CARD_TYPES:
            types.add("card")
        if value in TRANSFER_TYPES:
            types.add("transfer")
    return types.pop() if len(types) == 1 else ""


def _date(value):
    value = str(value).strip()
    match = re.match(rf"^({DATE_PATTERN})(?:\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?)?$", value)
    if not match:
        raise ValueError("날짜 형식을 확인해 주세요")
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(match.group(1), fmt).date()
        except ValueError:
            pass
    raise ValueError("날짜 형식을 확인해 주세요")


def _amount(value):
    value = re.sub(r"[,\s원]", "", str(value or ""))
    if not value:
        return 0
    if not re.fullmatch(r"-?\d+", value):
        raise ValueError("입출금 금액 형식을 확인해 주세요")
    return int(value)


def _explicit_period(preamble):
    """상단에 명시된 조회 기간만 추출한다. 거래 날짜만으로 종료일을 단정하지 않는다."""
    text = " ".join(" ".join(row) for row in preamble)
    # 입금만 조회한 파일은 조회 기간 안의 출금 부재를 증명하지 않는다.
    if re.search(r"(?:조회구분|조회 구분|조회내용|조회 내용)\s*[:：]?\s*입금(?:만|내역)?(?:\s|$)", text):
        raise ValueError("입금만 조회된 명세서입니다. 전체 또는 출금 내역을 포함해 올려 주세요")
    match = re.search(rf"(?:조회기간|조회 기간)\s*[:：]?\s*({DATE_PATTERN})\s*(?:~|～|부터)\s*({DATE_PATTERN})", text)
    if match:
        return _date(match.group(1)), _date(match.group(2))
    start = re.search(rf"(?:조회시작일|조회 시작일|시작일자)\s*[:：]?\s*({DATE_PATTERN})", text)
    end = re.search(rf"(?:조회종료일|조회 종료일|종료일자)\s*[:：]?\s*({DATE_PATTERN})", text)
    return (_date(start.group(1)), _date(end.group(1))) if start and end else (None, None)


def parse_bank_csv(text):
    """등록된 은행 CSV면 결과를, 아니면 None을 반환한다."""
    from .parsers import HEADER_SEARCH_LINES, Transaction, UnsupportedFormat

    rows = list(csv.reader(io.StringIO(text)))
    for index, header in enumerate(rows[:HEADER_SEARCH_LINES]):
        headers = [str(cell).strip() for cell in header]
        try:
            fmt = find_format(headers)
        except ValueError as exc:
            raise UnsupportedFormat(str(exc)) from exc
        if not fmt:
            continue
        if len(set(h for h in headers if h)) != len([h for h in headers if h]):
            raise UnsupportedFormat("열 이름이 중복되어 은행 명세서를 읽을 수 없습니다")
        transactions, dates = [], []
        try:
            explicit_start, explicit_end = _explicit_period(rows[:index])
            if explicit_start and explicit_start > explicit_end:
                raise ValueError("조회 기간의 시작일이 종료일보다 늦습니다")
            for line_no, values in enumerate(rows[index + 1:], index + 2):
                if not any(v.strip() for v in values):
                    continue
                if len(values) > len(headers) and any(v.strip() for v in values[len(headers):]):
                    raise ValueError(f"{line_no}행의 열 수가 머리글과 다릅니다")
                row = dict(zip(headers, values + [""] * max(0, len(headers) - len(values))))
                row = {k: v.strip() for k, v in row.items()}
                date_value = row.get(fmt.date, "")
                cells = [re.sub(r"\s", "", v) for v in values if v.strip()]
                # 합계가 날짜 열이 아닌 다른 열에 놓인 은행 양식도 있다.
                if (not date_value or re.sub(r"\s", "", date_value) in ("합계", "총계", "소계")) and any(
                    re.match(r"^(?:합계|총계|소계)(?:$|[:：(（])", value) for value in cells
                ):
                    break
                # NH 예시처럼 마지막 행에 한 칸의 긴 안내 문구만 오는 경우.
                if not date_value and line_no == len(rows) and len(cells) == 1 and len(cells[0]) >= 40:
                    break
                try:
                    day = _date(row.get(fmt.date, ""))
                    if fmt.signed_amount:
                        amount = _amount(row.get(fmt.signed_amount, ""))
                        direction = row.get(fmt.direction, "")
                        if direction == "출금" and amount < 0:
                            debit = -amount
                        elif direction == "입금" and amount >= 0:
                            debit = 0
                        else:
                            raise ValueError("입출금 구분과 금액 부호를 확인해 주세요")
                    else:
                        debit, credit = _amount(row.get(fmt.debit, "")), _amount(row.get(fmt.credit, ""))
                        if debit < 0 or credit < 0 or (debit and credit):
                            raise ValueError("입금과 출금 금액을 확인해 주세요")
                    dates.append(day)
                    if not debit:
                        continue
                    merchant = row.get(fmt.merchant, "")
                    if not merchant:
                        raise ValueError("출금 거래의 거래처가 비어 있습니다")
                    pay_type = _payment_type([row.get(c, "") for c in fmt.type_columns])
                    transactions.append(Transaction(day, merchant, debit, pay_type=pay_type))
                except ValueError as exc:
                    raise ValueError(f"{line_no}행: {exc}") from exc
            if not dates:
                if explicit_start and explicit_end:
                    return BankTransactions([], period_start=explicit_start, period_end=explicit_end,
                                            period_basis="reported")
                raise ValueError("거래 내역이 없습니다")
            if explicit_start and (min(dates) < explicit_start or max(dates) > explicit_end):
                raise ValueError("거래 날짜가 명세서에 적힌 조회 기간을 벗어납니다")
            return BankTransactions(transactions, period_start=explicit_start or min(dates),
                                    period_end=explicit_end or max(dates),
                                    period_basis="reported" if explicit_start else "observed")
        except ValueError as exc:
            raise UnsupportedFormat(str(exc)) from exc
    return None
