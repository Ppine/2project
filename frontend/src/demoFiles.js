// 시작 화면과 명세서 영역의 "데모 데이터" 선택 목록.
// data/ 의 가상 명세서 CSV 를 빌드에 담되, 고른 파일만 그때 불러온다(파일마다 따로 내려받는 조각이 된다).
// 실제 카드 내역은 data/ 에 두지 않는다(docs/private/ 는 Git 에 올리지 않는다).

const loaders = import.meta.glob(
  ["../../data/demo_card_*.csv", "../../data/samples/*.csv", "../../data/bank_formats_v2/*.csv"],
  { query: "?raw", import: "default" },
);

const BANK_NAMES = {
  nh_personal: "농협 개인",
  nh_business: "농협 법인",
  shinhan_personal: "신한 개인",
  shinhan_business: "신한 법인",
  kb_business: "KB국민 법인",
  ibk_business: "IBK기업 법인",
  hana_business: "하나 법인",
  kakao_document: "카카오뱅크",
  hyundai_card: "현대카드",
};

// 파일 이름 → 표시 정보. 설명은 data/samples/README.md 의 "파일별로 확인할 것"을 줄인 것이다.
const KNOWN = {
  "demo_card_2026.csv": {
    group: "기본",
    label: "기본 데모 (6개월)",
    description: "금액 인상(Netflix)·비슷한 구독 알림과 PG사 결제 출처 추정을 볼 수 있어요.",
    order: 0,
  },
  "demo_card_1year.csv": {
    group: "기본",
    label: "1년치 (12개월)",
    description: "11월부터 1년 동안의 결제예요. 월 결제가 12번씩 쌓인 구독을 볼 수 있어요.",
    order: 1,
  },
  "1_card_single_a.csv": {
    group: "시연용 샘플",
    label: "카드 1장 A",
    description: "GOOGLE*YOUTUBE 같은 앱마켓·PG 표기가 실제 서비스로 확인돼요. 무료체험 뒤 첫 결제도 있어요.",
  },
  "1_card_single_b.csv": {
    group: "시연용 샘플",
    label: "카드 1장 B (금액 변동·결제 끊김)",
    description: "디즈니플러스 금액 변동 알림, Adobe 결제 끊김(해지 의심), 겹치는 음원 구독이 나와요.",
  },
  "2_card_multi_a.csv": {
    group: "시연용 샘플",
    label: "카드 3장 섞임 A (중복 결제)",
    description: "결제 카드를 바꿔도 구독 하나로 이어지고, YouTube Premium이 다른 카드로 또 결제돼요.",
  },
  "2_card_multi_b.csv": {
    group: "시연용 샘플",
    label: "카드 3장 섞임 B (후보 고르기)",
    description: "NICE페이 13,900원처럼 후보가 둘인 결제를 직접 골라 확정해 볼 수 있어요.",
  },
  "3_card_transfer_a.csv": {
    group: "시연용 샘플",
    label: "카드 + 계좌이체 A (고정 지출)",
    description: "월세·통신비 같은 고정 지출이 구독과 따로 보이고, 공유 구독과 1/N 송금도 나와요.",
  },
  "3_card_transfer_b.csv": {
    group: "시연용 샘플",
    label: "카드 + 계좌이체 B",
    description: "KT 통신요금 금액 변동 알림과 헬스장·정기후원 같은 자동이체가 나와요.",
  },
};

function describe(path) {
  const name = path.split("/").pop();
  if (KNOWN[name]) return { name, ...KNOWN[name] };
  const match = name.match(/^(.*)_([ab])\.csv$/);
  const bank = match && BANK_NAMES[match[1]];
  if (bank) {
    return {
      name,
      group: "은행별 양식",
      label: `${bank} ${match[2].toUpperCase()}`,
      description: `${bank} 거래내역을 내려받으면 나오는 양식을 흉내 낸 가상 명세서예요. 출금만 읽어요.`,
      order: 100,
    };
  }
  return { name, group: "기타", label: name, description: "가상 명세서예요.", order: 200 };
}

export const DEMO_FILES = Object.entries(loaders)
  .map(([path, load]) => ({ ...describe(path), load }))
  .sort((a, b) => (a.order ?? 50) - (b.order ?? 50) || a.name.localeCompare(b.name));

export const DEFAULT_DEMO = "demo_card_2026.csv";
export const DEMO_NAMES = new Set(DEMO_FILES.map((file) => file.name));
export const DEMO_GROUPS = [...new Set(DEMO_FILES.map((file) => file.group))].map((group) => ({
  group,
  files: DEMO_FILES.filter((file) => file.group === group),
}));
