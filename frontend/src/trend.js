// 구독료 추이 계산 (소비 분석 페이지). 화면과 떼어 둔 순수 함수라 따로 확인하기 쉽다.

export const itemKey = (sub) => `${sub.merchant}-${sub.amount}`;

const monthOf = (iso) => iso.slice(0, 7);
const nextMonth = (month) => {
  const [y, m] = month.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
};
const daysBetween = (from, to) => (Date.parse(to) - Date.parse(from)) / 86400000;
const perMonth = (sub, amount) => (sub.cycle === "yearly" ? Math.round(amount / 12) : amount);

// 구독 하나의 월별 금액(월 환산). 결제가 시작되기 전이나 끊긴 뒤는 null.
function monthlyValues(sub, months, periodStart, continues) {
  const charges = sub.charges;
  const first = charges[0];
  // 명세서가 시작되고 한 주기 안에 처음 찍힌 결제는 새로 시작한 게 아니라 원래 쓰던 구독으로 본다
  const cycleDays = sub.cycle === "yearly" ? 366 : 31;
  const from = daysBetween(periodStart, first.date) <= cycleDays ? months[0] : monthOf(first.date);
  // 아직 쓰는 구독은 이번 달 결제일 전이어도 이어지는 것으로 본다
  let to = monthOf(charges.at(-1).date);
  if (continues) to = months.at(-1);
  else if (sub.cycle === "yearly") for (let i = 0; i < 11; i += 1) to = nextMonth(to);
  return months.map((month) => {
    if (month < from || month > to) return null;
    const paid = charges.filter((c) => monthOf(c.date) <= month).at(-1) ?? first;
    return perMonth(sub, paid.amount);
  });
}

// { months: ["2025-11", …], items: [{ sub, key, values }] }. 결제 내역이 없는 구독(직접 추가·무료 체험)은 뺀다.
export function buildTrend(subscriptions, { periodStart, asOf, continues }) {
  const subs = subscriptions.filter((s) => s.kind !== "fixed" && !s.trial && s.charges?.length);
  if (!subs.length) return { months: [], items: [] };
  const start = [periodStart, ...subs.map((s) => s.charges[0].date)].filter(Boolean).sort()[0];
  const end = [asOf, ...subs.map((s) => s.charges.at(-1).date)].filter(Boolean).sort().at(-1);
  const months = [];
  for (let m = monthOf(start); m <= monthOf(end); m = nextMonth(m)) months.push(m);
  return {
    months,
    items: subs.map((sub) => ({ sub, key: itemKey(sub), values: monthlyValues(sub, months, start, continues(sub)) })),
  };
}

// 앞에서 from 개월을 건너뛴 구간의 합계와, 그 안에서 금액이 달라진 이유 목록
export function sliceTrend({ months, items }, from) {
  const points = months.slice(from).map((month, i) => ({
    month,
    value: items.reduce((sum, item) => sum + (item.values[from + i] ?? 0), 0),
    changes: [],
  }));
  for (const { sub, key, values } of items) {
    points.forEach((point, i) => {
      if (i === 0) return; // 첫 달은 비교할 앞 달이 화면에 없다
      const before = values[from + i - 1];
      const after = values[from + i];
      if (before === after) return;
      const type = before == null ? "start" : after == null ? "end" : after > before ? "up" : "down";
      point.changes.push({ key, month: point.month, service: sub.service, type, diff: (after ?? 0) - (before ?? 0), status: sub.status });
    });
  }
  for (const point of points) point.changes.sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff));
  return points;
}

// 0부터 시작하는 세로축 눈금 (3~5개)
export function niceTicks(max) {
  if (!max) return [0];
  const rough = max / 3;
  const base = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * base).find((n) => n >= rough);
  const ticks = [];
  for (let v = 0; v < max + step; v += step) ticks.push(v);
  return ticks;
}
