import { useEffect, useId, useRef, useState } from "react";
import { fullDate, won } from "./format.js";
import { buildTrend, niceTicks, sliceTrend } from "./trend.js";

const HEIGHT = 266;
const PAD = { top: 46, right: 20, bottom: 30, left: 46 };

const monthName = (month) => `${Number(month.slice(5))}월`;
const longMonth = (month) => `${month.slice(0, 4)}년 ${monthName(month)}`;
const signed = (n) => `${n > 0 ? "+" : "−"}${won(Math.abs(n))}`;
const axisWon = (v) => (v === 0 ? "0" : v >= 10000 ? `${v / 10000}만` : v.toLocaleString("ko-KR"));
const changeText = (change) =>
  ({
    start: "새로 시작",
    up: "요금 인상",
    down: "요금 인하",
    end: change.status === "cancelled" ? "해지" : "결제 끊김",
  })[change.type];

function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

function TrendChart({ points, label, active, onActive }) {
  const [ref, width] = useWidth();
  const last = points.length - 1;
  const ticks = niceTicks(Math.max(...points.map((p) => p.value)));
  const plotW = Math.max(width - PAD.left - PAD.right, 0);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const x = (i) => PAD.left + (last ? (plotW * i) / last : plotW / 2);
  const y = (v) => PAD.top + plotH * (1 - v / (ticks.at(-1) || 1));
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i)} ${y(p.value)}`).join(" ");
  // 좁은 화면에서는 달 이름을 건너뛰되, 마지막 달은 항상 보인다
  const every = Math.max(1, Math.ceil(points.length / Math.max(1, Math.floor(plotW / 52))));
  const shown = points.map((_, i) => i).filter((i) => (last - i) % every === 0);
  const point = active == null ? null : points[active];

  const pick = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const ratio = plotW ? (event.clientX - box.left - PAD.left) / plotW : 0;
    onActive(Math.min(last, Math.max(0, Math.round(ratio * last))));
  };
  const move = (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    onActive(Math.min(last, Math.max(0, (active ?? last) + step)));
  };

  return (
    <div className="trend-chart" ref={ref}>
      {width > 0 && (
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          tabIndex={0}
          aria-label={`${label} 월별 구독료. ${points.map((p) => `${longMonth(p.month)} ${won(p.value)}`).join(", ")}`}
          onPointerMove={pick}
          onPointerDown={pick}
          onPointerLeave={(e) => e.pointerType === "mouse" && onActive(null)}
          onKeyDown={move}
          onBlur={() => onActive(null)}
        >
          <defs>
            <linearGradient id="trend-area-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="#8c725a" stopOpacity=".2" />
              <stop offset="1" stopColor="#f4eee3" stopOpacity=".02" />
            </linearGradient>
            {/* 점토 구슬: 왼쪽 위가 밝고 아래로 갈수록 짙다 */}
            <radialGradient id="trend-bead" cx=".36" cy=".28" r=".8">
              <stop offset="0" stopColor="#a58a72" />
              <stop offset=".45" stopColor="#6e5543" />
              <stop offset="1" stopColor="#45352a" />
            </radialGradient>
            <radialGradient id="trend-bead-changed" cx=".36" cy=".28" r=".8">
              <stop offset="0" stopColor="#fff3ca" />
              <stop offset=".45" stopColor="#f3c853" />
              <stop offset="1" stopColor="#d6a432" />
            </radialGradient>
          </defs>
          {ticks.map((tick) => (
            <g key={tick}>
              <line className="trend-grid" x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} />
              <text className="trend-axis" x={PAD.left - 10} y={y(tick) + 4} textAnchor="end">
                {axisWon(tick)}
              </text>
            </g>
          ))}
          {shown.map((i, order) => {
            const { month } = points[i];
            const withYear = order === 0 || month.slice(0, 4) !== points[shown[order - 1]].month.slice(0, 4);
            return (
              <text className="trend-axis" key={month} x={x(i)} y={HEIGHT - 8} textAnchor="middle">
                {withYear ? `${month.slice(2, 4)}.${Number(month.slice(5))}월` : monthName(month)}
              </text>
            );
          })}
          <path className="trend-area" d={`${line} L${x(last)} ${y(0)} L${x(0)} ${y(0)} Z`} />
          {point && <line className="trend-cross" x1={x(active)} x2={x(active)} y1={PAD.top - 8} y2={y(0)} />}
          <path className="trend-line" d={line} />
          <path className="trend-shine" d={line} />
          {points.map(
            (p, i) =>
              (p.changes.length > 0 || i === last || i === active) && (
                <circle
                  key={p.month}
                  className={`trend-dot${p.changes.length ? " changed" : ""}${i === active ? " active" : ""}`}
                  cx={x(i)}
                  cy={y(p.value)}
                  r={i === active ? 8.5 : 7}
                />
              ),
          )}
        </svg>
      )}
      {width > 0 && !point && (
        <span className="trend-last" aria-hidden="true" style={{ top: y(points[last].value) - 14 }}>
          {won(points[last].value)}
        </span>
      )}
      {point && (
        <div
          className={`trend-tip${x(active) > width / 2 ? " left" : ""}`}
          style={{ left: x(active), top: Math.min(y(point.value), HEIGHT - 110) }}
        >
          <small>{longMonth(point.month)}</small>
          <b>{won(point.value)}</b>
          {point.changes.map((c) => (
            <span key={c.key}>
              {c.service} {changeText(c)} {signed(c.diff)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

// "2025년 11월보다 32,500원 늘었어요"와 그 이유 한 줄
function Headline({ points, selected }) {
  const first = points[0];
  const last = points.at(-1);
  const diff = last.value - first.value;
  const reason = points
    .flatMap((p) => p.changes)
    .filter((c) => Math.sign(c.diff) === Math.sign(diff))
    .sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff))[0];
  if (selected && first.value === 0 && reason?.type === "start")
    return (
      <p className="trend-headline">
        <strong>{longMonth(reason.month)}에 새로 시작한 구독이에요</strong>
        <span>월 {won(last.value)}씩 나가고 있어요.</span>
      </p>
    );
  if (!diff)
    return (
      <p className="trend-headline">
        <strong>{longMonth(first.month)}과 같은 금액이에요</strong>
        <span>월 {won(last.value)}</span>
      </p>
    );
  return (
    <p className="trend-headline">
      <strong>
        {longMonth(first.month)}보다 매달 {won(Math.abs(diff))} {diff > 0 ? "더" : "덜"} 내고 있어요
      </strong>
      <span>
        {won(first.value)} → {won(last.value)}
        {first.value > 0 && ` (${diff > 0 ? "+" : "−"}${Math.round((Math.abs(diff) / first.value) * 100)}%)`}
        {reason && !selected && ` · 가장 큰 이유는 ${monthName(reason.month)} ${reason.service} ${changeText(reason)}`}
      </span>
    </p>
  );
}

// 높이까지 부드럽게 펼치고 접는다. <details> 는 한 번에 열려서 쓰지 않는다
function Fold({ label, defaultOpen = false, children }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={`trend-details${open ? " open" : ""}`}>
      <button type="button" className="trend-fold" aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}>
        {label}
      </button>
      <div className="trend-collapse" id={id}>
        <div className="trend-collapse-inner">{children}</div>
      </div>
    </div>
  );
}

function ServiceFacts({ sub, active, action }) {
  const total = sub.charges.reduce((sum, c) => sum + c.amount, 0);
  const yearly = sub.cycle === "yearly" ? sub.amount : sub.amount * 12;
  return (
    <div className="trend-service">
      <dl className="trend-facts">
        <div>
          <dt>명세서 기간에 낸 돈</dt>
          <dd>
            {won(total)} <small>{sub.charges.length}회</small>
          </dd>
        </div>
        {active && (
          <>
            <div>
              <dt>계속 쓰면 1년에</dt>
              <dd>{won(yearly)}</dd>
            </div>
            <div>
              <dt>다음 결제 (예상)</dt>
              <dd>{fullDate(sub.next_payment_date)}</dd>
            </div>
          </>
        )}
      </dl>
      <div className="trend-actions">{action}</div>
      <Fold label={`결제 내역 ${sub.charges.length}건`} defaultOpen>
        <ol className="trend-charges">
          {[...sub.charges].reverse().map((c, i, list) => {
            const before = list[i + 1];
            return (
              <li key={`${c.date}-${i}`}>
                <span>{fullDate(c.date)}</span>
                {before && before.amount !== c.amount && <em>{signed(c.amount - before.amount)}</em>}
                <b>{won(c.amount)}</b>
              </li>
            );
          })}
        </ol>
      </Fold>
    </div>
  );
}

// 소비 분석 페이지의 구독료 추이. selectedKey 가 있으면 그 구독만 본다.
export default function TrendPanel({ subscriptions, periodStart, asOf, continues, selectedKey, onSelect, renderAction }) {
  const [range, setRange] = useState(null); // 개월 수. null 이면 전체
  const [active, setActive] = useState(null);
  const trend = buildTrend(subscriptions, { periodStart, asOf, continues });
  const count = trend.months.length;
  if (!count) return null;

  const selected = trend.items.find((item) => item.key === selectedKey);
  const from = range && range < count ? count - range : 0;
  const points = sliceTrend(selected ? { ...trend, items: [selected] } : trend, from);
  const changes = points.flatMap((p) => p.changes).reverse();
  const ranges = [3, 6, 12].filter((n) => n < count);
  const label = selected ? selected.sub.service : "전체 구독";
  // 같은 서비스를 두 곳에서 결제하면 이름만으로는 구분이 안 돼 결제처를 붙인다
  const optionName = ({ sub }) =>
    trend.items.filter((item) => item.sub.service === sub.service).length > 1
      ? `${sub.service} (${sub.merchant})`
      : sub.service;
  const withoutCharges = subscriptions.some((s) => s.kind !== "fixed" && !s.charges?.length && s.status !== "cancelled");

  return (
    <section className="analysis-panel trend-panel" aria-label="구독료 추이">
      <div className="analysis-head">
        <div>
          <p className="eyebrow">SUBSCRIPTION TREND</p>
          <h2>{selected ? `${label} 구독료 추이` : "구독료 추이"}</h2>
        </div>
        <div className="trend-filters">
          <label className="subscription-sort">
            <span>구독</span>
            <select value={selected?.key ?? ""} onChange={(e) => onSelect(e.target.value || null)}>
              <option value="">전체</option>
              {trend.items.map((item) => (
                <option key={item.key} value={item.key}>
                  {optionName(item)}
                </option>
              ))}
            </select>
          </label>
          {ranges.length > 0 && (
            <div className="trend-ranges" role="group" aria-label="기간">
              {[...ranges, null].map((n) => (
                <button
                  key={n ?? "all"}
                  type="button"
                  aria-pressed={range === n}
                  onClick={() => {
                    setRange(n);
                    setActive(null);
                  }}
                >
                  {n ? `${n}개월` : "전체"}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <Headline points={points} selected={selected} />
      <TrendChart points={points} label={label} active={active} onActive={setActive} />
      {!selected && (
        <div className="trend-changes">
          <h3>금액이 달라진 이유</h3>
          {changes.length === 0 ? (
            <p>이 기간에는 새로 시작하거나 금액이 바뀐 구독이 없어요.</p>
          ) : (
            <ul>
              {changes.map((c) => (
                <li key={`${c.key}-${c.month}`}>
                  <button
                    type="button"
                    onClick={() => onSelect(c.key)}
                    onPointerEnter={(e) => e.pointerType === "mouse" && setActive(points.findIndex((p) => p.month === c.month))}
                    onPointerLeave={() => setActive(null)}
                  >
                    <small>{longMonth(c.month)}</small>
                    <span>
                      <b>{c.service}</b> {changeText(c)}
                    </span>
                    <strong>{signed(c.diff)}</strong>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {selected ? (
        <ServiceFacts sub={selected.sub} active={continues(selected.sub)} action={renderAction(selected.sub)} />
      ) : (
        <Fold label="월별 금액 표로 보기">
          <ol className="trend-charges">
            {[...points].reverse().map((p) => (
              <li key={p.month}>
                <span>{longMonth(p.month)}</span>
                <b>{won(p.value)}</b>
              </li>
            ))}
          </ol>
        </Fold>
      )}
      <p className="trend-note">
        명세서에 찍힌 결제 기준이에요. 연간 결제는 12개월로 나눠 넣었어요.
        {withoutCharges && " 직접 추가했거나 무료 체험 중인 구독은 결제 내역이 없어 빠져 있어요."}
      </p>
    </section>
  );
}
