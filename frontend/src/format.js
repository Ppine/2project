export const won = (n) => `${Number(n ?? 0).toLocaleString("ko-KR")}원`;
export const fullDate = (value) => (value ? value.replaceAll("-", ".") : "-");
