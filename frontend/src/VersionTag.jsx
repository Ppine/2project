import { useEffect, useState } from "react";

// 임시: 화면이 새 코드로 떠 있는지 확인하는 표시. 서버 시작·파서 저장 시각이 방금 시각과 맞는지 본다.
const FRONT_STARTED = new Date().toLocaleTimeString("ko-KR", { hour12: false });

export default function VersionTag() {
  const [info, setInfo] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    fetch("/api/version/")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setInfo)
      .catch(() => setFailed(true));
  }, []);
  return (
    <div className="version-tag" aria-hidden="true">
      화면 {FRONT_STARTED} ·{" "}
      {info
        ? `서버 ${info.server_started} · 파서 저장 ${info.parsers_saved} · 형식 ${info.formats.length}개(${info.formats.join(", ")})`
        : failed ? "서버에 연결되지 않음" : "서버 확인 중"}
    </div>
  );
}
