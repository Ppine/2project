"""반복 결제 탐지.

1. (정제된 가맹점, 금액) 이 같은 거래를 묶고, 간격이 월(28~31일)·연(335~370일)로 일정하면 반복 구간으로 본다.
   주기 사이에 끼어든 같은 금액의 일회성 결제는 반복 구간에서 빼되, 반복 결제보다 훨씬 적을 때만 허용한다.
2. 직접 결제 가맹점은 같은 가맹점의 반복 구간이 이어지면 하나의 구독으로 합친다 (요금 인상·요금제 변경).
   PG사·앱마켓은 한 가맹점 표기 아래 여러 서비스가 섞이므로 합치지 않는다.

금액은 정확히 같아야 같은 묶음으로 본다. 원화 구독료는 매달 같은 금액이 찍히고,
일반 소비의 우연한 금액 근접을 구독으로 오인하지 않기 위해서다.
3. 예외: 해외 결제(통화 열이 있거나 영문으로만 된 직접 결제 가맹점)는 환율 때문에 원화 청구액이 매달 달라진다.
   1번에서 구독으로 잡히지 않은 해외 결제는 금액이 중앙값의 ±10% 안이고 월·연 간격이 이어지면
   (3회 이상, 해외 결제는 승인일이 밀려 월 간격을 24~37일까지 허용) 금액이 달라도 한 구독으로 묶는다. 이렇게 묶은 구독은 금액 변경 알림을 만들지 않는다.
"""

import calendar
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from .clean import MerchantInfo, describe_merchant
from .parsers import Transaction

CYCLES = {
    "monthly": (28, 31),
    "yearly": (335, 370),
}
MIN_CHARGES = 2
# 같은 가맹점·금액 결제가 이보다 많으면 구독이 아니라 일상 소비(매일 사는 커피 등)이거나 악의적으로 부풀린 파일이다.
# find_cycle 이 건수의 제곱에 비례해 느려져서, 큰 묶음은 계산하지 않고 건너뛴다. 1년 매일 결제(365건)까지 허용.
MAX_GROUP_SIZE = 400
MAX_EXTRA_RATIO = 3  # 반복 결제 3건당 끼어든 결제 1건까지
# 해외 결제는 승인일이 며칠씩 밀려 기록되어(24~36일 간격이 섞인다) 월 간격을 넓힌다
FOREIGN_CYCLES = {"monthly": (24, 37), "yearly": (335, 370)}
FOREIGN_TOLERANCE = 0.10  # 해외 결제의 금액 허용 범위 (중앙값 기준). planning.md 외화 결제 항목
FOREIGN_MIN_CHARGES = 3  # 금액이 달라도 묶는 만큼 우연을 줄이려고 3회부터


@dataclass
class Recurring:
    merchant: MerchantInfo
    raw_merchant: str
    cycle: str
    charges: list[Transaction] = field(default_factory=list)
    variable_amount: bool = False  # 환율로 금액이 매달 달라지는 해외 결제 (금액 변경 알림을 만들지 않는다)

    @property
    def amount(self) -> int:
        return self.charges[-1].amount

    @property
    def last_date(self) -> date:
        return self.charges[-1].date

    @property
    def next_date(self) -> date:
        return add_months(self.last_date, 1 if self.cycle == "monthly" else 12)

    @property
    def monthly_amount(self) -> int:
        return self.amount if self.cycle == "monthly" else round(self.amount / 12)

    @property
    def charge_list(self) -> list[dict]:
        """실제로 결제된 날짜와 금액 (구독료 추이 그래프·결제 내역용, 오래된 순)."""
        return [{"date": tx.date.isoformat(), "amount": tx.amount} for tx in self.charges]

    @property
    def price_history(self) -> list[dict]:
        if self.variable_amount and self.charges:  # 매달 흔들리는 금액은 요금 변경이 아니다
            return [{"since": self.charges[0].date.isoformat(), "amount": self.charges[0].amount}]
        history = []
        for tx in self.charges:
            if not history or history[-1]["amount"] != tx.amount:
                history.append({"since": tx.date.isoformat(), "amount": tx.amount})
        return history


def detect_subscriptions(transactions: list[Transaction]) -> list[Recurring]:
    groups = defaultdict(list)
    for tx in transactions:
        groups[(describe_merchant(tx.merchant).cleaned, tx.amount)].append(tx)

    segments = []
    for txs in groups.values():
        if len(txs) > MAX_GROUP_SIZE:
            continue
        txs.sort(key=lambda t: t.date)
        found = find_cycle(txs)
        if found:
            cycle, charges = found
            segments.append(Recurring(describe_merchant(charges[0].merchant), charges[-1].merchant, cycle, charges))

    segments += _detect_foreign(transactions, {id(tx) for seg in segments for tx in seg.charges})
    return sorted(_merge_price_changes(segments), key=lambda r: r.charges[0].date)


def _is_foreign(tx: Transaction) -> bool:
    """해외 결제로 볼 만한 거래: 명세서에 통화가 있거나, 직접 결제 가맹점이 영문으로만 적혀 있다."""
    if tx.foreign_currency:
        return True
    info = describe_merchant(tx.merchant)
    if info.intermediary:  # PG사·앱마켓은 원화로 정해진 요금이라 대상이 아니다
        return False
    return bool(re.search(r"[A-Z]", info.cleaned)) and not re.search(r"[가-힣]", info.cleaned)


def _detect_foreign(transactions: list[Transaction], used: set[int]) -> list[Recurring]:
    """정확한 금액 묶음에서 빠진 해외 결제를 금액 범위(±10%)로 묶는다."""
    groups = defaultdict(list)
    for tx in transactions:
        if id(tx) not in used and tx.amount > 0 and _is_foreign(tx):
            groups[describe_merchant(tx.merchant).cleaned].append(tx)

    segments = []
    for txs in groups.values():
        if len(txs) > MAX_GROUP_SIZE:
            continue
        median = statistics.median(tx.amount for tx in txs)
        near = sorted((tx for tx in txs if abs(tx.amount - median) <= median * FOREIGN_TOLERANCE),
                      key=lambda t: t.date)
        found = find_cycle(near, FOREIGN_CYCLES)
        if found and len(found[1]) >= FOREIGN_MIN_CHARGES:
            cycle, charges = found
            segments.append(Recurring(describe_merchant(charges[0].merchant), charges[-1].merchant, cycle, charges,
                                      variable_amount=True))
    return segments


def find_cycle(txs: list[Transaction], cycles: dict = CYCLES) -> tuple[str, list[Transaction]] | None:
    """정렬된 거래에서 일정한 주기로 이어지는 가장 긴 결제 사슬과 그 주기.

    예: 매월 26일 결제 사이의 29일 결제 한 건은 사슬에서 빠진다. 끼어든 결제가 많으면(매일 사는 커피처럼)
    우연히 한 달 간격인 두 건을 구독으로 오인하지 않도록 None.
    """
    for cycle, (low, high) in cycles.items():
        best: list[Transaction] = []
        for start in range(len(txs)):
            chain = [txs[start]]
            for tx in txs[start + 1:]:
                gap = (tx.date - chain[-1].date).days
                if low <= gap <= high:
                    chain.append(tx)
                elif gap > high:
                    break
            if len(chain) > len(best):
                best = chain
        extras = len(txs) - len(best)
        if len(best) >= MIN_CHARGES and extras * MAX_EXTRA_RATIO <= len(best):
            return cycle, best
    return None


def cycle_of(txs: list[Transaction]) -> str | None:
    """정렬된 거래들이 일정한 주기로 반복되면 그 주기를, 아니면 None."""
    if len(txs) < MIN_CHARGES:
        return None
    gaps = [(b.date - a.date).days for a, b in zip(txs, txs[1:])]
    for cycle, (low, high) in CYCLES.items():
        if all(low <= g <= high for g in gaps):
            return cycle
    return None


def _merge_price_changes(segments: list[Recurring]) -> list[Recurring]:
    by_merchant = defaultdict(list)
    merged = []
    for seg in segments:
        if seg.merchant.intermediary:
            merged.append(seg)
        else:
            by_merchant[seg.merchant.cleaned].append(seg)

    for segs in by_merchant.values():
        segs.sort(key=lambda s: s.charges[0].date)
        current = segs[0]
        for seg in segs[1:]:
            joined = current.charges + seg.charges
            if seg.cycle == current.cycle and cycle_of(joined) == current.cycle:
                current = Recurring(current.merchant, seg.raw_merchant, current.cycle, joined,
                                      current.variable_amount or seg.variable_amount)
            else:
                merged.append(current)
                current = seg
        merged.append(current)
    return merged


def add_months(d: date, months: int) -> date:
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))
