import { useEffect, useMemo, useRef, useState } from "react";
import demoCsv from "../../data/demo_card_2026.csv?raw";
import { DEFAULT_DEMO, DEMO_FILES, DEMO_GROUPS, DEMO_NAMES } from "./demoFiles.js";
import { fullDate, shortDate, todayKey, won } from "./format.js";
import { itemKey } from "./trend.js";
import TrendPanel from "./TrendPanel.jsx";

const DEMO_FILENAME = "demo_card_2026.csv";
const CYCLE_LABELS = { monthly: "월", yearly: "연" };
const CURRENCY_MARKS = { USD: "$", EUR: "€", GBP: "£", JPY: "¥" };
// 해외 결제는 원화 청구액 옆에 현지 금액을 (20$)처럼 붙인다. 요금표로 짐작한 값이면 "약"을 붙인다.
function foreignLabel(foreign) {
  if (!foreign?.amount) return null;
  const mark = CURRENCY_MARKS[foreign.currency];
  const value = Number(foreign.amount).toLocaleString("ko-KR", { maximumFractionDigits: 2 });
  return `(${foreign.estimated ? "약 " : ""}${mark ? `${value}${mark}` : `${value} ${foreign.currency}`})`;
}

const LOCAL_SERVICES = [
  {
    merchant: "네이버플러스멤버십",
    service: "Naver Plus Membership",
    category: "쇼핑멤버십",
    plan: "멤버십",
    cancel: { via: "web", url: "https://nid.naver.com/membership/my" },
  },
  {
    merchant: "NETFLIX.COM",
    service: "Netflix",
    category: "OTT",
    plan: "스탠다드",
    cancel: { via: "web", url: "https://www.netflix.com/account/membership/cancel" },
  },
  {
    merchant: "APPLE.COM/BILL",
    service: "iCloud+",
    category: "클라우드",
    plan: "200GB",
    cancel: {
      via: "app_store",
      url: "https://apps.apple.com/account/subscriptions",
      steps: "iPhone 설정 > 내 이름 > 구독에서 해지",
    },
  },
  {
    merchant: "쿠팡(와우멤버십)",
    service: "Coupang Wow",
    category: "쇼핑멤버십",
    plan: "와우 멤버십",
    cancel: { via: "web", url: "https://loyalty.coupang.com/loyalty/management/home" },
  },
  {
    merchant: "GOOGLE*SPEAK",
    service: "Speak",
    category: "교육",
    plan: "프리미엄",
    cancel: {
      via: "google_play",
      url: "https://play.google.com/store/account/subscriptions",
      steps: "Play 스토어 앱 > 프로필 > 결제 및 정기 결제 > 정기 결제에서 해지",
    },
  },
  {
    merchant: "PAYPAL *SPOTIFY",
    service: "Spotify",
    category: "음악",
    plan: "Premium",
    cancel: {
      via: "web",
      url: "https://www.spotify.com/account/subscription/manage/",
    },
  },
  {
    merchant: "토스페이먼츠",
    amount: 14900,
    service: "YouTube Premium",
    category: "OTT",
    plan: "Premium",
    cancel: { via: "web", url: "https://www.youtube.com/paid_memberships" },
  },
  {
    merchant: "NICE페이",
    amount: 9900,
    service: "NICE페이",
    confidence: "medium",
    candidates: ["Disney+", "Canva", "CapCut"],
  },
];

// 카드사 홈페이지에서 이용내역을 엑셀/CSV로 받는 경로. 카드사 연동 API가 없어 직접 받아야 한다.
const CARD_ISSUERS = [
  { name: "신한카드", url: "https://www.shinhancard.com" },
  { name: "KB국민카드", url: "https://card.kbcard.com" },
  { name: "삼성카드", url: "https://www.samsungcard.com" },
  { name: "현대카드", url: "https://www.hyundaicard.com" },
  { name: "롯데카드", url: "https://www.lottecard.co.kr" },
  { name: "하나카드", url: "https://www.hanacard.co.kr" },
  { name: "우리카드", url: "https://pc.wooricard.com" },
  { name: "BC카드", url: "https://www.bccard.com" },
];

const NAV_ITEMS = [
  { id: "overview", icon: "dashboard", label: "대시보드" },
  { id: "insights", icon: "check", label: "알림" },
  { id: "analysis", icon: "increase", label: "소비 분석" },
  { id: "subscriptions", icon: "similar", label: "내 구독" },
  { id: "statements", icon: "document", label: "가져온 명세서" },
];

// 3D 아이콘 이미지 (public/icons). 옆에 항상 글자 설명이 있어 alt 는 비운다
function IconImage({ name }) {
  return <img className="icon-image" src={`/icons/${name}.webp`} alt="" />;
}

// 프로필 이미지는 아이디로 정한다. 같은 사람은 어느 기기에서나 같은 돈구마가 나온다
const PROFILE_COUNT = 5;
function ProfileImage({ username }) {
  const sum = [...(username ?? "")].reduce((hash, ch) => (hash * 31 + ch.codePointAt(0)) >>> 0, 7);
  return <img src={`/profiles/${(sum % PROFILE_COUNT) + 1}.webp`} alt="" />;
}

const ALERT_META = {
  recharged_after_cancel: { icon: "!", label: "해지 후 결제", tone: "danger" },
  price_change: { icon: <IconImage name="increase" />, label: "금액 변경", tone: "warn" },
  lapsed: { icon: "?", label: "결제 확인 안 됨", tone: "muted" },
  needs_review: { icon: "✦", label: "출처 확인", tone: "info" },
  trial_ending: { icon: "⏰", label: "무료 체험 결제 예정", tone: "danger" },
  duplicate_service: { icon: "⧉", label: "중복 결제", tone: "warn" },
  duplicate_category: { icon: <IconImage name="similar" />, label: "비슷한 구독", tone: "info" },
};
// 대시보드에 요약할 때 앞에 올 순서(급한 것부터)
const ALERT_PRIORITY = [
  "recharged_after_cancel",
  "trial_ending",
  "price_change",
  "duplicate_service",
  "lapsed",
  "duplicate_category",
  "needs_review",
];
const DASHBOARD_ALERT_LIMIT = 2;
const TRIAL_ALERT_DAYS = 3;
// 같은 분야를 여러 개 구독해도 이상하지 않은 분야는 중복 알림에서 뺀다 (백엔드 analysis/extras.py 와 같은 값)
const CATEGORY_DUPLICATE_SKIP = ["멤버십", "쇼핑멤버십", "통신사 구독", "메신저", "배달"];
const nameKey = (value) => String(value).toUpperCase().replace(/[^0-9A-Z가-힣]/g, "");
const isoToday = () => new Date().toISOString().slice(0, 10);
const addDaysIso = (iso, days) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};
const daysBetween = (fromIso, toIso) =>
  Math.round((Date.parse(`${toIso}T00:00:00Z`) - Date.parse(`${fromIso}T00:00:00Z`)) / 86400000);

// 비중이 큰 항목부터 진한 색. 가장 연한 색도 흰 카드 위에서 구분되게 한다.
const SHARE_COLORS = [
  "#544639",
  "#6A5949",
  "#837261",
  "#9D8C7A",
  "#B5A794",
  "#CDC2B3",
  "#DBD1C3",
  "#E8E0D4",
];
const hostOf = (url) => {
  try {
    return new URL(url).hostname;
  } catch {
    return null;
  }
};

function parseCsvLine(line) {
  return line
    .split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/)
    .map((value) => value.trim().replace(/^"|"$/g, "").replaceAll('""', '"'));
}

const countsTowardTotal = (s) =>
  s.status === "active" || (s.status === "lapsed" && s.missed_cycles < 2);
// 구독 합계에는 고정 지출과 아직 내지 않는 무료 체험을 넣지 않는다
const inTotal = (s) => s.kind !== "fixed" && !s.trial && countsTowardTotal(s);

function duplicateAlertsLocal(subscriptions) {
  const active = subscriptions.filter(
    (s) => s.status !== "cancelled" && s.kind !== "fixed" && s.confidence === "high" && !s.trial,
  );
  const alerts = [];
  const byService = {};
  for (const s of active) (byService[nameKey(s.service)] ??= []).push(s);
  for (const group of Object.values(byService)) {
    const merchants = [...new Set(group.map((s) => s.merchant))].sort();
    if (merchants.length > 1)
      alerts.push({
        type: "duplicate_service",
        service: group[0].service,
        merchant: group[0].merchant,
        amount: group[0].amount,
        date: group.map((s) => s.last_charge_date ?? "").sort().at(-1),
        message: `${group[0].service}를 ${merchants.length}곳(${merchants.join(" · ")})에서 따로 결제하고 있어요. 하나만 필요한지 확인해 보세요`,
      });
  }
  const byCategory = {};
  for (const s of active)
    if (s.category && !CATEGORY_DUPLICATE_SKIP.includes(s.category))
      (byCategory[s.category] ??= {})[nameKey(s.service)] ??= s;
  for (const [category, services] of Object.entries(byCategory)) {
    const group = Object.values(services);
    if (group.length > 1)
      alerts.push({
        type: "duplicate_category",
        service: group[0].service,
        merchant: group[0].merchant,
        amount: group[0].amount,
        date: group.map((s) => s.last_charge_date ?? "").sort().at(-1),
        message: `${category} 구독이 ${group.length}개예요 (${group.map((s) => s.service).join(", ")}). 모두 쓰고 있는지 확인해 보세요`,
      });
  }
  return alerts;
}

function trialAlertsLocal(subscriptions) {
  const today = isoToday();
  const alerts = [];
  for (const s of subscriptions) {
    if (!s.trial || s.status === "cancelled") continue;
    const days = daysBetween(today, s.next_payment_date);
    if (days > TRIAL_ALERT_DAYS) continue;
    const when = days === 0 ? "오늘" : `${days}일 뒤(${s.next_payment_date})`;
    alerts.push({
      type: "trial_ending",
      service: s.service,
      merchant: s.merchant,
      amount: s.amount,
      date: s.next_payment_date,
      days_left: days,
      message:
        days >= 0
          ? `무료 체험 중인 ${s.service}가 ${when} 결제돼요. 계속 쓸 게 아니라면 그 전에 해지하세요`
          : `${s.service} 무료 체험 결제 예정일(${s.next_payment_date})이 지났어요. 결제됐는지 확인해 보세요`,
    });
  }
  return alerts;
}

const ALERT_ORDER = [
  "recharged_after_cancel",
  "trial_ending",
  "duplicate_service",
  "price_change",
  "lapsed",
  "duplicate_category",
  "needs_review",
];

// 백엔드 analyze()와 같은 모양으로 합계·비중·알림을 채운다 (오프라인 데모용).
function finalizeLocal(base) {
  const total = base.subscriptions.filter(inTotal).reduce((sum, s) => sum + s.monthly_amount, 0);
  const fixedTotal = base.subscriptions
    .filter((s) => s.kind === "fixed" && countsTowardTotal(s))
    .reduce((sum, s) => sum + s.monthly_amount, 0);
  const subscriptions = base.subscriptions.map((s) => ({
    ...s,
    share: total && inTotal(s) ? Math.round((s.monthly_amount / total) * 1000) / 10 : null,
  }));
  const alerts = [];
  for (const s of subscriptions) {
    if (s.status === "cancelled") continue;
    const history = s.price_history;
    if (history.length > 1) {
      const [before, after] = [history.at(-2).amount, history.at(-1).amount];
      alerts.push({
        type: "price_change",
        service: s.service,
        merchant: s.merchant,
        amount: s.amount,
        date: history.at(-1).since,
        message: `${s.service} 요금이 ${Math.abs(after - before).toLocaleString("ko-KR")}원 ${after > before ? "올랐어요" : "내렸어요"} (${won(before)} → ${won(after)})`,
      });
    }
    if (s.confidence !== "high" && s.kind !== "fixed")
      alerts.push({
        type: "needs_review",
        service: s.service,
        merchant: s.merchant,
        amount: s.amount,
        date: s.last_charge_date,
        message: `${s.merchant} ${won(s.amount)} 결제의 실제 서비스를 확인해 주세요`,
      });
  }
  alerts.push(...trialAlertsLocal(subscriptions), ...duplicateAlertsLocal(subscriptions));
  alerts.sort((a, b) => ALERT_ORDER.indexOf(a.type) - ALERT_ORDER.indexOf(b.type));
  return { ...base, subscriptions, monthly_total: total, fixed_total: fixedTotal, alerts };
}

// 오프라인 데모용 구독 한 줄. 백엔드 analyze() 의 항목과 같은 모양이다.
function localEntry(fields) {
  const amount = fields.amount ?? 0;
  const cycle = fields.cycle ?? "monthly";
  // 예시 항목의 결제 내역: 마지막 결제일에서 한 달씩 거슬러 올라간다 (결제일은 모두 28일 이전)
  const charges = Array.from({ length: fields.charge_count ?? 0 }, (_, i) => {
    const [y, m, d] = fields.last_charge_date.split("-").map(Number);
    return { date: new Date(Date.UTC(y, m - fields.charge_count + i, d)).toISOString().slice(0, 10), amount };
  });
  return {
    plan: null,
    cycle,
    monthly_amount: cycle === "yearly" ? Math.round(amount / 12) : amount,
    first_charge_date: null,
    last_charge_date: null,
    charge_count: 0,
    price_history: [],
    charges,
    confidence: "high",
    candidates: [{ service: fields.service, confidence: "high" }],
    evidence: [],
    cancel: {
      via: "app",
      url: null,
      host: null,
      verified: false,
      steps: `${fields.service} 앱 > 설정 > 구독·멤버십 관리에서 해지`,
    },
    status: "active",
    status_changed_on: null,
    missed_cycles: 0,
    kind: "subscription",
    category: null,
    merchant: fields.service,
    ...fields,
    amount,
  };
}

function makeLocalDemo(csv) {
  const [headerLine, ...lines] = csv
    .replace(/^﻿/, "")
    .trim()
    .split(/\r?\n/);
  const headers = parseCsvLine(headerLine);
  const rows = lines.map((line) =>
    Object.fromEntries(
      parseCsvLine(line).map((value, index) => [headers[index], value]),
    ),
  );
  const transactions = rows.map((row) => ({
    date: row["이용일자"],
    merchant: row["가맹점명"],
    amount: Number(row["이용금액"].replaceAll(",", "")),
  }));
  const dates = transactions.map((t) => t.date).sort();

  const subscriptions = LOCAL_SERVICES.flatMap((definition) => {
    const charges = transactions.filter(
      (item) =>
        item.merchant === definition.merchant &&
        (!definition.amount || item.amount === definition.amount),
    );
    if (charges.length < 2) return [];
    const last = charges.at(-1);
    const [year, month, day] = last.date.split("-").map(Number);
    const nextDate = new Date(Date.UTC(year, month, day));
    const confidence = definition.confidence || "high";
    const priceHistory = [];
    for (const charge of charges)
      if (priceHistory.at(-1)?.amount !== charge.amount)
        priceHistory.push({ since: charge.date, amount: charge.amount });
    const cancel = definition.cancel
      ? { steps: null, ...definition.cancel, host: hostOf(definition.cancel.url), verified: true }
      : null;
    return [
      {
        service: definition.service,
        merchant: definition.merchant,
        amount: last.amount,
        monthly_amount: last.amount,
        cycle: "monthly",
        next_payment_date: nextDate.toISOString().slice(0, 10),
        first_charge_date: charges[0].date,
        last_charge_date: last.date,
        charge_count: charges.length,
        confidence,
        candidates: (definition.candidates || [definition.service]).map(
          (service) => ({ service, confidence }),
        ),
        evidence: [`매월 ${charges.length}회 결제`],
        price_history: priceHistory,
        charges: charges.map(({ date, amount }) => ({ date, amount })),
        plan: definition.plan,
        cancel: confidence === "high" ? cancel : null,
        status: "active",
        status_changed_on: null,
        missed_cycles: 0,
        kind: "subscription",
        category: definition.category ?? null,
      },
    ];
  });

  // 데모 명세서에 없는 가상 항목: 고정 지출 분리, 중복 결제, 무료 체험 알림을 체험용에서도 보여 주기 위한 예시다.
  const lastDate = dates.at(-1);
  const monthly = (day) => addDaysIso(lastDate, day - Number(lastDate.slice(8)));
  subscriptions.push(
    localEntry({
      service: "월세", merchant: "이체 월세", amount: 450000, kind: "fixed", charge_count: 6,
      last_charge_date: monthly(25), next_payment_date: addDaysIso(monthly(25), 30),
      first_charge_date: addDaysIso(monthly(25), -150), evidence: ["매월 계좌이체"],
    }),
    localEntry({
      service: "SKT 통신요금", merchant: "SKT 통신요금", amount: 49000, kind: "fixed", charge_count: 6,
      last_charge_date: monthly(20), next_payment_date: addDaysIso(monthly(20), 30),
      first_charge_date: addDaysIso(monthly(20), -150), evidence: ["매월 자동이체"],
    }),
    localEntry({
      service: "YouTube Premium", merchant: "APPLE.COM/BILL", amount: 14900, category: "OTT", charge_count: 3,
      last_charge_date: monthly(9), next_payment_date: addDaysIso(monthly(9), 30),
      first_charge_date: addDaysIso(monthly(9), -60), evidence: ["Apple 결제 — 같은 서비스를 Google·토스로도 결제"],
      cancel: { via: "app_store", url: "https://apps.apple.com/account/subscriptions", host: "apps.apple.com",
        verified: true, steps: "iPhone 설정 > 내 이름 > 구독에서 해지" },
    }),
    localEntry({
      service: "Claude", merchant: "ANTHROPIC", amount: 28650, category: "AI", charge_count: 4,
      foreign: { amount: 20, currency: "USD", estimated: false },
      last_charge_date: monthly(12), next_payment_date: addDaysIso(monthly(12), 30),
      first_charge_date: addDaysIso(monthly(12), -90), evidence: ["매월 해외 결제 (20$)"],
      cancel: { via: "web", url: "https://support.anthropic.com/en/articles/8325617-how-do-i-cancel-my-paid-claude-subscription",
        host: "support.anthropic.com", verified: true, steps: "설정 > 결제에서 구독 취소" },
    }),
    localEntry({
      service: "Duolingo", amount: 12900, category: "교육", trial: true, source: "manual", manual_id: "local-trial",
      next_payment_date: addDaysIso(isoToday(), 2), evidence: ["무료 체험 중 — 직접 추가"],
    }),
  );
  subscriptions.sort((a, b) => a.next_payment_date.localeCompare(b.next_payment_date));

  return finalizeLocal({
    transactions: transactions.length,
    as_of: dates.at(-1),
    subscriptions,
    statements: [
      {
        id: "local",
        filename: DEMO_FILENAME,
        transactions: transactions.length,
        period_start: dates[0],
        period_end: dates.at(-1),
        uploaded_at: null,
      },
    ],
  });
}

const LOCAL_DEMO = makeLocalDemo(demoCsv);
const dateLabel = (value) => {
  if (!value) return "일정 확인 중";
  const date = new Date(`${value}T00:00:00`);
  return `${date.getMonth() + 1}월 ${date.getDate()}일`;
};
// ISO 시각을 사용자 기기 기준 날짜(YYYY.MM.DD)로
const localDate = (iso) => {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())}`;
};

// Django 가 내려 준 csrftoken 쿠키. 상태를 바꾸는 요청에는 X-CSRFToken 헤더로 함께 보낸다.
const csrfToken = () =>
  document.cookie
    .split("; ")
    .find((cookie) => cookie.startsWith("csrftoken="))
    ?.slice("csrftoken=".length) ?? "";

// 세션이 끝나 401이 오면 App 이 로그인 화면으로 돌아가도록 바꿔 끼운다.
let onAuthLost = () => {};

async function api(path, options = {}) {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = { ...(options.headers ?? {}) };
  if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
  const response = await fetch(path, { credentials: "same-origin", ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) onAuthLost();
  if (!response.ok) {
    const error = new Error(data.detail ?? "요청을 처리하지 못했어요.");
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

const isNetworkError = (e) => e instanceof TypeError;

const jsonPost = (body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const ACCOUNT_PAGE = { id: "account", label: "계정 관리" };
const PAGES = [...NAV_ITEMS, ACCOUNT_PAGE];
const PAGE_IDS = PAGES.map((item) => item.id);

// 주소는 #페이지 또는 #페이지/구독. 예: #analysis/NETFLIX.COM-17000 은 소비 분석에서 그 구독만 본다.
const routeFromHash = () => {
  const [id, ...rest] = window.location.hash.slice(1).split("/");
  let item = null;
  try {
    item = rest.length ? decodeURIComponent(rest.join("/")) : null;
  } catch {
    // 잘못 잘린 주소면 구독 선택 없이 페이지만 연다
  }
  return PAGE_IDS.includes(id) ? { page: id, item } : { page: PAGE_IDS[0], item: null };
};

// 주소의 해시(#subscriptions 등)가 현재 페이지다. 새로고침·뒤로 가기에도 그대로 유지된다.
function usePage() {
  const [route, setRoute] = useState(routeFromHash);
  useEffect(() => {
    const sync = () => {
      setRoute(routeFromHash());
      window.scrollTo({ top: 0, behavior: "instant" });
    };
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  return route;
}

// 마우스가 왼쪽 가장자리나 사이드바 위에 있는 동안만 열린다. 지나가다 스친 정도로 닫히지 않게 조금 늦게 닫는다.
function useHoverSidebar() {
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const closeTimer = useRef(null);
  const pinnedRef = useRef(false);
  const suppressHover = useRef(false);
  const show = () => {
    if (suppressHover.current) return;
    window.clearTimeout(closeTimer.current);
    setOpen(true);
  };
  const hideSoon = () => {
    window.clearTimeout(closeTimer.current);
    if (!pinnedRef.current) closeTimer.current = window.setTimeout(() => setOpen(false), 200);
  };
  const togglePin = () => {
    window.clearTimeout(closeTimer.current);
    const next = !pinnedRef.current;
    pinnedRef.current = next;
    setPinned(next);
    setOpen(next);
    suppressHover.current = !next;
  };
  const leaveButton = () => {
    suppressHover.current = false;
    hideSoon();
  };
  useEffect(() => () => window.clearTimeout(closeTimer.current), []);
  return { open, pinned, setOpen, show, hideSoon, togglePin, leaveButton };
}

function App() {
  const [result, setResult] = useState(null);
  const [subscriptionSort, setSubscriptionSort] = useState("amount");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [undo, setUndo] = useState(null); // "이미 해지함" 직후 알림에서 되돌릴 구독 {sub, notice}
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [cancelPrompt, setCancelPrompt] = useState(null);
  const pendingCancellation = useRef(null);
  useEffect(() => {
    const away = () => {
      if (pendingCancellation.current) pendingCancellation.current.left = true;
    };
    const returned = () => {
      if (document.visibilityState !== "visible" || !document.hasFocus()) return;
      if (pendingCancellation.current?.left) {
        setCancelPrompt(pendingCancellation.current.sub);
        pendingCancellation.current = null;
      }
    };
    const visibility = () => document.hidden ? away() : returned();
    window.addEventListener("blur", away);
    window.addEventListener("focus", returned);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      window.removeEventListener("blur", away);
      window.removeEventListener("focus", returned);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);
  // "확인하러 가기"·"확인할 항목"으로 들어온 시각. 이때 막 그려진 출처 확인 줄만 후보 고르기를 펼친다.
  const [reviewRequestedAt, setReviewRequestedAt] = useState(0);
  const requestReview = () => setReviewRequestedAt(Date.now());
  // 확인한 알림 기록. 예전 형식(키 문자열만)도 읽고, 새로 확인한 알림은 내용·확인 시각까지 남겨
  // 분석 결과에서 알림이 빠져도 알림 페이지의 "해결된 알림"에 계속 보이게 한다.
  const [dismissedAlerts, setDismissedAlerts] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("dongguma:dismissed-alerts") || "[]");
      return saved.map((item) => (typeof item === "string" ? { key: item } : item));
    } catch {
      return [];
    }
  });
  const showAlerts = () => setAlertsOpen(true);
  const [loading, setLoading] = useState(false);
  const [offlineDemo, setOfflineDemo] = useState(false);
  // checking -> auth(로그인) -> onboarding(데이터 없음) | dashboard
  const [screen, setScreen] = useState("checking");
  const [user, setUser] = useState(null);
  const [inviteRequired, setInviteRequired] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [demoName, setDemoName] = useState(DEFAULT_DEMO);
  const [connectStep, setConnectStep] = useState(0);
  const { page, item: routeItem } = usePage();
  const sidebar = useHoverSidebar();

  // 서버 응답에 statements가 없으면(구독 상태 변경 등) 기존 목록을 유지한다.
  function applyResult(data) {
    setResult((current) => ({
      ...data,
      statements: data.statements ?? current?.statements ?? [],
    }));
  }

  async function postStatement(file) {
    const body = new FormData();
    body.append("file", file);
    return api("/api/statements/", { method: "POST", body });
  }

  async function loadDemo() {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const chosen = DEMO_FILES.find((file) => file.name === demoName) ?? DEMO_FILES[0];
      const text = chosen ? await chosen.load() : demoCsv;
      const data = await postStatement(
        new File([text], chosen?.name ?? DEMO_FILENAME, { type: "text/csv" }),
      );
      setOfflineDemo(false);
      applyResult(data);
      if (data.statement.added === 0)
        setNotice("이 데모 명세서는 이미 가져왔어요. 새로 추가된 결제는 없어요.");
    } catch (e) {
      if (isNetworkError(e)) {
        // 백엔드 미실행 상태에서도 프론트 데모를 바로 볼 수 있도록 로컬 예시를 표시합니다.
        setOfflineDemo(true);
        setResult(LOCAL_DEMO);
      } else setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  function startOffline() {
    setOfflineDemo(true);
    setResult(LOCAL_DEMO);
    setUser({ username: "오프라인 데모", offline: true });
    setScreen("dashboard");
  }

  // 로그인한 사용자의 데이터를 불러온다. 아직 명세서가 없으면 연동(온보딩) 화면부터 보여 준다.
  async function enterApp() {
    setLoading(true);
    try {
      const data = await api("/api/statements/");
      setOfflineDemo(false);
      if (!data.statements.length) {
        setResult(null);
        setScreen("onboarding");
        return;
      }
      applyResult(data);
      setScreen("dashboard");
    } catch (e) {
      if (isNetworkError(e)) startOffline();
      else if (e.status !== 401) setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function checkSession() {
    try {
      const data = await api("/api/auth/me/");
      setInviteRequired(Boolean(data.invite_required));
      setUser(data.user);
      if (data.user) await enterApp();
      else setScreen("auth");
    } catch {
      startOffline();
    }
  }

  async function logout() {
    if (!offlineDemo) await api("/api/auth/logout/", { method: "POST" }).catch(() => {});
    setUser(null);
    setResult(null);
    setOfflineDemo(false);
    setError("");
    setNotice("");
    pendingCancellation.current = null;
    setCancelPrompt(null);
    setScreen("auth");
  }

  async function uploadStatements(files) {
    if (!files?.length) return;
    setLoading(true);
    setError("");
    setNotice("");
    const failed = [];
    let added = 0;
    let last = null;
    for (const file of files) {
      try {
        last = await postStatement(file);
        added += last.statement.added;
      } catch (e) {
        failed.push(
          `${file.name}: ${e instanceof TypeError ? "백엔드에 연결하지 못했어요. 서버가 켜져 있는지 확인해 주세요." : e.data?.error === "unsupported_format" && !e.data?.llm_quota_exceeded && e.data?.reason ? e.data.reason : e.message}`,
        );
      }
    }
    if (last) {
      setOfflineDemo(false);
      applyResult(last);
      setNotice(
        added
          ? `명세서 ${files.length - failed.length}개에서 새 결제 ${added}건을 가져왔어요.`
          : "이미 가져온 결제뿐이라 새로 추가된 내역이 없어요.",
      );
      if (last.llm_quota_exceeded)
        setNotice((n) => `${n} AI 사용 한도를 넘어서 일부 구독의 서비스는 직접 골라야 해요.`);
    }
    if (failed.length) setError(failed.join(" / "));
    setLoading(false);
    return Boolean(last); // 하나라도 올라갔는지 (온보딩에서 대시보드로 넘어갈지 정한다)
  }

  async function uploadFromOnboarding(files) {
    if (await uploadStatements(files)) setScreen("dashboard");
  }

  async function deleteStatement(statement) {
    const ok = window.confirm(
      `'${statement.filename}'과 그 결제 ${statement.transactions}건을 지울까요?\n다른 명세서의 결제는 그대로 남아요.`,
    );
    if (!ok) return;
    setError("");
    try {
      const data = await api(`/api/statements/${statement.id}/`, {
        method: "DELETE",
      });
      if (!data.subscriptions)
        setResult({ ...data, subscriptions: [], alerts: [], monthly_total: 0 });
      else applyResult(data);
      setNotice(`'${statement.filename}'을 지웠어요.`);
    } catch (e) {
      setError(e.message);
    }
  }

  async function setSubscriptionStatus(sub, status) {
    if (offlineDemo) {
      setResult((current) =>
        finalizeLocal({
          ...current,
          subscriptions: current.subscriptions.map((item) =>
            item.merchant === sub.merchant && item.amount === sub.amount
              ? {
                  ...item,
                  status,
                  status_changed_on:
                    status === "cancelled"
                      ? new Date().toISOString().slice(0, 10)
                      : null,
                }
              : item,
          ),
        }),
      );
      return true;
    }
    try {
      applyResult(
        await api(
          "/api/subscriptions/state/",
          jsonPost({ merchant: sub.merchant, amount: sub.amount, status, manual_id: sub.manual_id }),
        ),
      );
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    }
  }

  // 목록 줄의 "이미 해지함": 확인 창 없이 바로 표시하고, 알림에서 되돌릴 수 있게 한다
  async function markAlreadyCancelled(sub) {
    if (!(await setSubscriptionStatus(sub, "cancelled"))) return;
    const message = `${sub.service || sub.merchant}을(를) 해지로 표시했어요.`;
    setNotice(message);
    setUndo({ sub, notice: message });
  }

  // 구독 ↔ 고정 지출로 옮기기
  async function setSubscriptionKind(sub, kind) {
    if (offlineDemo) {
      setResult((current) =>
        finalizeLocal({
          ...current,
          subscriptions: current.subscriptions.map((item) =>
            item.merchant === sub.merchant && item.amount === sub.amount ? { ...item, kind } : item,
          ),
        }),
      );
      return;
    }
    try {
      applyResult(
        await api("/api/subscriptions/kind/", jsonPost({ merchant: sub.merchant, amount: sub.amount, kind })),
      );
    } catch (e) {
      setError(e.message);
    }
  }

  // 명세서에 없는 구독을 직접 추가한다. 성공하면 true.
  async function addManualSubscription(form) {
    setError("");
    if (offlineDemo) {
      setResult((current) =>
        finalizeLocal({
          ...current,
          subscriptions: [
            ...current.subscriptions,
            localEntry({
              service: form.service,
              amount: form.amount ? Number(form.amount) : 0,
              cycle: form.cycle,
              trial: form.is_trial,
              source: "manual",
              manual_id: `local-${Date.now()}`,
              next_payment_date: form.next_payment_date,
              evidence: [form.is_trial ? "무료 체험 중 — 직접 추가" : "직접 추가한 구독"],
            }),
          ].sort((a, b) => a.next_payment_date.localeCompare(b.next_payment_date)),
        }),
      );
      setNotice(`'${form.service}'를 추가했어요.`);
      return true;
    }
    try {
      applyResult(await api("/api/subscriptions/manual/", jsonPost({ ...form, amount: form.amount || null })));
      setNotice(`'${form.service}'를 추가했어요.`);
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    }
  }

  async function removeManualSubscription(sub) {
    if (offlineDemo) {
      setResult((current) =>
        finalizeLocal({
          ...current,
          subscriptions: current.subscriptions.filter((item) => item.manual_id !== sub.manual_id),
        }),
      );
      return;
    }
    try {
      const data = await api(`/api/subscriptions/manual/?id=${sub.manual_id}`, { method: "DELETE" });
      if (data.subscriptions) applyResult(data);
      else setResult((cur) => ({ ...cur, subscriptions: [], alerts: [], monthly_total: 0, fixed_total: 0 }));
    } catch (e) {
      setError(e.message);
    }
  }

  async function resetData() {
    const ok = window.confirm(
      "올린 명세서, 확인한 서비스, 해지 표시를 모두 지울까요?\n지운 데이터는 되돌릴 수 없어요.",
    );
    if (!ok) return;
    // 내 계정의 명세서, 후보 선택 결과, 해지 표시를 모두 지워 처음 상태로 되돌립니다.
    await Promise.all(
      [
        "/api/statements/",
        "/api/merchant-aliases/",
        "/api/subscriptions/state/",
        "/api/subscriptions/kind/",
        "/api/subscriptions/manual/",
      ].map(
        (path) => api(path, { method: "DELETE" }).catch(() => {}),
      ),
    );
    setResult(null);
    setOfflineDemo(false);
    setError("");
    setNotice("");
    setScreen("onboarding");
    window.location.hash = PAGE_IDS[0];
  }

  async function connectDemo() {
    if (connecting) return;
    setConnecting(true);
    setConnectStep(0);
    for (let step = 1; step <= 3; step += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 850));
      setConnectStep(step);
    }
    await loadDemo();
    setScreen("dashboard");
    setConnecting(false);
  }

  useEffect(() => {
    onAuthLost = () => {
      setUser(null);
      setResult(null);
      pendingCancellation.current = null;
      setCancelPrompt(null);
      setScreen("auth");
    };
    checkSession();
    return () => {
      onAuthLost = () => {};
    };
  }, []);

  if (screen === "checking")
    return (
      <main className="onboarding-shell">
        <LoadingState title="로그인 상태를 확인하고 있어요" />
      </main>
    );

  if (screen === "auth")
    return (
      <AuthScreen
        inviteRequired={inviteRequired}
        onAuthenticated={(nextUser) => {
          setUser(nextUser);
          enterApp();
        }}
      />
    );

  if (screen === "onboarding")
    return (
      <Onboarding
        connecting={connecting}
        step={connectStep}
        onConnect={connectDemo}
        demoName={demoName}
        onDemoChange={setDemoName}
        onUpload={uploadFromOnboarding}
        uploading={loading}
        username={user?.username}
        onLogout={logout}
        error={error}
      />
    );

  const subscriptions = result?.subscriptions ?? [];
  const active = subscriptions.filter((s) => s.status !== "cancelled");
  const current = active.filter((s) => s.kind !== "fixed");
  const fixedRows = active.filter((s) => s.kind === "fixed");
  const sortedCurrent = [...current].sort((a, b) => {
    // 서비스가 확정되지 않은 구독을 맨 위에 모은다 (UAT 20)
    const reviewDiff = Number(b.confidence !== "high") - Number(a.confidence !== "high");
    if (reviewDiff) return reviewDiff;
    if (subscriptionSort === "date") {
      return (b.last_charge_date ?? "").localeCompare(a.last_charge_date ?? "");
    }
    if (subscriptionSort === "oldest") {
      return (a.last_charge_date ?? "").localeCompare(b.last_charge_date ?? "");
    }
    return Number(b.amount ?? 0) - Number(a.amount ?? 0);
  });
  const cancelled = subscriptions.filter((s) => s.status === "cancelled");
  // "구독 중" 카드를 누르면 페이지를 바꾸지 않고 내 구독 섹션으로 스크롤한다 (UAT 19)
  const scrollToSubscriptions = (event) => {
    const target = document.getElementById("section-subscriptions");
    if (!target) return; // 다른 페이지에서는 링크(#subscriptions)로 이동
    event.preventDefault();
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const alertKey = (alert) =>
    [alert.type, alert.merchant, alert.service, alert.amount, alert.date, alert.message].join("|");
  const dismissedKeys = new Set(dismissedAlerts.map((item) => item.key));
  const alerts = (result?.alerts ?? []).filter((alert) => !dismissedKeys.has(alertKey(alert)));
  const resolvedAlerts = dismissedAlerts
    .map((item) => ({
      ...item,
      alert: item.alert ?? (result?.alerts ?? []).find((alert) => alertKey(alert) === item.key),
    }))
    .filter((item) => item.alert)
    .sort((a, b) => (b.resolvedAt ?? "").localeCompare(a.resolvedAt ?? ""));
  const dismissAlert = (alert) => {
    const key = alertKey(alert);
    if (dismissedKeys.has(key)) return;
    const next = [...dismissedAlerts, { key, alert, resolvedAt: new Date().toISOString() }];
    setDismissedAlerts(next);
    try {
      localStorage.setItem("dongguma:dismissed-alerts", JSON.stringify(next));
    } catch {
      // 저장소를 사용할 수 없는 환경에서도 현재 화면에서는 숨긴다.
    }
  };
  const statements = result?.statements ?? [];
  const onlyDemo =
    statements.length > 0 && statements.every((s) => DEMO_NAMES.has(s.filename));

  // 대시보드는 모든 섹션을 모아 보여 주고, 각 탭은 자기 섹션만 보여 준다.
  const showOn = (id) => page === PAGE_IDS[0] || page === id;

  const goTo = (id) => {
    window.location.hash = id;
  };
  const goToItem = (id, key) => goTo(key ? `${id}/${encodeURIComponent(key)}` : id);
  const reviewSubscriptions = () => {
    requestReview();
    goTo("subscriptions");
  };
  // 터치 화면은 호버로 닫을 수 없으니 이동하면서 닫는다
  const closeSidebarOnTouch = () => {
    if (window.matchMedia("(hover: none)").matches) sidebar.setOpen(false);
  };

  return (
    <div className={`app-shell${sidebar.open ? " sidebar-open" : ""}${sidebar.pinned ? " sidebar-pinned" : ""}`}>
      <button
        className="icon-button menu-button"
        type="button"
        aria-label={sidebar.pinned ? "사이드바 고정 해제" : "사이드바 고정"}
        aria-expanded={sidebar.open}
        aria-pressed={sidebar.pinned}
        aria-controls="app-sidebar"
        title={sidebar.pinned ? "사이드바 고정 해제" : "사이드바 고정"}
        onClick={sidebar.togglePin}
        onPointerEnter={(e) => {
          if (e.pointerType === "mouse") sidebar.show(); // 터치는 클릭으로만 연다
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") sidebar.leaveButton();
        }}
      >
        <SidebarIcon />
      </button>
      <aside
        className="sidebar"
        id="app-sidebar"
        onMouseEnter={sidebar.show}
        onMouseLeave={sidebar.hideSoon}
        onFocus={(e) => {
          if (e.target.matches(":focus-visible")) sidebar.show(); // 키보드 Tab 으로 들어올 때
        }}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget) && !e.currentTarget.matches(":hover"))
            sidebar.hideSoon();
        }}
      >
        <a className="brand" href={`#${PAGE_IDS[0]}`} aria-label="돈구마 대시보드로">
          <span className="brand-mark">
            <img className="brand-logo-image" src="/dongguma-logo.png" alt="" />
          </span>
          <span>돈구마</span>
        </a>
        <div className="side-label">관리</div>
        <nav className="side-nav" aria-label="메인 메뉴">
          {NAV_ITEMS.map((item) => (
            <a
              key={item.id}
              className={`nav-item${page === item.id ? " active" : ""}`}
              href={`#${item.id}`}
              aria-current={page === item.id ? "page" : undefined}
              onClick={closeSidebarOnTouch}
            >
              <span className="nav-icon"><IconImage name={item.icon} /></span>
              {item.label}
              {item.id === "insights" && alerts.length > 0 && (
                <span className="nav-count">{alerts.length}</span>
              )}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          {(onlyDemo || offlineDemo) && (
            <div className="demo-side-card">
              <span className="demo-dot" />
              데모 데이터
              <p>가상 결제 내역이에요.</p>
            </div>
          )}
          <div className="profile-row">
            <a
              className={`profile-link${page === ACCOUNT_PAGE.id ? " active" : ""}`}
              href={`#${ACCOUNT_PAGE.id}`}
              aria-label={`${user?.username} ${ACCOUNT_PAGE.label}`}
              aria-current={page === ACCOUNT_PAGE.id ? "page" : undefined}
              onClick={closeSidebarOnTouch}
            >
              <span className="avatar avatar-mascot">
                <ProfileImage username={user?.username} />
              </span>
              <span className="profile-name">
                <b>{user?.username}</b>
                <small>{offlineDemo ? "서버 연결 없음" : "로그인됨"}</small>
              </span>
            </a>
            <button type="button" className="logout-button" onClick={logout}>
              로그아웃
            </button>
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <div className="breadcrumb">
              <a href={`#${PAGE_IDS[0]}`} aria-label="돈구마 대시보드로">돈구마</a> <span>/</span> {PAGES.find((item) => item.id === page).label}
            </div>
          </div>
          <div className="top-actions">
            {(onlyDemo || offlineDemo) && (
              <span className="demo-pill">
                <span className="demo-dot" />
                데모 데이터
              </span>
            )}
            <a className="replay-onboarding top-logout" href={`#${ACCOUNT_PAGE.id}`}>
              계정
            </a>
            <button className="replay-onboarding top-logout" type="button" onClick={logout}>
              로그아웃
            </button>
            <button
              className="icon-button"
              type="button"
              aria-label={`알림 ${alerts.length}건 보기`}
              aria-haspopup="dialog"
              aria-expanded={alertsOpen}
              title="알림 보기"
              onClick={showAlerts}
            >
              <BellIcon />
              {alerts.length > 0 && <i />}
            </button>
          </div>
        </header>

        <div className="page-content">
          {page === "overview" && (
            <section className="welcome-row">
              <div className="hero-copy">
                <h1>돈구마</h1>
                <p className="welcome-copy">
                  <strong className="hero-quote">“땅 파서 돈이 나오냐?”</strong>{" "}
                  돈구마는 결제 땅에서 숨은 돈을 캐낼 수 있습니다!
                </p>
              </div>
              <div className="hero-side">
                <div className="mascot-stage">
                  <img
                    className="mascot-image"
                    src="/dongguma-mascot-3d.webp"
                    alt="돈구마가 호미로 땅을 파서 동전과 지폐를 발견하고 기뻐하는 모습"
                  />
                </div>
                <div className="hero-actions">
                  <UploadButton loading={loading} onFiles={uploadStatements} primary />
                  <CardIssuerGuide />
                </div>
              </div>
            </section>
          )}

          {offlineDemo && (
            <div className="error-panel offline-panel" role="status">
              <b>CSV 미리보기</b>
              <span>
                백엔드 연결 전이라 저장소의 {DEMO_FILENAME}를 브라우저에서
                분석해 보여드려요. 명세서 관리는 서버를 켜야 쓸 수 있어요.
              </span>
            </div>
          )}
          {notice && (
            <div className="error-panel offline-panel" role="status">
              <b>알림</b>
              <span>{notice}</span>
              {undo && undo.notice === notice && (
                <button
                  type="button"
                  onClick={async () => {
                    if (await setSubscriptionStatus(undo.sub, "active")) {
                      setUndo(null);
                      setNotice("");
                    }
                  }}
                >
                  되돌리기
                </button>
              )}
              <button type="button" onClick={() => setNotice("")}>
                닫기
              </button>
            </div>
          )}
          {error && (
            <div className="error-panel" role="alert">
              <b>처리하지 못했어요</b>
              <span>{error}</span>
              <button type="button" onClick={() => setError("")}>
                닫기
              </button>
            </div>
          )}

          {page === ACCOUNT_PAGE.id ? (
            <AccountPage
              user={user}
              offline={offlineDemo}
              statements={statements}
              onReset={resetData}
              onLogout={logout}
            />
          ) : loading && !result ? (
            <LoadingState />
          ) : (
            result && (
              <>
                {page === "overview" && (
                  <AlertsSection
                    alerts={alerts}
                    limit={DASHBOARD_ALERT_LIMIT}
                    onReview={reviewSubscriptions}
                    onDismiss={dismissAlert}
                  />
                )}
                {page === "insights" && (
                  <AlertsPage
                    alerts={alerts}
                    resolved={resolvedAlerts}
                    onReview={reviewSubscriptions}
                    onDismiss={dismissAlert}
                  />
                )}

                {page === "overview" && (
                  <section className="summary-grid" aria-label="구독 요약">
                    <a
                      className="summary-card summary-card-link primary-summary"
                      href="#analysis"
                      aria-label="소비 분석으로 이동"
                    >
                      <div className="summary-label">
                        매달 나가는 구독료
                      </div>
                      <strong>{won(result.monthly_total)}</strong>
                      <div className="summary-foot">
                        {result.fixed_total
                          ? `고정 지출 ${won(result.fixed_total)}은 따로 봐요`
                          : "해지한 구독을 뺀 월 환산 금액"}
                      </div>
                      <span className="summary-arrow" aria-hidden="true"><i>→</i></span>
                      <div className="summary-decoration" aria-hidden="true">
                        ₩
                      </div>
                    </a>
                    <a
                      className="summary-card summary-card-link"
                      href="#subscriptions"
                      aria-label="내 구독 목록으로 이동"
                      onClick={(e) => scrollToSubscriptions(e)}
                    >
                      <div className="summary-label">
                        구독 중
                      </div>
                      <strong>
                        {current.length}
                        <small>건</small>
                      </strong>
                      <div className="summary-foot">
                        {cancelled.length
                          ? `해지한 구독 ${cancelled.length}건 제외`
                          : "목록에서 하나씩 볼 수 있어요"}
                      </div>
                      <span className="summary-arrow" aria-hidden="true"><i>→</i></span>
                    </a>
                    <a
                      className="summary-card summary-card-link coral-summary"
                      href="#insights"
                      aria-label="새로 확인할 알림으로 이동"
                    >
                      <div className="summary-label">
                        확인할 항목
                      </div>
                      <strong>
                        {alerts.length}
                        <small>건</small>
                      </strong>
                      <div className="summary-foot">
                        {alerts.length ? "새 알림을 확인해 주세요" : "모두 확인했어요"}
                      </div>
                      <span className="summary-arrow" aria-hidden="true"><i>→</i></span>
                    </a>
                  </section>
                )}

                {showOn("analysis") && (
                  <>
                    {page === "analysis" && (
                      <TrendPanel
                        subscriptions={subscriptions}
                        periodStart={statements.map((s) => s.period_start).filter(Boolean).sort()[0]}
                        asOf={result.as_of}
                        continues={countsTowardTotal}
                        selectedKey={routeItem}
                        onSelect={(key) => goToItem("analysis", key)}
                        renderAction={(sub) =>
                          sub.status === "cancelled" ? null : (
                            <>
                              <button type="button" className="ghost-button" onClick={() => goToItem("subscriptions", itemKey(sub))}>
                                구독 상세 보기
                              </button>
                              {sub.confidence === "high" ? (
                                <CancelAction
                                  cancel={sub.cancel}
                                  onVisit={() => {
                                    pendingCancellation.current = { sub, left: false };
                                  }}
                                  onDone={() => markAlreadyCancelled(sub)}
                                />
                              ) : (
                                <button type="button" className="ghost-button" onClick={reviewSubscriptions}>
                                  실제 서비스 고르기
                                </button>
                              )}
                            </>
                          )
                        }
                      />
                    )}
                    <ShareAnalysis
                      subscriptions={current}
                      total={result.monthly_total}
                      onSelect={(key) => goToItem("analysis", key)}
                    />
                  </>
                )}

                {showOn("subscriptions") && (
                  <div id="section-subscriptions" className="scroll-section">
                    <div className="section-heading">
                      <div>
                        <p className="eyebrow">YOUR SUBSCRIPTIONS</p>
                        <h2>내 구독</h2>
                      </div>
                      <div className="subscription-heading-actions">
                        <label className="subscription-sort">
                          <span>정렬</span>
                          <select
                            aria-label="내 구독 정렬 기준"
                            value={subscriptionSort}
                            onChange={(event) => setSubscriptionSort(event.target.value)}
                          >
                            <option value="amount">결제액 순</option>
                            <option value="date">최근 결제일 순</option>
                            <option value="oldest">오래된 결제 순</option>
                          </select>
                        </label>
                        <span className="list-count">{current.length}개 서비스</span>
                        <button type="button" className="ghost-button" onClick={() => setAdding((v) => !v)}>
                          {adding ? "닫기" : "+ 구독 직접 추가"}
                        </button>
                      </div>
                    </div>
                    {adding && (
                      <AddSubscriptionForm
                        onAdd={async (form) => {
                          const ok = await addManualSubscription(form);
                          if (ok) setAdding(false);
                        }}
                      />
                    )}
                    <section className="subscription-panel">
                      <div className="table-head">
                        <span>서비스</span>
                        <span>결제 금액</span>
                        <span>최근 결제일</span>
                        <span>상태</span>
                        <span>해지</span>
                      </div>
                      {current.length === 0 ? (
                        <div className="empty-state">아직 발견된 구독이 없어요.</div>
                      ) : (
                        sortedCurrent.map((sub) => (
                          <Subscription
                            // 페이지를 옮기면 새로 그려서, 펼쳐 둔 후보 줄·상세가 접힌 상태로 돌아간다
                            key={`${page}-${sub.merchant}-${sub.amount}`}
                            sub={sub}
                            offline={offlineDemo}
                            reviewRequestedAt={reviewRequestedAt}
                            focused={page === "subscriptions" && routeItem === itemKey(sub)}
                            onStatus={setSubscriptionStatus}
                            onAlreadyCancelled={markAlreadyCancelled}
                            onCancelVisit={(target) => { pendingCancellation.current = { sub: target, left: false }; }}
                            onKind={setSubscriptionKind}
                            onRemoveManual={removeManualSubscription}
                            onConfirmed={(next, target) => {
                              if (offlineDemo && typeof next === "string") {
                                setResult((cur) =>
                                  finalizeLocal({
                                    ...cur,
                                    subscriptions: cur.subscriptions.map((item) =>
                                      item.merchant === target.merchant &&
                                      item.amount === target.amount
                                        ? {
                                            ...item,
                                            service: next,
                                            confidence: "high",
                                            candidates: [{ service: next, confidence: "high" }],
                                            cancel: {
                                              via: "app",
                                              url: null,
                                              host: null,
                                              verified: false,
                                              steps: `${next} 앱 > 설정 > 구독·멤버십 관리에서 해지`,
                                            },
                                          }
                                        : item,
                                    ),
                                  }),
                                );
                              } else applyResult(next);
                            }}
                          />
                        ))
                      )}
                    </section>
                    {fixedRows.length > 0 && (
                      <details className="cancelled-panel fixed-panel" open>
                        <summary>
                          고정 지출 {fixedRows.length}개 · 월 {won(result.fixed_total)}{" "}
                          <small>월세·통신비처럼 매달 나가지만 구독은 아니라서 구독료 합계에 넣지 않았어요</small>
                        </summary>
                        {fixedRows.map((sub) => (
                          <div className="cancelled-row" key={`${sub.merchant}-${sub.amount}`}>
                            <ServiceMark name={sub.service} />
                            <div className="service-text">
                              <b>{sub.service}</b>
                              <small>
                                {won(sub.amount)} · 최근 결제 {fullDate(sub.last_charge_date)}
                              </small>
                            </div>
                            <button type="button" className="ghost-button" onClick={() => setSubscriptionKind(sub, "subscription")}>
                              구독으로 옮기기
                            </button>
                          </div>
                        ))}
                      </details>
                    )}
                    {cancelled.length > 0 && (
                      <details className="cancelled-panel">
                        <summary>
                          해지한 구독 {cancelled.length}개{" "}
                          <small>명세서를 다시 올려도 목록에 돌아오지 않아요</small>
                        </summary>
                        {cancelled.map((sub) => (
                          <div className="cancelled-row" key={`${sub.merchant}-${sub.amount}`}>
                            <ServiceMark name={sub.service} />
                            <div className="service-text">
                              <b>{sub.service}</b>
                              <small>
                                {fullDate(sub.status_changed_on)} 해지 표시 · 마지막 결제{" "}
                                {fullDate(sub.last_charge_date)}
                              </small>
                            </div>
                            <button
                              type="button"
                              className="ghost-button"
                              onClick={() => setSubscriptionStatus(sub, "active")}
                            >
                              다시 구독 중이에요
                            </button>
                          </div>
                        ))}
                      </details>
                    )}
                  </div>
                )}

                {showOn("statements") && (
                  <StatementsSection
                    statements={statements}
                    offline={offlineDemo}
                    loading={loading}
                    onDelete={deleteStatement}
                    onFiles={uploadStatements}
                    onReloadDemo={loadDemo}
                    demoName={demoName}
                    onDemoChange={setDemoName}
                  />
                )}

                <footer className="page-footer">
                  <span className="footer-lock">⌑</span>{" "}
                  {onlyDemo || offlineDemo ? (
                    <>
                      데모 명세서(<b>{offlineDemo ? DEMO_FILENAME : statements.map((s) => s.filename).join(", ")}</b>)는
                      실제 금융 정보가 아닌 가상 결제 내역이에요.
                    </>
                  ) : (
                    <>직접 올린 명세서 {statements.length}개의 결제 내역을 분석했어요.</>
                  )}
                </footer>
              </>
            )
          )}
        </div>
      </main>
      {cancelPrompt && (
        <CancelConfirmation
          sub={cancelPrompt}
          onClose={() => setCancelPrompt(null)}
          onConfirm={async () => {
            const saved = await setSubscriptionStatus(cancelPrompt, "cancelled");
            if (saved) setCancelPrompt(null);
            return saved;
          }}
        />
      )}
      <AlertsDrawer
        open={alertsOpen}
        alerts={alerts}
        onDismiss={dismissAlert}
        onClose={() => setAlertsOpen(false)}
        onReview={() => {
          setAlertsOpen(false);
          reviewSubscriptions();
        }}
      />
    </div>
  );
}

function AccountPage({ user, offline, statements, onReset, onLogout }) {
  return (
    <section className="account-page">
      <div className="section-heading compact">
        <div>
          <p className="eyebrow">ACCOUNT</p>
          <h2>{ACCOUNT_PAGE.label}</h2>
        </div>
      </div>

      <article className="account-card account-profile">
        <span className="avatar avatar-mascot account-avatar">
          <ProfileImage username={user?.username} />
        </span>
        <div className="account-profile-text">
          <b>{user?.username}</b>
          <small>{offline ? "서버 연결 없음" : "로그인됨"}</small>
        </div>
        {!offline && (
          <dl className="account-facts">
            <div>
              <dt>가입일</dt>
              <dd>{fullDate(user?.date_joined)}</dd>
            </div>
            <div>
              <dt>가져온 명세서</dt>
              <dd>{statements.length}개</dd>
            </div>
          </dl>
        )}
      </article>

      {offline ? (
        <article className="account-card">
          <h3>서버 연결이 필요해요</h3>
          <p>비밀번호 변경과 데이터 초기화는 백엔드 서버를 켜고 로그인한 뒤 쓸 수 있어요.</p>
        </article>
      ) : (
        <>
          <PasswordForm username={user?.username} />
          <article className="account-card">
            <h3>데이터 초기화</h3>
            <p>이 계정의 명세서, 확인한 서비스, 해지 표시를 모두 지워요. 지운 데이터는 되돌릴 수 없어요.</p>
            <button type="button" className="ghost-button" onClick={onReset}>
              데이터 초기화
            </button>
          </article>
        </>
      )}

      <article className="account-card">
        <h3>로그아웃</h3>
        <p>{offline ? "데모 화면을 닫고 로그인 화면으로 돌아가요." : "이 브라우저에서 로그아웃해요."}</p>
        <button type="button" className="ghost-button" onClick={onLogout}>
          로그아웃
        </button>
      </article>
    </section>
  );
}

function PasswordForm({ username }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [fields, setFields] = useState({});
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setDone(false);
    setError("");
    setFields({});
    if (next !== confirm) {
      setFields({ confirm: ["새 비밀번호가 서로 달라요."] });
      return;
    }
    setBusy(true);
    try {
      await api("/api/auth/password/", {
        ...jsonPost({ current_password: current, new_password: next }),
      });
      setCurrent("");
      setNext("");
      setConfirm("");
      setDone(true);
    } catch (err) {
      if (err.data?.fields) setFields(err.data.fields);
      else setError(isNetworkError(err) ? "서버에 연결하지 못했어요." : err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="account-card auth-card account-password" onSubmit={submit} noValidate>
      <h3>비밀번호 변경</h3>
      <input type="text" name="username" autoComplete="username" value={username ?? ""} readOnly hidden />
      <label>
        현재 비밀번호
        <input
          type="password"
          name="current-password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          aria-invalid={Boolean(fields.current_password)}
        />
        {fields.current_password && <small className="field-error">{fields.current_password.join(" ")}</small>}
      </label>
      <label>
        새 비밀번호
        <input
          type="password"
          name="new-password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          aria-invalid={Boolean(fields.new_password)}
        />
        {fields.new_password ? (
          <small className="field-error">{fields.new_password.join(" ")}</small>
        ) : (
          <small>8자 이상, 흔하거나 숫자로만 된 비밀번호는 쓸 수 없어요.</small>
        )}
      </label>
      <label>
        새 비밀번호 확인
        <input
          type="password"
          name="confirm-password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          aria-invalid={Boolean(fields.confirm)}
        />
        {fields.confirm && <small className="field-error">{fields.confirm.join(" ")}</small>}
      </label>
      {error && (
        <p className="auth-error" role="alert">
          {error}
        </p>
      )}
      {done && (
        <p className="account-success" role="status">
          비밀번호를 바꿨어요. 다른 기기에서는 다시 로그인해야 해요.
        </p>
      )}
      <button type="submit" className="ghost-button" disabled={busy || !current || !next || !confirm}>
        {busy ? "바꾸는 중…" : "비밀번호 변경"}
      </button>
    </form>
  );
}

function SidebarIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="3.5" y="5" width="17" height="14" rx="3" stroke="currentColor" strokeWidth="1.8" />
      <path d="M9.5 5v14" stroke="currentColor" strokeWidth="1.8" />
    </svg>
  );
}

function BellIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path
        d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15L6 16Z M10 20a2 2 0 0 0 4 0"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function UploadButton({ loading, onFiles, primary }) {
  return (
    <label
      className={`refresh-button upload-button${primary ? " primary-button" : ""}${loading ? " disabled" : ""}`}
    >
      <input
        type="file"
        accept=".csv,.xls,.xlsx,.png,.jpg,.jpeg,.webp,.heic"
        multiple
        disabled={loading}
        onChange={(e) => {
          onFiles([...(e.target.files ?? [])]);
          e.target.value = "";
        }}
      />
      <span className={loading ? "spin" : ""}>{loading ? "↻" : "⇪"}</span> 내 명세서
      올리기
    </label>
  );
}

function CardIssuerGuide() {
  return (
    <details className="issuer-guide">
      <summary className="refresh-button">
        <IconImage name="document" /> 명세서 받으러 가기
      </summary>
      <div className="issuer-menu">
        <p>
          카드사 홈페이지 로그인 → <b>이용내역 조회</b> → 기간을 <b>최근 12개월</b>로
          정하고 <b>엑셀/CSV 다운로드</b>
        </p>
        <ul>
          {CARD_ISSUERS.map((issuer) => (
            <li key={issuer.name}>
              <a href={issuer.url} target="_blank" rel="noreferrer">
                {issuer.name}
                <small>{hostOf(issuer.url)}</small>
                <span>↗</span>
              </a>
            </li>
          ))}
        </ul>
        <small className="issuer-note">
          여러 달 치 파일을 한 번에 골라 올릴 수 있어요. 겹치는 결제는 자동으로
          한 번만 저장돼요.
        </small>
      </div>
    </details>
  );
}

// limit 이 있으면(대시보드) 급한 알림 몇 건만 보여 주고 나머지는 알림 페이지로 보낸다.
function AlertsSection({ alerts, limit, onReview, onDismiss }) {
  const rank = (alert) => {
    const i = ALERT_PRIORITY.indexOf(alert.type);
    return i === -1 ? ALERT_PRIORITY.length : i;
  };
  const shown = limit ? [...alerts].sort((a, b) => rank(a) - rank(b)).slice(0, limit) : alerts;
  const hidden = alerts.length - shown.length;
  return (
    <section className="alerts-section" aria-label="알림">
      <div className="section-heading compact">
        <div>
          <p className="eyebrow">ALERTS</p>
          <h2>새로 확인할 알림</h2>
        </div>
        <span className="list-count">{alerts.length}건</span>
      </div>
      <AlertList alerts={shown} onReview={onReview} onDismiss={onDismiss} />
      {hidden > 0 && (
        <a className="alerts-more" href="#insights">
          나머지 알림 {hidden}건 모두 보기 →
        </a>
      )}
    </section>
  );
}

// 알림 페이지: 새로 확인할 알림을 위에, 체크해서 닫은 알림을 아래 "해결된 알림"에 모아 둔다.
function AlertsPage({ alerts, resolved, onReview, onDismiss }) {
  return (
    <>
      <AlertsSection alerts={alerts} onReview={onReview} onDismiss={onDismiss} />
      <section className="alerts-section resolved-alerts" aria-label="해결된 알림">
        <div className="section-heading compact">
          <div>
            <p className="eyebrow">RESOLVED</p>
            <h2>해결된 알림</h2>
          </div>
          <span className="list-count">{resolved.length}건</span>
        </div>
        {resolved.length === 0 ? (
          <div className="alert-card calm">
            <span className="alert-icon"><IconImage name="check" /></span>
            <div>
              <b>아직 해결한 알림이 없어요</b>
              <small>새 알림에서 ✓를 누르면 여기에 기록이 남아요.</small>
            </div>
          </div>
        ) : (
          <ul className="alert-list">
            {resolved.map(({ key, alert, resolvedAt }) => {
              const meta = ALERT_META[alert.type] ?? ALERT_META.needs_review;
              return (
                <li className={`alert-card ${meta.tone} resolved`} key={key}>
                  <span className="alert-icon">{meta.icon}</span>
                  <div>
                    <span className="alert-kicker">
                      {meta.label} · {fullDate(alert.date)}
                    </span>
                    <b>{alert.message}</b>
                  </div>
                  <span className="resolved-badge">
                    ✓ 확인함{resolvedAt ? ` · ${localDate(resolvedAt)}` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </>
  );
}

function AlertList({ alerts, onReview, onDismiss }) {
  if (alerts.length === 0)
    return (
      <div className="alert-card calm">
        <span className="alert-icon"><IconImage name="check" /></span>
        <div>
          <b>새로 알릴 내용이 없어요</b>
          <small>금액 변경이나 놓친 결제가 생기면 여기에 먼저 알려드릴게요.</small>
        </div>
      </div>
    );
  return (
    <ul className="alert-list">
      {alerts.map((alert, index) => {
        const meta = ALERT_META[alert.type] ?? ALERT_META.needs_review;
        return (
          <li className={`alert-card ${meta.tone}`} key={`${alert.type}-${alert.merchant}-${alert.amount}-${index}`}>
            <span className="alert-icon">{meta.icon}</span>
            <div>
              <span className="alert-kicker">
                {meta.label} · {fullDate(alert.date)}
              </span>
              <b>{alert.message}</b>
            </div>
            {alert.type === "needs_review" ? (
              <button type="button" className="ghost-button" onClick={onReview}>
                확인하러 가기 →
              </button>
            ) : (
              <button
                type="button"
                className="alert-dismiss"
                aria-label={`${alert.service} 알림 확인 및 닫기`}
                title="확인했어요"
                onClick={() => onDismiss(alert)}
              >
                ✓
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// 알림 창 목록: 날짜순으로 "예정"과 "이전"을 나눈다. 카드 대신 구분선으로 이어지는 한 줄 목록이다.
function InboxList({ alerts, onReview, onDismiss }) {
  if (alerts.length === 0)
    return (
      <div className="inbox-empty">
        <IconImage name="check" />
        <b>새로 알릴 내용이 없어요</b>
        <small>금액 변경이나 놓친 결제가 생기면 여기에 먼저 알려드릴게요.</small>
      </div>
    );
  const today = todayKey();
  const sorted = [...alerts].sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));
  const groups = [
    { label: "예정", items: sorted.filter((a) => a.date > today).reverse() },
    { label: "이전", items: sorted.filter((a) => !(a.date > today)) },
  ].filter((group) => group.items.length > 0);
  return groups.map((group) => (
    <section className="inbox-group" key={group.label} aria-label={group.label}>
      <h3>{group.label}</h3>
      <ul>
        {group.items.map((alert, index) => {
          const meta = ALERT_META[alert.type] ?? ALERT_META.needs_review;
          const review = alert.type === "needs_review";
          return (
            <li
              className={`inbox-item${review ? "" : " can-dismiss"}`}
              key={`${alert.type}-${alert.merchant}-${alert.amount}-${index}`}
            >
              <span className={`alert-card-icon ${meta.tone}`}>
                <span className="alert-icon">{meta.icon}</span>
              </span>
              <div className="inbox-text">
                <b>{meta.label}</b>
                <p>{alert.message}</p>
                {review && (
                  <button type="button" className="inbox-link" onClick={onReview}>
                    확인하러 가기 →
                  </button>
                )}
              </div>
              <span className="inbox-meta">
                {alert.date && <time dateTime={alert.date}>{shortDate(alert.date)}</time>}
                <i aria-hidden="true" />
              </span>
              {!review && (
                <button
                  type="button"
                  className="alert-dismiss"
                  aria-label={`${alert.service} 알림 확인 및 닫기`}
                  title="확인했어요"
                  onClick={() => onDismiss(alert)}
                >
                  ✓
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  ));
}

// 네이티브 <dialog> 라서 포커스 가두기·Esc 닫기·닫은 뒤 포커스 복귀를 브라우저가 처리한다.
function AlertsDrawer({ open, alerts, onClose, onReview, onDismiss }) {
  const dialogRef = useRef(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    if (open && !dialog.open) {
      dialog.showModal();
      dialog.focus(); // 첫 버튼에 외곽선이 생기지 않게 창 자체에 둔다
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={dialogRef}
      tabIndex={-1}
      className="alerts-drawer"
      aria-labelledby="alerts-drawer-title"
      onClose={onClose}
      onClick={(e) => {
        if (e.target === dialogRef.current) onClose(); // 창 바깥 클릭
      }}
    >
      <div className="alerts-drawer-panel">
        <header className="alerts-drawer-head">
          <h2 id="alerts-drawer-title">
            알림 {alerts.length > 0 && <small>{alerts.length}</small>}
          </h2>
          <a className="inbox-all" href="#insights" onClick={onClose}>
            전체 보기
          </a>
          <button type="button" className="alerts-drawer-close" aria-label="알림 닫기" title="닫기" onClick={onClose}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l6 6-6 6M13 6l6 6-6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </header>
        <div className="alerts-drawer-body">
          <InboxList alerts={alerts} onReview={onReview} onDismiss={onDismiss} />
        </div>
      </div>
    </dialog>
  );
}

// 색이 8개뿐이라 그보다 많으면 작은 항목을 "기타"로 묶는다.
function shareItems(subscriptions) {
  const items = subscriptions
    .filter((s) => s.share != null)
    .sort((a, b) => b.share - a.share)
    .map((s) => ({
      key: itemKey(s),
      name: s.service,
      share: s.share,
      amount: s.monthly_amount,
    }));
  if (items.length <= SHARE_COLORS.length) return items;
  const rest = items.slice(SHARE_COLORS.length - 1);
  const sum = (field) => rest.reduce((total, item) => total + item[field], 0);
  return [
    ...items.slice(0, SHARE_COLORS.length - 1),
    { key: "others", name: `기타 ${rest.length}개`, share: Math.round(sum("share") * 10) / 10, amount: sum("amount") },
  ];
}

const PIE_SIZE = 220;
const PIE_CENTER = PIE_SIZE / 2;
const PIE_RADIUS = PIE_CENTER - 2;

function pieSlicePath(from, to) {
  const point = (ratio) => {
    const angle = 2 * Math.PI * ratio - Math.PI / 2; // 12시 방향에서 시계 방향으로
    return `${PIE_CENTER + PIE_RADIUS * Math.cos(angle)} ${PIE_CENTER + PIE_RADIUS * Math.sin(angle)}`;
  };
  const arc = (large, end) => `A ${PIE_RADIUS} ${PIE_RADIUS} 0 ${large} 1 ${point(end)}`;
  // 조각이 하나뿐이면 시작과 끝이 겹쳐 호가 그려지지 않으므로 반원 둘로 그린다
  if (to - from > 0.9999) return `M ${point(0)} ${arc(0, 0.5)} ${arc(0, 1)} Z`;
  return `M ${PIE_CENTER} ${PIE_CENTER} L ${point(from)} ${arc(to - from > 0.5 ? 1 : 0, to)} Z`;
}

function ShareAnalysis({ subscriptions, total, onSelect }) {
  // "기타"로 묶인 조각은 한 구독이 아니라서 전체 추이로 보낸다
  const select = (key) => onSelect(key === "others" ? null : key);
  const [active, setActive] = useState(null);
  const [tip, setTip] = useState(null);
  const items = shareItems(subscriptions);
  if (!items.length) return null;
  const shareSum = items.reduce((sum, item) => sum + item.share, 0);
  const slices = items.reduce((list, item, i) => {
    const from = list.at(-1)?.to ?? 0;
    return [...list, { ...item, from, to: from + item.share / shareSum, color: SHARE_COLORS[i] }];
  }, []);
  const focusClass = (key) => (!active ? "" : active === key ? " active" : " dimmed");
  const activeItem = slices.find((slice) => slice.key === active);
  return (
    <section className="analysis-panel">
      <div className="analysis-head">
        <div>
          <p className="eyebrow">SUBSCRIPTION ANALYSIS</p>
          <h2>구독 데이터 분석</h2>
        </div>
        <small>월 환산 구독료 합계 {won(total)} 대비</small>
      </div>
      <div className="share-chart">
        <div className="share-pie">
          <svg
            viewBox={`0 0 ${PIE_SIZE} ${PIE_SIZE}`}
            role="img"
            aria-label={`서비스별 구독료 비중: ${slices.map((s) => `${s.name} ${s.share}%`).join(", ")}`}
            onPointerMove={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              setTip({ x: e.clientX - box.left, y: e.clientY - box.top });
            }}
          >
            <defs>
              <linearGradient id="share-light" x1=".2" y1="0" x2=".7" y2="1">
                <stop offset="0" stopColor="#fff" stopOpacity=".1" />
                <stop offset="1" stopColor="#2b1f16" stopOpacity=".08" />
              </linearGradient>
              <filter id="share-soft" x="-20%" y="-20%" width="140%" height="140%">
                <feGaussianBlur stdDeviation="1.6" />
              </filter>
              {slices.map((slice, i) => (
                <clipPath key={slice.key} id={`share-clip-${i}`}>
                  <path d={pieSlicePath(slice.from, slice.to)} />
                </clipPath>
              ))}
            </defs>
            {/* 조각마다 왼쪽 위 모서리는 밝게, 오른쪽 아래 모서리는 어둡게 해서 도톰한 점토 판처럼 보인다 */}
            {slices.map((slice, i) => {
              const d = pieSlicePath(slice.from, slice.to);
              return (
                <g key={slice.key} className={`share-slice${slices.length === 1 ? " whole" : ""}${focusClass(slice.key)}`}>
                  <g clipPath={`url(#share-clip-${i})`}>
                    <path d={d} fill={slice.color} />
                    <path d={d} fill="url(#share-light)" />
                    <path className="share-edge dark" d={d} transform="translate(-1.5 -2)" filter="url(#share-soft)" />
                    <path className="share-edge light" d={d} transform="translate(1.5 2)" filter="url(#share-soft)" />
                  </g>
                  <path className="share-gap" d={d} />
                </g>
              );
            })}
            {/* 마우스는 커지지 않는 투명 조각이 받는다. 보이는 조각이 받으면 가장자리에서 커졌다 작아졌다 떨린다 */}
            {slices.map((slice) => (
              <path
                key={slice.key}
                className="share-hit"
                d={pieSlicePath(slice.from, slice.to)}
                onPointerEnter={() => setActive(slice.key)}
                onPointerLeave={() => setActive(null)}
                onClick={() => select(slice.key)}
              />
            ))}
          </svg>
          {activeItem && tip && (
            <div className="share-tip" style={{ left: tip.x, top: tip.y }}>
              <b>{activeItem.name}</b>
              <span>
                {activeItem.share}% · {won(activeItem.amount)}
              </span>
            </div>
          )}
        </div>
        <ol className="share-legend">
          {slices.map((slice) => (
            <li
              key={slice.key}
              className={focusClass(slice.key).trim()}
              onPointerEnter={() => {
                setTip(null);
                setActive(slice.key);
              }}
              onPointerLeave={() => setActive(null)}
            >
              <button type="button" aria-label={`${slice.name} ${slice.share}%, 구독료 추이 보기`} onClick={() => select(slice.key)}>
                <i style={{ backgroundColor: slice.color }} />
                <span title={slice.name}>{slice.name}</span>
                <b>{slice.share}%</b>
                <small>{won(slice.amount)}</small>
                <svg className="share-go" aria-hidden="true" width="6" height="10" viewBox="0 0 6 10">
                  <path d="M1 1l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function monthsBetween(start, end) {
  const [y1, m1] = start.split("-").map(Number);
  const [y2, m2] = end.split("-").map(Number);
  return (y2 - y1) * 12 + (m2 - m1) + 1;
}

function StatementsSection({ statements, offline, loading, onDelete, onFiles, onReloadDemo, demoName, onDemoChange }) {
  const starts = statements.map((s) => s.period_start).filter(Boolean).sort();
  const ends = statements.map((s) => s.period_end).filter(Boolean).sort();
  const months = starts.length ? monthsBetween(starts[0], ends.at(-1)) : 0;
  return (
    <section className="statements-section">
      <div className="section-heading">
        <div>
          <p className="eyebrow">STATEMENTS</p>
          <h2>가져온 명세서</h2>
        </div>
        {months > 0 && (
          <span className="list-count">
            {fullDate(starts[0]).slice(0, 7)} ~ {fullDate(ends.at(-1)).slice(0, 7)} · 최대 {months}개월 범위
          </span>
        )}
      </div>
      {months > 0 && months < 12 && (
        <p className="coverage-tip">
          정기 결제 주기를 정확히 판단하려면 <b>12개월치</b>를 권장해요. 현재 날짜 범위는{" "}
          {months}개월이에요. 중간에 빠진 기간이 있을 수 있어요.
        </p>
      )}
      <div className="statement-panel">
        {statements.length === 0 ? (
          <div className="empty-state">아직 가져온 명세서가 없어요.</div>
        ) : (
          statements.map((s) => (
            <div className="statement-row" key={s.id}>
              <span className="statement-icon"><IconImage name="document" /></span>
              <div className="service-text">
                <b>{s.filename}</b>
                <small>
                  {s.period_basis === "reported" ? "명세서 조회 기간" : "확인된 거래 기간"} {fullDate(s.period_start)} ~ {fullDate(s.period_end)} · 지출{" "}
                  {s.transactions}건
                  {s.uploaded_at &&
                    ` · ${new Date(s.uploaded_at).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" })} 업로드`}
                </small>
              </div>
              <button
                type="button"
                className="ghost-button"
                disabled={offline}
                title={offline ? "서버를 켜야 지울 수 있어요" : undefined}
                onClick={() => onDelete(s)}
              >
                삭제
              </button>
            </div>
          ))
        )}
      </div>
      {!offline && <DemoPicker value={demoName} onChange={onDemoChange} disabled={loading} />}
      <div className="statement-actions">
        <UploadButton loading={loading} onFiles={onFiles} />
        <button className="refresh-button" type="button" onClick={onReloadDemo} disabled={loading}>
          <span className={loading ? "spin" : ""}>↻</span> 선택한 데모 명세서 불러오기
        </button>
      </div>
    </section>
  );
}

// 연동할 데모 명세서를 고른다. 고른 파일의 설명을 아래에 보여 준다.
function DemoPicker({ value, onChange, disabled }) {
  const current = DEMO_FILES.find((file) => file.name === value);
  return (
    <div className="demo-picker">
      <label>
        연동할 데모 데이터
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
          {DEMO_GROUPS.map(({ group, files }) => (
            <optgroup label={group} key={group}>
              {files.map((file) => (
                <option value={file.name} key={file.name}>
                  {file.label}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {current && <small>{current.description}</small>}
    </div>
  );
}

const CONNECT_STEPS = [
  "가상 카드 명세서를 불러오고 있어요",
  "반복 결제와 구독 후보를 살펴보고 있어요",
  "서비스와 다음 결제일을 정리하고 있어요",
];

function Onboarding({ connecting, step, onConnect, onUpload, uploading, username, onLogout, error, demoName, onDemoChange }) {
  return (
    <main className="onboarding-shell">
      <BrandHeader>
        <span className="onboarding-user">
          <b>{username}</b>
          <button type="button" className="replay-onboarding" onClick={onLogout}>
            로그아웃
          </button>
        </span>
      </BrandHeader>
      <section className="onboarding-content">
        <div className="onboarding-copy">
          <p className="onboarding-eyebrow">HIDDEN SUBSCRIPTIONS, FOUND</p>
          <h1>
            흩어진 결제에서
            <br />
            <em>숨은 구독</em>을 찾아볼까요?
          </h1>
          <p className="onboarding-description">
            가상 결제 내역을 연결하면 돈구마가 반복 결제를 모아
            <br className="desktop-only" /> 구독 서비스와 다음 결제일을
            찾아드려요.
          </p>
          <div className="connect-source-card">
            <div className="source-icon"><IconImage name="document" /></div>
            <div className="source-copy">
              <b>데모 카드 명세서</b>
              <span>돈구마가 준비한 가상 결제 데이터</span>
            </div>
            <span className="source-badge">시연 데이터</span>
          </div>
          {!connecting && <DemoPicker value={demoName} onChange={onDemoChange} />}
          {connecting ? (
            <div className="connect-progress" aria-live="polite">
              <div className="progress-heading">
                <span className="loader" />
                <b>{CONNECT_STEPS[Math.max(0, step - 1)]}</b>
              </div>
              <div className="progress-track">
                <span style={{ width: `${Math.max(8, (step / 3) * 100)}%` }} />
              </div>
              <ol>
                {CONNECT_STEPS.map((label, index) => (
                  <li
                    className={
                      step > index ? "done" : step === index ? "current" : ""
                    }
                    key={label}
                  >
                    <i>{step > index ? "✓" : index + 1}</i>
                    {label}
                  </li>
                ))}
              </ol>
            </div>
          ) : (
            <button
              className="connect-button"
              type="button"
              onClick={onConnect}
            >
              데모 데이터 연동하기 <span>→</span>
            </button>
          )}
          {!connecting && (
            <div className="onboarding-upload">
              <span>또는 내 카드 명세서로 바로 시작</span>
              <UploadButton loading={uploading} onFiles={onUpload} />
            </div>
          )}
          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}
          <p className="onboarding-privacy">
            <span>⌑</span> 실제 금융 계정 연결 없이 가상 데이터로 먼저 둘러보거나, 내 명세서 파일(CSV·엑셀·캡처)을 바로 올릴 수 있어요.
          </p>
        </div>
        <div className="onboarding-art-wrap">
          <div className="onboarding-art-halo" />
          <img
            className="onboarding-mascot"
            src="/dongguma-mascot-3d.webp"
            alt="돈구마가 호미로 땅을 파서 금화와 지폐를 발견한 모습"
          />
          <div className="onboarding-art-caption">
            <span>돈구마의 약속</span>
            <b>
              숨은 구독과 결제일을
              <br />
              한눈에 모아드릴게요.
            </b>
          </div>
        </div>
      </section>
      <footer className="onboarding-footer">
        <span>DON GUMA</span>
        <span>가상 데이터로 경험하는 구독 관리</span>
      </footer>
    </main>
  );
}

function LoadingState({ title }) {
  return (
    <div className="loading-state">
      <span className="loader" />
      <b>{title ?? "결제 내역을 분석하고 있어요"}</b>
      {!title && <span>반복 결제와 서비스 후보를 찾는 중이에요.</span>}
    </div>
  );
}

function BrandHeader({ children }) {
  return (
    <header className="onboarding-header">
      <span className="onboarding-brand">
        <span className="onboarding-brand-mark">
          <img src="/dongguma-logo.png" alt="" />
        </span>
        돈구마
      </span>
      {children}
    </header>
  );
}

function AuthScreen({ onAuthenticated, inviteRequired }) {
  const [mode, setMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [error, setError] = useState("");
  const [fields, setFields] = useState({});
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";
  const needsInvite = signup && inviteRequired;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setFields({});
    try {
      const data = await api(`/api/auth/${mode}/`, jsonPost({ username, password, ...(needsInvite && { invite_code: inviteCode }) }));
      setPassword("");
      onAuthenticated(data.user);
    } catch (e) {
      setError(isNetworkError(e) ? "서버에 연결하지 못했어요. 백엔드가 켜져 있는지 확인해 주세요." : e.message);
      setFields(e.data?.fields ?? {});
    } finally {
      setBusy(false);
    }
  }

  function switchMode() {
    setMode(signup ? "login" : "signup");
    setError("");
    setFields({});
  }

  return (
    <main className="onboarding-shell">
      <BrandHeader />
      <section className="onboarding-content">
        <div className="onboarding-copy">
          <p className="onboarding-eyebrow">{signup ? "CREATE ACCOUNT" : "WELCOME BACK"}</p>
          <h1>
            {signup ? (
              <>
                내 구독을
                <br />
                <em>나만 보게</em> 시작해요
              </>
            ) : (
              <>
                다시 오셨네요,
                <br />
                <em>숨은 돈</em> 찾으러 가요
              </>
            )}
          </h1>
          <p className="onboarding-description">
            명세서와 구독 정보는 계정마다 따로 저장되고, 로그인한 본인만 볼 수 있어요.
          </p>
          <form className="auth-card" onSubmit={submit} noValidate>
            <label>
              아이디
              <input
                name="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                minLength={3}
                maxLength={30}
                aria-invalid={Boolean(fields.username)}
              />
              {fields.username && <small className="field-error">{fields.username.join(" ")}</small>}
              {signup && !fields.username && (
                <small>3~30자, 영문·숫자와 @ . + - _ 만 쓸 수 있어요.</small>
              )}
            </label>
            <label>
              비밀번호
              <input
                name="password"
                type="password"
                autoComplete={signup ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                aria-invalid={Boolean(fields.password)}
              />
              {fields.password && <small className="field-error">{fields.password.join(" ")}</small>}
              {signup && !fields.password && (
                <small>8자 이상, 흔하거나 숫자로만 된 비밀번호는 쓸 수 없어요.</small>
              )}
            </label>
            {needsInvite && (
              <label>
                초대 코드
                <input
                  name="invite_code"
                  autoComplete="off"
                  value={inviteCode}
                  onChange={(e) => setInviteCode(e.target.value)}
                  required
                  aria-invalid={Boolean(fields.invite_code)}
                />
                {fields.invite_code ? (
                  <small className="field-error">{fields.invite_code.join(" ")}</small>
                ) : (
                  <small>초대받은 분만 가입할 수 있어요.</small>
                )}
              </label>
            )}
            {error && !Object.keys(fields).length && (
              <p className="auth-error" role="alert">
                {error}
              </p>
            )}
            <button className="connect-button" type="submit" disabled={busy || !username || !password || (needsInvite && !inviteCode)}>
              {busy ? "확인하는 중…" : signup ? "가입하고 시작하기" : "로그인"} <span>→</span>
            </button>
          </form>
          <p className="auth-switch">
            {signup ? "이미 계정이 있나요?" : "처음이신가요?"}{" "}
            <button type="button" onClick={switchMode}>
              {signup ? "로그인" : "회원가입"}
            </button>
          </p>
        </div>
        <div className="onboarding-art-wrap">
          <div className="onboarding-art-halo" />
          <img
            className="onboarding-mascot"
            src="/dongguma-mascot-3d.webp"
            alt="돈구마가 호미로 땅을 파서 금화와 지폐를 발견한 모습"
          />
        </div>
      </section>
    </main>
  );
}

// 서비스명(또는 확인 전 가맹점 표기) -> public/logos/<파일>.png
// 3d/ 는 직접 만든 3D 타일(모서리까지 그림에 있음)이고, 나머지 로고는 각 서비스 공식 사이트의 아이콘을 받아 저장해 두었다. 화면을 열 때 외부 서버로 요청하지 않는다.
// 위에서부터 먼저 맞는 항목을 쓰므로 구체적인 이름(YouTube Music)을 일반적인 이름(YouTube)보다 위에 둔다.
const SERVICE_LOGOS = [
  [/youtube\s*music/i, "youtube-music"],
  [/youtube/i, "3d/youtube"],
  [/netflix/i, "3d/netflix"],
  [/spotify/i, "3d/spotify"],
  [/icloud/i, "3d/icloud"],
  [/apple\s*music/i, "apple-music"],
  [/apple\s*tv/i, "apple-tv"],
  [/naver|네이버/i, "3d/naver"],
  [/coupang|쿠팡/i, "3d/coupang"],
  [/disney|디즈니/i, "3d/disney-plus"],
  [/canva/i, "3d/canva"],
  [/capcut/i, "capcut"],
  [/chatgpt|openai|챗\s*(gpt|지피티)/i, "3d/chatgpt"],
  [/claude|anthropic|클로드/i, "3d/claude"],
  [/adobe/i, "adobe"],
  [/microsoft|office/i, "microsoft-365"],
  [/duolingo|듀오링고/i, "3d/duolingo"],
  [/perplexity/i, "perplexity"],
  [/kakao|카카오/i, "kakao"],
  [/tving|티빙/i, "3d/tving"],
  [/wavve|웨이브/i, "3d/wavve"],
  [/watcha|왓챠/i, "3d/watcha"],
  [/gemini|google\s*ai/i, "gemini"],
  [/grok/i, "grok"],
  [/baemin|배민|배달의민족/i, "3d/baemin"],
  [/class101/i, "class101"],
  [/ebs/i, "ebs"],
  [/speak/i, "3d/speak"],
  [/millie|(^|[^패])밀리/i, "3d/millie"],
  [/melon|멜론/i, "3d/melon"],
  [/(^|[^a-z])flo(?![a-z])|^플로(?![가-힣])/i, "3d/flo"],
  [/notion|노션/i, "3d/notion"],
  [/kurly|컬리/i, "3d/kurly"],
  // 명세서에 지점명이 붙어 나오는 매장 (예: GS25 서울대점)
  [/starbucks|스타벅스/i, "3d/starbucks"],
  [/gs\s*25|지에스\s*25/i, "3d/gs25"],
  [/^(cu|씨유)(?![a-z가-힣])/i, "3d/cu"],
  [/daiso|다이소/i, "3d/daiso"],
  [/olive\s*young|올리브\s*영/i, "3d/olive-young"],
  // 통신비 자동이체. KT 는 SKT·KTX·KT&G 와 섞이지 않게 앞뒤 글자를 본다
  [/\bskt\b|sk\s*텔레콤|sk\s*telecom/i, "3d/skt"],
  [/(^|[^a-z])kt(?![a-z&])|케이티/i, "3d/kt"],
  [/lg\s*u\s*(\+|plus|플러스)|(^|[^a-z])u\+|유플러스/i, "3d/uplus"],
  // 서비스를 확인하기 전 앱마켓 묶음 표기
  [/^apple/i, "3d/apple"],
  [/^google/i, "google-play"],
];

function ServiceMark({ name }) {
  const [failed, setFailed] = useState(null);
  const logo = SERVICE_LOGOS.find(([pattern]) => pattern.test(name || ""))?.[1];
  if (logo && failed !== logo)
    return (
      <span className={`service-mark has-logo${logo.startsWith("3d/") ? " is-3d" : ""}`}>
        <img src={`/logos/${logo}.png`} alt="" onError={() => setFailed(logo)} />
      </span>
    );
  // 로고가 없는 서비스(PG사 표기 등)는 첫 글자로 표시한다.
  const first = (name || "?")
    .replace(/[^A-Za-z가-힣0-9]/g, "")
    .slice(0, 1)
    .toUpperCase();
  return <span className="service-mark">{first}</span>;
}

const CANCEL_PLACE = {
  web: "서비스 웹사이트",
  app_store: "App Store 구독 관리",
  google_play: "Google Play 정기 결제",
  app: "서비스 앱",
  share: "공유 구독 대행사",
};

// 해지 칸: 위에 "해지하러 가기"(메인), 아래에 "이미 해지함"을 어느 줄에서나 같은 모양으로 둔다.
function CancelAction({ cancel, onVisit, onDone }) {
  const done = onDone && (
    <button type="button" className="already-cancelled" onClick={onDone}>
      이미 해지함
    </button>
  );
  if (!cancel)
    return (
      <span className="cancel-wrap">
        <span className="no-action">해지 경로 준비 중</span>
        {done}
      </span>
    );
  if (!cancel.url)
    return (
      <span className="cancel-wrap">
        <span className="cancel-app" title={cancel.steps}>
          앱에서 해지
          <small>웹 해지 불가 · 상세에서 방법 보기</small>
        </span>
        {done}
      </span>
    );
  return (
    <span className="cancel-wrap">
      <a href={cancel.url} target="_blank" rel="noreferrer" className="cancel-link" onClick={onVisit}>
        해지하러 가기 <span>↗</span>
      </a>
      {done}
    </span>
  );
}

function CancelConfirmation({ sub, onClose, onConfirm }) {
  const dialog = useRef(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} className="cancel-confirmation" aria-labelledby="cancel-confirmation-title"
      onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }}>
      <h2 id="cancel-confirmation-title">{sub.service || sub.merchant} 해지를 완료하셨나요?</h2>
      <p>서비스에서 실제로 해지를 완료했다면 돈구마에도 표시할 수 있어요.</p>
      {error && <p role="alert">저장하지 못했어요. 연결을 확인하고 다시 시도해 주세요.</p>}
      <div className="cancel-confirmation-actions">
        <button type="button" className="ghost-button" disabled={saving} onClick={onClose}>아직이에요</button>
        <button type="button" className="refresh-button primary-button" disabled={saving} onClick={async () => {
          setSaving(true);
          setError(!(await onConfirm()));
          setSaving(false);
        }}>해지했어요</button>
      </div>
    </dialog>
  );
}

// 확인하러 가기로 들어온 뒤 화면이 자리 잡고 나서 펼쳐야, 원래 접혀 있던 줄이 열리는 게 보인다
const REVIEW_OPEN_DELAY_MS = 300;

function Subscription({ sub, onConfirmed, onStatus, onAlreadyCancelled, onKind, onRemoveManual, onCancelVisit, offline, reviewRequestedAt = 0, focused = false }) {
  const rowRef = useRef(null);
  const [open, setOpen] = useState(focused); // 소비 분석의 "구독 상세 보기"로 오면 펼친 채로 시작한다
  const [everOpened, setEverOpened] = useState(focused); // 한 번 열면 닫을 때도 내용을 남겨 두어 부드럽게 접는다
  const [reviewOpen, setReviewOpen] = useState(false); // 출처 확인 줄: 해지 칸 버튼을 누르면 후보 고르기가 내려온다
  const needsReview = sub.confidence !== "high";
  useEffect(() => {
    if (focused) rowRef.current.scrollIntoView({ behavior: "instant", block: "center" });
  }, [focused]);
  useEffect(() => {
    // 방금 요청된 경우만: 나중에 메뉴로 내 구독에 다시 와도 저절로 열리지 않게 한다
    if (!needsReview || !reviewRequestedAt || Date.now() - reviewRequestedAt > 1500) return;
    const timer = window.setTimeout(() => setReviewOpen(true), REVIEW_OPEN_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [reviewRequestedAt, needsReview]);
  const confirmed = sub.confidence === "high";
  const title = sub.service || sub.merchant;
  const lapsed = sub.status === "lapsed";
  const primaryStatus = sub.trial
    ? { className: "review", label: "무료 체험 중" }
    : sub.recharged_after_cancel
    ? { className: "danger", label: "해지 후 결제됨" }
    : lapsed
      ? { className: "lapsed", label: sub.missed_cycles > 1 ? "결제 끊김" : "결제 확인 안 됨" }
      : confirmed
        ? { className: "confirmed", label: "서비스 확인됨" }
        : { className: "review", label: "출처 확인 필요" };
  return (
    <article ref={rowRef} className={`subscription-item${open ? " open" : ""}${confirmed ? "" : " needs-review"}`}>
      <div className="subscription-row">
        <button
          type="button"
          className="service-cell service-toggle"
          aria-expanded={open}
          onClick={() => {
            setEverOpened(true);
            setOpen((v) => !v);
          }}
        >
          <ServiceMark name={title} />
          <span className="service-text">
            <b>{title}</b>
          </span>
          <svg className="chevron" aria-hidden="true" width="10" height="6" viewBox="0 0 10 6">
            <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        <div className="amount-cell">
          <b>{won(sub.amount)}</b>
          {foreignLabel(sub.foreign) && (
            <small
              className="foreign-amount"
              title={sub.foreign.estimated ? "요금표의 달러 요금으로 짐작한 값이에요. 실제 청구액은 환율·세금에 따라 달라요" : "명세서에 적힌 해외 결제 금액"}
            >
              {foreignLabel(sub.foreign)}
            </small>
          )}
        </div>
        <div className="date-cell">
          <b>{sub.source === "manual" ? `${dateLabel(sub.next_payment_date)} 결제 예정` : dateLabel(sub.last_charge_date)}</b>
        </div>
        <div className="status-cell">
          <span className={`status-badge ${primaryStatus.className}`}>
            <i />
            {primaryStatus.label}
          </span>
        </div>
        <div className="row-action">
          {confirmed ? (
            <CancelAction
              cancel={sub.cancel}
              onVisit={() => onCancelVisit(sub)}
              onDone={() => onAlreadyCancelled(sub)}
            />
          ) : (
            <span className="cancel-wrap">
            <button
              type="button"
              className={`cancel-pending${reviewOpen ? " open" : ""}`}
              aria-expanded={reviewOpen}
              aria-controls={`review-${sub.merchant}-${sub.amount}`}
              title="실제 서비스를 고르면 해지 경로를 알려드려요"
              onClick={() => setReviewOpen((v) => !v)}
            >
              서비스 확인 후 해지
              <svg aria-hidden="true" width="10" height="6" viewBox="0 0 10 6">
                <path d="M1 1l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            <button type="button" className="already-cancelled" onClick={() => onAlreadyCancelled(sub)}>
              이미 해지함
            </button>
            </span>
          )}
        </div>
      </div>
      {!confirmed && (
        // 후보 버튼·입력칸이 좁은 해지 칸에서 꺾이지 않게 줄 아래 전체 폭을 쓴다
        <div
          className={`review-collapse${reviewOpen ? " open" : ""}`}
          id={`review-${sub.merchant}-${sub.amount}`}
        >
          <div className="review-collapse-inner">
            <div className="review-strip">
              <ConfirmService sub={sub} offline={offline} onResult={onConfirmed} />
            </div>
          </div>
        </div>
      )}
      <div className="detail-collapse">
        <div className="detail-collapse-inner">
          {everOpened && (
            <SubscriptionDetail
              sub={sub}
              onStatus={onStatus}
              onKind={onKind}
              onRemoveManual={onRemoveManual}
              onConfirmed={onConfirmed}
              offline={offline}
            />
          )}
        </div>
      </div>
    </article>
  );
}

function SubscriptionDetail({ sub, onStatus, onKind, onRemoveManual, onConfirmed, offline }) {
  const [editingService, setEditingService] = useState(false);
  const history = sub.price_history ?? [];
  return (
    <div className="subscription-detail">
      <dl className="detail-grid">
        <div>
          <dt>명세서 표기</dt>
          <dd>{sub.merchant}</dd>
        </div>
        <div>
          <dt>결제 주기</dt>
          <dd>{CYCLE_LABELS[sub.cycle] || "월"}</dd>
        </div>
        <div>
          <dt>첫 결제</dt>
          <dd>{fullDate(sub.first_charge_date)}</dd>
        </div>
        <div>
          <dt>최근 결제</dt>
          <dd>{fullDate(sub.last_charge_date)}</dd>
        </div>
        <div>
          <dt>결제 횟수</dt>
          <dd>{sub.charge_count}회</dd>
        </div>
        <div>
          <dt>다음 결제 (예상)</dt>
          <dd>{fullDate(sub.next_payment_date)}</dd>
        </div>
      </dl>
      <div className="detail-columns">
        <div>
          <h3>금액 이력</h3>
          <ol className="price-history">
            {history.map((h) => (
              <li key={`${h.since}-${h.amount}`}>
                <span>{fullDate(h.since)}부터</span>
                <b>{won(h.amount)}</b>
              </li>
            ))}
          </ol>
          {sub.share != null && (
            <p className="detail-note">
              월 환산 구독료 합계 대비 <b>{sub.share}%</b>를 차지해요.
            </p>
          )}
        </div>
        <div>
          <h3>해지 방법</h3>
          {sub.cancel ? (
            <>
              <p className="detail-note">
                {CANCEL_PLACE[sub.cancel.via] ?? "서비스"}에서 해지해요.
                {sub.cancel.host && (
                  <>
                    {" "}
                    이동할 주소: <b>{sub.cancel.host}</b>
                    {sub.cancel.verified &&
                      " (돈구마가 확인한 공식 해지 경로예요)"}
                  </>
                )}
              </p>
              {sub.cancel.steps && <p className="detail-steps">{sub.cancel.steps}</p>}
            </>
          ) : (
            <p className="detail-note">
              실제 서비스를 확인하면 해지 경로를 알려드릴게요.
            </p>
          )}
          {sub.evidence?.length > 0 && (
            <>
              <h3>판단 근거</h3>
              <ul className="evidence-list">
                {sub.evidence.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
      {editingService && (
        <div className="service-edit-panel">
          <h3>서비스명 수정</h3>
          <p>정식 서비스 후보를 선택하거나, 올바른 이름을 입력해 저장하세요.</p>
          <ConfirmService
            key={`${sub.merchant}-${sub.amount}-${sub.service}`}
            sub={sub}
            initialValue={sub.service}
            hideInferredCandidates
            offline={offline}
            onResult={onConfirmed}
            onSaved={() => setEditingService(false)}
          />
        </div>
      )}
      <div className="detail-actions">
        <span>
          이미 해지했다면 표시해 두세요. 다음 명세서를 올리기 전에도 목록과 합계에서
          빠지고, 나중에 다시 결제되면 알려드려요.
        </span>
        <div className="detail-action-buttons">
          {sub.source === "manual" ? (
            <button type="button" className="ghost-button" onClick={() => onRemoveManual(sub)}>
              삭제
            </button>
          ) : (
            <button type="button" className="ghost-button" onClick={() => onKind(sub, "fixed")}>
              고정 지출로 옮기기
            </button>
          )}
          {sub.confidence === "high" && sub.source !== "manual" && (
            <button type="button" className="ghost-button" onClick={() => setEditingService((value) => !value)}>
              {editingService ? "수정 닫기" : "서비스명 수정"}
            </button>
          )}
          <button type="button" className="ghost-button" onClick={() => onStatus(sub, "cancelled")}>
            이미 해지함
          </button>
        </div>
      </div>
    </div>
  );
}

function AddSubscriptionForm({ onAdd }) {
  const [form, setForm] = useState({
    service: "",
    amount: "",
    cycle: "monthly",
    next_payment_date: "",
    is_trial: false,
  });
  const [saving, setSaving] = useState(false);
  const set = (field) => (event) =>
    setForm((cur) => ({
      ...cur,
      [field]: event.target.type === "checkbox" ? event.target.checked : event.target.value,
    }));
  async function submit(event) {
    event.preventDefault();
    setSaving(true);
    await onAdd({ ...form, service: form.service.trim() });
    setSaving(false);
  }
  return (
    <form className="add-subscription-form" onSubmit={submit}>
      <label>
        서비스명
        <input value={form.service} onChange={set("service")} maxLength={100} required placeholder="예: Netflix" />
      </label>
      <label>
        금액 (비우면 구독료 표 기준)
        <input value={form.amount} onChange={set("amount")} inputMode="numeric" pattern="[0-9,]*" placeholder="원" />
      </label>
      <label>
        결제 주기
        <select value={form.cycle} onChange={set("cycle")}>
          <option value="monthly">매월</option>
          <option value="yearly">매년</option>
        </select>
      </label>
      <label>
        다음 결제일
        <input type="date" value={form.next_payment_date} onChange={set("next_payment_date")} required />
      </label>
      <label className="trial-check">
        <input type="checkbox" checked={form.is_trial} onChange={set("is_trial")} />
        무료 체험 중이에요 (결제일 {TRIAL_ALERT_DAYS}일 전부터 알려드려요)
      </label>
      <button type="submit" className="ghost-button" disabled={saving || !form.service.trim()}>
        {saving ? "추가 중…" : "추가"}
      </button>
    </form>
  );
}

function ConfirmService({ sub, onResult, offline, initialValue = "", hideInferredCandidates = false, onSaved }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [serviceName, setServiceName] = useState(initialValue);
  const [serviceMatches, setServiceMatches] = useState([]);
  const [searchingMatches, setSearchingMatches] = useState(false);
  const candidates = useMemo(() => (hideInferredCandidates ? [] : sub.candidates ?? []), [hideInferredCandidates, sub.candidates]);
  const normalizedTypedName = serviceName.toLocaleLowerCase().replace(/[^0-9a-z가-힣]/g, "");
  const hasExactCatalogMatch = serviceMatches.some(
    (item) => item.service.toLocaleLowerCase().replace(/[^0-9a-z가-힣]/g, "") === normalizedTypedName,
  );
  // 비슷한 정식 서비스가 있어도 막지 않는다: 직접 입력한 이름 그대로 저장할 수 있다 (UAT 16)
  const typedDiffersFromCatalog = serviceMatches.length > 0 && !hasExactCatalogMatch;
  useEffect(() => {
    const query = serviceName.trim();
    if (offline || query.length < 2) {
      setServiceMatches([]);
      setSearchingMatches(false);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setSearchingMatches(true);
      try {
        const result = await api(`/api/service-candidates/?q=${encodeURIComponent(query)}`, {
          signal: controller.signal,
        });
        setServiceMatches(result.candidates ?? []);
      } catch (e) {
        if (e.name !== "AbortError") setServiceMatches([]);
      } finally {
        if (!controller.signal.aborted) setSearchingMatches(false);
      }
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [serviceName, offline]);

  async function confirm(service) {
    if (offline) {
      onResult(service, sub);
      onSaved?.();
      return;
    }
    setSaving(true);
    setError("");
    try {
      onResult(
        await api(
          "/api/merchant-aliases/",
          jsonPost({ merchant: sub.merchant, amount: sub.amount, service }),
        ),
      );
      onSaved?.();
    } catch (e) {
      setError(e.message || "저장하지 못했어요");
    } finally {
      setSaving(false);
    }
  }
  function saveTypedService(event) {
    event.preventDefault();
    const typed = serviceName.trim();
    if (!typed) return;
    const normalize = (value) => value.toLocaleLowerCase().replace(/[^0-9a-z가-힣]/g, "");
    const exact = serviceMatches.find((item) => normalize(item.service) === normalize(typed));
    confirm(exact?.service ?? typed);
  }

  return (
    <div className="candidate-wrap">
      {candidates.length > 0 && (
        <>
          <span className="candidate-label">서비스 후보 · 선택하면 저장돼요</span>
          <div className="candidate-list">
            {candidates.slice(0, 3).map((candidate) => (
              <button
                key={candidate.service}
                className="candidate-button"
                type="button"
                disabled={saving}
                onClick={() => confirm(candidate.service)}
              >
                {candidate.service}
              </button>
            ))}
          </div>
        </>
      )}
      {serviceMatches.length > 0 && (
        <>
          <span className="candidate-label">입력한 이름과 비슷해요 · 정식 서비스를 고르면 해지 링크가 연결돼요</span>
          <div className="candidate-list">
            {serviceMatches.slice(0, 3).map((candidate) => (
              <button
                key={candidate.service}
                className="candidate-button"
                type="button"
                disabled={saving}
                onClick={() => confirm(candidate.service)}
              >
                {candidate.service}
                <span>{candidate.similarity}%</span>
              </button>
            ))}
          </div>
        </>
      )}
      <form
        className="manual-service-form"
        onSubmit={saveTypedService}
      >
        <input
          aria-label={`${sub.merchant} 실제 서비스명`}
          placeholder={searchingMatches ? "서비스 후보 찾는 중…" : "서비스명 입력"}
          value={serviceName}
          disabled={saving}
          onChange={(event) => {
            setServiceName(event.target.value);
            setError("");
          }}
          maxLength={100}
        />
        <button className="candidate-button manual-service-submit" type="submit" disabled={saving || searchingMatches || !serviceName.trim()}>
          {saving ? "저장 중…" : searchingMatches ? "찾는 중…" : typedDiffersFromCatalog ? `그래도 '${serviceName.trim()}'로 저장` : "직접 저장"}
        </button>
      </form>
      {!candidates.length && !serviceMatches.length && !searchingMatches && serviceName.trim().length >= 2 && (
        <small className="candidate-hint">등록된 가까운 서비스가 없어요. 직접 저장하면 해지 경로가 제공되지 않을 수 있어요.</small>
      )}
      {error && <small className="error-text">{error}</small>}
    </div>
  );
}

export default App;
