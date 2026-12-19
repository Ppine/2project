"""명세서 파일을 공통 스키마(Transaction)로 바꾼다.

CSV 포맷은 FORMATS 에 헤더 매핑으로 등록한다. 매핑에 없는 컬럼(이용카드·결제수단 등)은
읽지 않으므로 카드번호·계좌번호는 저장 단계까지 넘어가지 않는다.
이미지(은행·카드앱 캡처)는 image_reader(Gemini)가 읽은 날짜·내용·금액만 받는다.
"""

import csv
import io
import re
from zipfile import BadZipFile, ZipFile
from dataclasses import dataclass
from datetime import date, datetime

UNSUPPORTED_MESSAGE = "지원하지 않는 명세서 형식입니다"
# 올릴 수 있는 파일의 한도. 은행 CSV·엑셀 1년치는 1MB 안쪽이고, 휴대폰 캡처 이미지도 10MB 를 넘지 않는다.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TRANSACTIONS = 20000  # 한 파일의 거래 수. 개인 1~2년치 카드 내역보다 훨씬 크다
MAX_UNZIPPED_BYTES = 60 * 1024 * 1024  # xlsx 는 zip 이라, 작은 파일이 거대하게 풀리는 압축 폭탄을 막는다

# 공통 필드 -> 명세서 헤더
FORMATS = {
    "demo_card": {
        "date": "이용일자",
        "merchant": "가맹점명",
        "amount": "이용금액",
        "approval_no": "승인번호",
    },
    # 카드 결제와 계좌이체가 한 파일에 섞인 지출 내역 (가계부 앱 내보내기 형태)
    "card_and_transfer": {
        "date": "거래일자",
        "merchant": "내용",
        "amount": "금액",
        "pay_type": "구분",  # 카드결제 | 계좌이체 | 자동이체. 계좌번호가 아니라 결제 유형이라 저장해도 된다
    },
    # 현대카드 이용내역: 제목·안내 줄이 위에 있고 머리글은 몇 줄 아래에 있다. 카드번호 열은 읽지 않는다
    "hyundai_card": {
        "date": "이용일",
        "merchant": "가맹점명",
        "amount": "이용금액",
    },
}
SUMMARY_LABELS = ("합계", "총계", "소계")  # 날짜 칸에 이 글자가 있으면 합계 행 (공백은 무시: "합 계")
HEADER_SEARCH_LINES = 20  # 카드사 파일은 머리글 위에 제목·안내 줄이 있어서, 앞쪽 이 줄 수 안에서 머리글을 찾는다
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".heic": "image/heic",
}
REQUIRED_FIELDS = ("date", "merchant", "amount")
# 해외 결제의 원래 금액·통화. 명세서에 있으면 읽고, 없어도 된다 (어느 형식이든 같은 머리글을 찾는다)
FOREIGN_AMOUNT_HEADERS = ("외화금액", "해외이용금액", "외화 금액", "현지금액")
FOREIGN_CURRENCY_HEADERS = ("통화", "통화코드", "현지통화")
CURRENCY_SYMBOLS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "￥": "JPY"}
CURRENCY_CODES = {"USD", "EUR", "GBP", "JPY", "CNY", "AUD", "CAD", "SGD", "HKD"}


class UnsupportedFormat(Exception):
    def __init__(self, reason=""):
        super().__init__(UNSUPPORTED_MESSAGE)
        self.reason = reason


@dataclass(frozen=True)
class Transaction:
    date: date
    merchant: str
    amount: int
    approval_no: str = ""
    pay_type: str = ""  # "card" | "transfer" | "" (명세서에 구분 열이 없으면 알 수 없음)
    foreign_amount: float | None = None  # 해외 결제의 현지 금액 (예: 20.0). 원화 청구액은 amount
    foreign_currency: str = ""  # 현지 통화 코드 (USD 등)


def parse_foreign(amount_text: str, currency_text: str = "") -> tuple[float | None, str]:
    """"$20.00", "USD 20.00", "20.00"+통화열 등을 (20.0, "USD")로. 읽을 수 없거나 원화면 (None, "")."""
    text = (amount_text or "").strip().upper().replace(",", "")
    if not text:
        return None, ""
    currency = (currency_text or "").strip().upper()
    for symbol, code in sorted(CURRENCY_SYMBOLS.items(), key=lambda kv: -len(kv[0])):
        if symbol in text:
            currency, text = code, text.replace(symbol, "")
            break
    for code in CURRENCY_CODES:
        if code in text:
            currency, text = code, text.replace(code, "")
    text = text.strip()
    if not re.fullmatch(r"\d+(\.\d+)?", text) or currency not in CURRENCY_CODES:
        return None, ""
    value = float(text)
    return (value, currency) if value > 0 else (None, "")


def _row_foreign(row: dict) -> tuple[float | None, str]:
    amount = next((row[h] for h in FOREIGN_AMOUNT_HEADERS if row.get(h)), "")
    currency = next((row[h] for h in FOREIGN_CURRENCY_HEADERS if row.get(h)), "")
    return parse_foreign(amount, currency)


def _pay_type(value: str) -> str:
    if "이체" in value:
        return "transfer"
    if "카드" in value:
        return "card"
    return ""


def parse_statement(filename: str, data: bytes, image_reader=None) -> list[Transaction]:
    """명세서 파일을 거래 목록으로 읽는다. 크기·거래 수 한도를 넘거나 읽을 수 없으면 UnsupportedFormat."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise UnsupportedFormat(f"파일이 너무 큽니다. {MAX_UPLOAD_BYTES // (1024 * 1024)}MB 이하로 올려 주세요")
    try:
        transactions = _parse_statement(filename, data, image_reader)
    except csv.Error as exc:  # 칸 하나가 128KB 를 넘는 등 CSV 로 읽을 수 없는 파일
        raise UnsupportedFormat("CSV 파일을 읽지 못했습니다. 파일 형식을 확인해 주세요") from exc
    if len(transactions) > MAX_TRANSACTIONS:
        raise UnsupportedFormat(f"거래가 너무 많습니다. {MAX_TRANSACTIONS:,}건 이하로 나눠 올려 주세요")
    return transactions


def _parse_statement(filename: str, data: bytes, image_reader=None) -> list[Transaction]:
    """image_reader(data, mime_type) -> [{"date", "merchant", "amount"}]: 캡처 이미지에서 지출만 뽑는다."""
    suffix = "." + filename.lower().rpartition(".")[2]
    if suffix in IMAGE_TYPES:
        return _parse_image(data, IMAGE_TYPES[suffix], image_reader)
    if suffix in (".xlsx", ".xls"):
        return _parse_spreadsheet(suffix, data)
    if suffix != ".csv":
        raise UnsupportedFormat("CSV·엑셀 또는 이미지 파일만 지원합니다")

    text = _decode(data)
    # 확인된 은행 명세서는 입금·출금 분리와 거래일시 등을 별도로 처리한다.
    from .bank_parsers import parse_bank_csv
    bank_transactions = parse_bank_csv(text)
    if bank_transactions is not None:
        return bank_transactions
    header_index = _find_header_line(text)
    reader = csv.DictReader(io.StringIO(text))
    for _ in range(header_index):  # 머리글 위의 제목·안내 줄은 건너뛴다
        next(reader.reader)
    headers = [h.strip() for h in (reader.fieldnames or [])]
    mapping = _detect_format(headers)

    transactions = []
    for row in reader:
        if None in row:  # 헤더보다 칸이 많은 행 (따옴표 없이 쉼표가 들어간 금액 등)
            raise UnsupportedFormat(f"{reader.line_num}번째 줄의 칸 수가 머리글과 다릅니다")
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if not any(row.values()):
            continue
        if re.sub(r"\s", "", row.get(mapping["date"], "")) in SUMMARY_LABELS:
            break  # 카드사 파일 끝의 합계 행: 이 줄부터는 거래가 아니다
        try:
            foreign_amount, foreign_currency = _row_foreign(row)
            transactions.append(
                Transaction(
                    date=_parse_date(row[mapping["date"]]),
                    merchant=row[mapping["merchant"]],
                    amount=_parse_amount(row[mapping["amount"]]),
                    approval_no=row.get(mapping.get("approval_no", ""), ""),
                    pay_type=_pay_type(row.get(mapping.get("pay_type", ""), "")),
                    foreign_amount=foreign_amount,
                    foreign_currency=foreign_currency,
                )
            )
        except ValueError as e:
            raise UnsupportedFormat(f"{reader.line_num}행을 읽을 수 없습니다: {e}") from e

    if not transactions:
        raise UnsupportedFormat("거래 내역이 없습니다")
    return transactions


def _parse_spreadsheet(suffix: str, data: bytes) -> list[Transaction]:
    """거래 표가 있는 시트 하나를 찾아 CSV와 같은 파서로 전달한다."""
    from .bank_parsers import find_format

    def text(value):
        if value is None:
            return ""
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S") if value.time() != datetime.min.time() else value.strftime("%Y-%m-%d")
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value).replace("\x00", "").strip()

    if suffix == ".xlsx":
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                unzipped = sum(info.file_size for info in archive.infolist())
        except BadZipFile as exc:
            raise UnsupportedFormat("엑셀 파일을 읽지 못했습니다. 파일 형식을 확인해 주세요") from exc
        if unzipped > MAX_UNZIPPED_BYTES:
            raise UnsupportedFormat("엑셀 파일이 너무 큽니다. 기간을 나눠 올려 주세요")

    try:
        if suffix == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            try:
                sheets = [[[text(v) for v in row] for row in sheet.iter_rows(values_only=True)]
                          for sheet in workbook.worksheets]
            finally:
                workbook.close()
        else:
            import xlrd

            workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
            try:
                sheets = []
                for sheet in workbook.sheets():
                    rows = []
                    for row_index in range(sheet.nrows):
                        row = []
                        for cell in sheet.row(row_index):
                            value = xlrd.xldate.xldate_as_datetime(cell.value, workbook.datemode) if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                            row.append(text(value))
                        rows.append(row)
                    sheets.append(rows)
            finally:
                workbook.release_resources()
    except (ValueError, OSError, BadZipFile, KeyError, ImportError) as exc:
        raise UnsupportedFormat("엑셀 파일을 읽지 못했습니다. 파일 형식을 확인해 주세요") from exc
    except Exception as exc:
        # 엑셀 라이브러리는 손상된 파일에 여러 종류의 예외를 사용한다.
        raise UnsupportedFormat("엑셀 파일을 읽지 못했습니다. 파일 형식을 확인해 주세요") from exc

    matches = []
    for rows in sheets:
        for header in rows[:HEADER_SEARCH_LINES]:
            names = [v.strip() for v in header]
            try:
                bank = find_format(names)
            except ValueError as exc:
                raise UnsupportedFormat(str(exc)) from exc
            if bank or any(all(mapping[field] in names for field in REQUIRED_FIELDS) for mapping in FORMATS.values()):
                matches.append(rows)
                break
    if not matches:
        raise UnsupportedFormat("지원하는 명세서 머리글을 찾지 못했습니다")
    if len(matches) > 1:
        raise UnsupportedFormat("여러 시트에 거래내역이 있습니다. 하나의 시트만 담아 다시 올려 주세요")
    output = io.StringIO(newline="")
    csv.writer(output).writerows(matches[0])
    return parse_statement("statement.csv", output.getvalue().encode("utf-8"))


def _parse_image(data: bytes, mime_type: str, image_reader) -> list[Transaction]:
    if image_reader is None:
        raise UnsupportedFormat("이미지 명세서를 읽으려면 서버에 GEMINI_API_KEY 가 필요합니다")
    rows = image_reader(data, mime_type)
    if rows is None:
        raise UnsupportedFormat("이미지를 읽지 못했습니다. 잠시 뒤 다시 시도해 주세요")
    transactions = []
    for row in rows:
        try:
            amount = _parse_amount(str(row["amount"]))
            if amount <= 0:  # 입금·환불은 지출 분석 대상이 아니다
                continue
            foreign_amount, foreign_currency = parse_foreign(str(row.get("foreign_amount") or ""),
                                                             str(row.get("foreign_currency") or ""))
            transactions.append(Transaction(date=_parse_date(str(row["date"])), merchant=str(row["merchant"]).strip(),
                                            amount=amount, foreign_amount=foreign_amount,
                                            foreign_currency=foreign_currency))
        except (KeyError, ValueError):
            continue  # 잘못 읽힌 한 줄 때문에 전체를 버리지 않는다
    if not transactions:
        raise UnsupportedFormat("이미지에서 결제 내역을 찾지 못했습니다")
    return transactions


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFormat("인코딩을 읽을 수 없습니다")


def _find_header_line(text: str) -> int:
    """필수 컬럼이 모두 있는 첫 줄의 위치(0부터). 앞쪽 HEADER_SEARCH_LINES 줄에 없으면 0 (기존처럼 첫 줄)."""
    for index, cells in enumerate(csv.reader(io.StringIO(text))):
        if index >= HEADER_SEARCH_LINES:
            break
        stripped = [c.strip() for c in cells]
        if any(all(mapping[f] in stripped for f in REQUIRED_FIELDS) for mapping in FORMATS.values()):
            return index
    return 0


def _detect_format(headers: list[str]) -> dict:
    for mapping in FORMATS.values():
        if all(mapping[field] in headers for field in REQUIRED_FIELDS):
            return mapping
    raise UnsupportedFormat("필수 컬럼(이용일자·가맹점명·이용금액, 이용일·가맹점명·이용금액 또는 거래일자·내용·금액)이 없습니다")


def _parse_date(value: str) -> date:
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"날짜 형식 오류: {value!r}")


def _parse_amount(value: str) -> int:
    cleaned = re.sub(r"[,\s원]", "", value)
    if not re.fullmatch(r"-?\d+", cleaned):
        raise ValueError(f"금액 형식 오류: {value!r}")
    return int(cleaned)
