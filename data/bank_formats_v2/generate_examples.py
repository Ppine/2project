"""공개 금융사 엑셀 샘플의 표 구조를 참고해 가상 CSV를 만든다.

원본 파일이나 원본의 실제 거래·계좌 정보는 사용하지 않는다. 이 파일은 엑셀 형식 변환기가 아니다.
"""
import csv
from datetime import datetime
from pathlib import Path

OUT = Path(__file__).resolve().parent

# (머리글 행, 열, 참고 샘플). 빈 첫 열도 공개된 농협 개인 샘플에서 관찰됨.
PROFILES = {
    "nh_personal": (8, ["", "순번", "거래일시", "출금금액", "입금금액", "거래후잔액", "거래내용", "거래기록사항", "거래점", "이체메모"]),
    "nh_business": (10, ["구분", "거래일자", "출금금액(원)", "입금금액(원)", "거래 후 잔액(원)", "거래내용", "거래기록사항", "거래점", "거래시간", "이체메모"]),
    "shinhan_personal": (7, ["거래일자", "거래시간", "적요", "출금(원)", "입금(원)", "내용", "잔액(원)", "거래점"]),
    "shinhan_business": (1, ["거래일시", "적요", "입금액", "출금액", "내용", "잔액", "거래점명", "입금인코드"]),
    "kb_business": (7, ["No", "거래일시", "의뢰인/수취인", "출금액(원)", "입금액(원)", "잔액(원)", "출금계좌메모", "적요", "처리점", "구분"]),
    "ibk_business": (6, ["거래일자", "은행", "계좌번호", "적요1", "입금", "출금", "잔액", "비고", "연동계좌", "취급지점"]),
    "hana_business": (7, ["거래일시", "적요", "의뢰인/수취인", "입금", "출금", "거래후잔액", "구분", "거래점", "거래특이사항"]),
    # 이 두 양식은 엑셀 원본이 아니라 공개된 거래내역서 및 프로젝트 기록을 참고했다.
    "kakao_document": (1, ["거래일시", "구분", "거래금액", "거래 후 잔액", "거래내용(적요)", "거래기관"]),
    "hyundai_card": (1, ["이용일", "가맹점명", "이용금액"]),
}


def transactions(scenario):
    balance = 1_000_000
    result = []
    for month in range(6, 12):
        netflix = 13500 if scenario == "b" and month < 9 else 17000
        events = [(1, "급여", 1_800_000, "입금", "입금"), (3, "NETFLIX.COM", netflix, "출금", "체크카드"),
                  (8, "가상 카페", 4500 + month * 100, "출금", "체크카드"),
                  (15, "GOOGLE*YOUTUBE", 14900, "출금", "체크카드"),
                  (22, "PAYPAL *SPOTIFY", 11990, "출금", "전자금융")]
        if scenario == "b":
            events.append((26, "NICE페이", 9900, "출금", "자동이체"))
        for day, name, amount, direction, kind in events:
            balance += amount if direction == "입금" else -amount
            result.append({"date": datetime(2026, month, day, 12, 30), "name": name, "amount": amount,
                           "in": amount if direction == "입금" else 0,
                           "out": amount if direction == "출금" else 0,
                           "direction": direction, "kind": kind, "balance": balance})
    return list(reversed(result))


def row_for(profile, index, tx):
    d = tx["date"]
    stamp = d.strftime("%Y.%m.%d %H:%M:%S")
    name, debit, credit, balance = tx["name"], tx["out"], tx["in"], tx["balance"]
    kind = tx["kind"]
    if profile == "nh_personal":
        kind = "NH체크" if kind == "체크카드" else kind
        return ["", index, d.strftime("%Y/%m/%d\n%H:%M:%S"), debit or "", credit or "", balance, kind, name, "", ""]
    if profile == "nh_business":
        kind = "NH체크" if kind == "체크카드" else kind
        return [index, d.strftime("%Y/%m/%d"), debit or "", credit or "", balance, kind, name, "", d.strftime("%H:%M:%S"), ""]
    if profile == "shinhan_personal":
        return [d.strftime("%Y-%m-%d"), d.strftime("%H:%M:%S"), kind, debit, credit, name, balance, ""]
    if profile == "shinhan_business":
        return [stamp, kind, credit, debit, name, balance, "", ""]
    if profile == "kb_business":
        return [index, stamp, name, debit, credit, balance, "", kind, "", ""]
    if profile == "ibk_business":
        return [d.strftime("%Y-%m-%d"), "IBK기업은행", "", name, credit, debit, balance, "", "", ""]
    if profile == "hana_business":
        return [stamp, kind, name, credit, debit, balance, "", "", ""]
    if profile == "kakao_document":
        return [stamp, tx["direction"], credit or -debit, balance, name, ""]
    if profile == "hyundai_card":
        return [d.strftime("%Y.%m.%d"), name, tx["amount"]]
    raise ValueError(profile)


def main():
    for profile, (header_row, headers) in PROFILES.items():
        for scenario in ("a", "b"):
            output = OUT / f"{profile}_{scenario}.csv"
            with output.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                # 내용은 가상 표시와 공백으로 대체한다. 원본 서식·계좌 정보는 복사하지 않는다.
                if header_row > 1:
                    writer.writerow(["가상 거래내역 예시 (실제 은행 발급 문서 아님)"])
                    writer.writerows([[] for _ in range(header_row - 2)])
                writer.writerow(headers)
                rows = [t for t in transactions(scenario) if profile != "hyundai_card" or t["out"]]
                for index, tx in enumerate(rows, 1):
                    writer.writerow(row_for(profile, index, tx))


if __name__ == "__main__":
    main()
