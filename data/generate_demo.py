"""데모 카드 명세서와 정답 라벨을 만든다.

    python data/generate_demo.py

출력:
    data/demo_card_2026.csv       카드사 명세서 포맷 (이용일자, 이용카드, 가맹점명, 이용금액, 승인번호), 2026-05 ~ 10 (6개월)
    data/demo_labels.csv          승인번호별 실제 서비스명과 구독 여부
    data/demo_card_1year.csv      같은 포맷, 2025-11 ~ 2026-10 (12개월)
    data/demo_labels_1year.csv    1년치 정답 라벨
"""

import calendar
import csv
import random
from datetime import date
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
SEED = 2026
CARD = "본인 9410-12**-****-3381"
MONTHS = [(2026, m) for m in (5, 6, 7, 8, 9, 10)]
LAST_DAY = date(2026, 10, 28)
YEAR_MONTHS = [(2025, 11), (2025, 12)] + [(2026, m) for m in range(1, 11)]

# (가맹점 표기, 실제 서비스, 결제일, [(시작월, 금액), ...], 첫 결제월)
# 금액은 docs/service fee modified.csv 의 실제 요금이다. 월은 2026년 기준이고, (연, 월)로도 적을 수 있다.
SUBSCRIPTIONS = [
    ("토스페이먼츠", "YouTube Premium", 15, [(5, 14900)], 5),
    ("NETFLIX.COM", "Netflix", 3, [(5, 13500), (8, 17000)], 5),  # 8월 요금제 인상
    ("PAYPAL *SPOTIFY", "Spotify", 22, [(5, 11990)], 5),
    ("APPLE.COM/BILL", "iCloud+", 8, [(5, 4400)], 5),
    ("쿠팡(와우멤버십)", "Coupang Wow", 11, [(5, 7890)], 5),
    ("NICE페이", "Disney+", 26, [(5, 9900)], 5),
    ("GOOGLE*SPEAK", "Speak", 20, [(9, 29000)], 9),  # 8월 무료체험 후 9월 첫 결제
    ("네이버플러스멤버십", "Naver Plus Membership", 1, [(5, 4900)], 5),
]

# 1년치: 11월부터 이미 구독 중이었다는 설정. Netflix 인상(8월)과 Speak 첫 결제(9월)는 그대로 둔다.
YEAR_SUBSCRIPTIONS = [
    ("토스페이먼츠", "YouTube Premium", 15, [((2025, 11), 14900)], (2025, 11)),
    ("NETFLIX.COM", "Netflix", 3, [((2025, 11), 13500), ((2026, 8), 17000)], (2025, 11)),
    ("PAYPAL *SPOTIFY", "Spotify", 22, [((2025, 11), 11990)], (2025, 11)),
    ("APPLE.COM/BILL", "iCloud+", 8, [((2025, 11), 4400)], (2025, 11)),
    ("쿠팡(와우멤버십)", "Coupang Wow", 11, [((2025, 11), 7890)], (2025, 11)),
    ("NICE페이", "Disney+", 26, [((2025, 11), 9900)], (2025, 11)),
    ("GOOGLE*SPEAK", "Speak", 20, [((2026, 9), 29000)], (2026, 9)),
    ("네이버플러스멤버십", "Naver Plus Membership", 1, [((2025, 11), 4900)], (2025, 11)),
]

# (가맹점 표기, 최소 금액, 최대 금액, 월 평균 횟수)
NOISE = [
    ("GS25 서울대점", 1200, 12000, 4),
    ("CU 봉천역점", 1000, 9000, 3),
    ("스타벅스 서울대입구역점", 4500, 13000, 3),
    ("김밥천국 낙성대점", 4000, 11000, 2),
    ("배달의민족", 13000, 32000, 2),
    ("올리브영 서울대입구점", 8000, 45000, 1),
    ("쿠팡", 9000, 60000, 2),
    ("다이소 봉천점", 2000, 15000, 1),
    ("토스페이먼츠", 5000, 50000, 1),  # 쇼핑몰 단건 결제
    ("KG이니시스", 6000, 40000, 1),
]

# UAT 시나리오 2- : 반복되지 않는 PG사 결제
FIXED_NOISE = [("KG이니시스", date(2026, 9, 7), 23170, "온라인 쇼핑몰")]


def _ym(value):
    return value if isinstance(value, tuple) else (2026, value)


def build_rows(months=MONTHS, subscriptions=SUBSCRIPTIONS):
    rng = random.Random(SEED)
    rows = []  # (date, merchant, amount, service, is_subscription)

    for merchant, service, day, prices, first_month in subscriptions:
        for month in months:
            if month < _ym(first_month):
                continue
            charged = date(month[0], month[1], day)
            if charged > LAST_DAY:
                continue
            amount = [p for start, p in prices if _ym(start) <= month][-1]
            rows.append((charged, merchant, amount, service, True))

    # 같은 가맹점·같은 금액이 두 번 나오면 반복 결제로 오인될 수 있어 피한다.
    used = {(m, a) for _, m, a, _, _ in rows}
    for merchant, charged, amount, service in FIXED_NOISE:
        rows.append((charged, merchant, amount, service, False))
        used.add((merchant, amount))

    for merchant, low, high, per_month in NOISE:
        for year, month in months:
            for _ in range(rng.randint(max(0, per_month - 1), per_month + 1)):
                day = rng.randint(1, calendar.monthrange(year, month)[1])
                charged = date(year, month, day)
                if charged > LAST_DAY:
                    continue
                while True:
                    amount = rng.randrange(low, high, 10)
                    if (merchant, amount) not in used:
                        break
                used.add((merchant, amount))
                rows.append((charged, merchant, amount, merchant, False))

    rows.sort(key=lambda r: (r[0], r[1]))
    return rows


def write(rows, statement_path, labels_path):
    with open(statement_path, "w", newline="", encoding="utf-8-sig") as f:
        statement = csv.writer(f)
        statement.writerow(["이용일자", "이용카드", "가맹점명", "이용금액", "승인번호"])
        with open(labels_path, "w", newline="", encoding="utf-8") as g:
            labels = csv.writer(g)
            labels.writerow(["승인번호", "서비스", "구독여부"])
            for i, (charged, merchant, amount, service, is_sub) in enumerate(rows, start=1):
                approval = f"{30000000 + i * 7919 % 9000000:08d}"
                statement.writerow([charged.isoformat(), CARD, merchant, f"{amount:,}", approval])
                labels.writerow([approval, service, "Y" if is_sub else "N"])
    print(f"{len(rows)} rows -> {statement_path}")


def main():
    write(build_rows(), OUT_DIR / "demo_card_2026.csv", OUT_DIR / "demo_labels.csv")
    write(
        build_rows(YEAR_MONTHS, YEAR_SUBSCRIPTIONS),
        OUT_DIR / "demo_card_1year.csv",
        OUT_DIR / "demo_labels_1year.csv",
    )


if __name__ == "__main__":
    main()
