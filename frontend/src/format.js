export const won = (n) => `${Number(n ?? 0).toLocaleString("ko-KR")}원`;
export const fullDate = (value) => (value ? value.replaceAll("-", ".") : "-");
// "8월 3일". 올해가 아니면 "2025년 8월 3일"
export const shortDate = (value) => {
  const [year, month, day] = value.split("-").map(Number);
  return `${year === new Date().getFullYear() ? "" : `${year}년 `}${month}월 ${day}일`;
};
// 내 시간대의 오늘, "2026-12-18"
export const todayKey = () => new Date().toLocaleDateString("sv-SE");
