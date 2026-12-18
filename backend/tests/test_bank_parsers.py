from datetime import date
from datetime import datetime
from io import BytesIO
from pathlib import Path

import pytest

from analysis.parsers import Transaction, UnsupportedFormat, parse_statement


SAMPLES = Path(__file__).resolve().parents[2] / "data" / "bank_formats_v2"
BANKS = ("nh_personal", "nh_business", "shinhan_personal", "shinhan_business", "kb_business",
         "ibk_business", "hana_business", "kakao_document")


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize("variant,expected_count", [("a", 24), ("b", 30)])
def test_bank_samples_extract_only_spending(bank, variant, expected_count):
    path = SAMPLES / f"{bank}_{variant}.csv"
    result = parse_statement(path.name, path.read_bytes())
    assert len(result) == expected_count
    assert not any(tx.merchant == "급여" for tx in result)
    assert all(tx.amount > 0 for tx in result)
    assert any(tx.merchant == "NETFLIX.COM" and tx.amount == 17000 for tx in result)
    assert result.period_start == date(2026, 6, 1)
    assert result.period_end == (date(2026, 11, 22) if variant == "a" else date(2026, 11, 26))
    assert result.period_basis == "observed"


def test_payment_type_only_from_specific_transaction_type_columns():
    lines = [
        "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점",
        "2026-11-01,12:00:00,체크카드,17000,0,NETFLIX.COM,20000,",
        "2026-11-02,12:00:00,자동이체,5000,0,구독,15000,",
        "2026-11-03,12:00:00,전자금융,5000,0,신한카드,10000,",
        "2026-11-04,12:00:00,타행이체,0,5000,급여,15000,",
    ]
    result = parse_statement("bank.csv", "\n".join(lines).encode())
    assert [(t.merchant, t.amount, t.pay_type) for t in result] == [
        ("NETFLIX.COM", 17000, "card"), ("구독", 5000, "transfer"), ("신한카드", 5000, "")]
    assert result.period_end == date(2026, 11, 4)  # 마지막 입금 날짜도 관찰된 기간에 포함


def test_reported_statement_period_is_used_instead_of_last_transaction():
    text = ("조회기간: 2026.11.01 ~ 2026.11.30\n"
            "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점\n"
            "2026-11-03,12:00:00,체크카드,17000,0,NETFLIX.COM,10000,\n")
    result = parse_statement("bank.csv", text.encode())
    assert result == [Transaction(date(2026, 11, 3), "NETFLIX.COM", 17000, pay_type="card")]
    assert (result.period_start, result.period_end, result.period_basis) == (
        date(2026, 11, 1), date(2026, 11, 30), "reported")


@pytest.mark.parametrize("direction,amount", [("입금", "-500"), ("출금", "500"), ("기타", "-500")])
def test_inconsistent_signed_bank_rows_are_rejected(direction, amount):
    text = ("거래일시,구분,거래금액,거래 후 잔액,거래내용(적요),거래기관\n"
            f"2026.11.03 12:30:00,{direction},{amount},10000,상점,\n")
    with pytest.raises(UnsupportedFormat):
        parse_statement("bank.csv", text.encode())


def test_unknown_bank_columns_are_not_guessed():
    text = "거래일자,거래내용,입금,출금\n2026-11-03,상점,0,5000\n"
    with pytest.raises(UnsupportedFormat):
        parse_statement("bank.csv", text.encode())


def test_bank_summary_in_other_column_is_not_a_transaction():
    text = ("거래일시,적요,의뢰인/수취인,입금,출금,거래후잔액,구분,거래점,거래특이사항\n"
            "2026.11.03 12:30:00,체크카드,상점,0,5000,10000,,,\n"
            ",,합계,0,5000,,,,\n")
    assert parse_statement("bank.csv", text.encode()) == [Transaction(date(2026, 11, 3), "상점", 5000, pay_type="card")]


def test_explicit_empty_period_can_be_preserved():
    text = ("조회기간: 2026.11.01 ~ 2026.11.30\n"
            "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점\n")
    result = parse_statement("bank.csv", text.encode())
    assert result == [] and result.period_end == date(2026, 11, 30)


def test_deposit_only_filter_is_not_treated_as_full_coverage():
    text = ("조회기간: 2026.11.01 ~ 2026.11.30\n조회구분: 입금만\n"
            "거래일자,거래시간,적요,출금(원),입금(원),내용,잔액(원),거래점\n"
            "2026-11-20,12:00:00,입금,0,100000,급여,110000,\n")
    with pytest.raises(UnsupportedFormat) as exc:
        parse_statement("bank.csv", text.encode())
    assert "입금만" in exc.value.reason


def test_xlsx_bank_statement_reads_dates_and_numeric_cells():
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["조회기간: 2026.11.01 ~ 2026.11.30"])
    sheet.append(["거래일자", "거래시간", "적요", "출금(원)", "입금(원)", "내용", "잔액(원)", "거래점"])
    sheet.append([datetime(2026, 11, 3), "12:00:00", "체크카드", 17000, 0, "NETFLIX.COM", 10000, ""])
    sheet.append([datetime(2026, 11, 20), "12:00:00", "입금", 0, 100000, "급여", 110000, ""])
    output = BytesIO()
    book.save(output)
    result = parse_statement("bank.xlsx", output.getvalue())
    assert result == [Transaction(date(2026, 11, 3), "NETFLIX.COM", 17000, pay_type="card")]
    assert result.period_end == date(2026, 11, 30)


def test_xlsx_rejects_multiple_matching_sheets():
    from openpyxl import Workbook

    book = Workbook()
    header = ["이용일", "가맹점명", "이용금액"]
    book.active.append(header)
    book.active.append(["2026.11.03", "NETFLIX.COM", 17000])
    book.create_sheet().append(header)
    output = BytesIO()
    book.save(output)
    with pytest.raises(UnsupportedFormat, match="지원하지 않는 명세서 형식") as exc:
        parse_statement("bank.xlsx", output.getvalue())
    assert "여러 시트" in exc.value.reason


@pytest.mark.parametrize("filename", ["broken.xls", "broken.xlsx"])
def test_broken_spreadsheet_is_rejected(filename):
    with pytest.raises(UnsupportedFormat):
        parse_statement(filename, b"not an excel file")
