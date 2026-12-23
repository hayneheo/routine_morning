#!/usr/bin/env python3
"""거래대금 TOP50 수집기.

코스피+코스닥 보통주와 우선주 중 거래대금 상위 50개를 뽑아 JSON으로 저장.
ETF와 ETN은 pykrx 주식 시장 조회에 포함되지 않으므로 자동으로 제외됨.
전자(삼성전자, 삼성전자우)와 닉스(SK하이닉스)는 섹터 순위에서 빼고 따로 표시.

사용:
  KRX_ID=... KRX_PW=... python collector/top50.py            # 오늘(KST)
  KRX_ID=... KRX_PW=... python collector/top50.py 20261214   # 특정일
"""
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "top50"
SECTOR_MAP_PATH = Path(__file__).resolve().parent / "sector_map.json"

TOP_N = 50
SPECIAL = {"005930": "전자", "005935": "전자", "000660": "닉스"}
EOK = 100_000_000


def kst_today() -> dt.date:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date()


def load_sector_overrides() -> dict:
    """종목코드 -> 섹터명 덮어쓰기. 없으면 KRX 업종 그대로 사용."""
    if SECTOR_MAP_PATH.exists():
        return json.loads(SECTOR_MAP_PATH.read_text(encoding="utf-8"))
    return {}


def fetch(date_str: str) -> pd.DataFrame:
    from pykrx import stock

    frames = []
    for market in ("KOSPI", "KOSDAQ"):
        ohlcv = stock.get_market_ohlcv_by_ticker(date_str, market=market)
        sector = stock.get_market_sector_classifications(date_str, market=market)
        df = ohlcv.join(sector[["종목명", "업종명"]], how="left")
        df["market"] = market
        frames.append(df)
    out = pd.concat(frames)
    out.index.name = "ticker"
    return out.reset_index()


def compute(df: pd.DataFrame, overrides: dict | None = None) -> dict | None:
    """원본 표 -> 저장용 dict. 거래대금이 전부 0(휴장)이면 None."""
    overrides = overrides or {}
    df = df.copy()
    df["거래대금"] = pd.to_numeric(df["거래대금"], errors="coerce").fillna(0)
    if df["거래대금"].sum() <= 0:
        return None

    top = df.sort_values("거래대금", ascending=False).head(TOP_N).reset_index(drop=True)
    top["sector"] = [
        overrides.get(t) or (s if isinstance(s, str) and s else "기타")
        for t, s in zip(top["ticker"], top["업종명"])
    ]
    top["special"] = top["ticker"].map(SPECIAL)
    top["value_eok"] = (top["거래대금"] / EOK).round(1)

    rows = []
    for i, r in top.iterrows():
        rows.append(
            {
                "rank": i + 1,
                "ticker": r["ticker"],
                "name": r.get("종목명") if isinstance(r.get("종목명"), str) else r["ticker"],
                "market": r["market"],
                "sector": r["special"] if isinstance(r["special"], str) else r["sector"],
                "close": int(r["종가"]),
                "change_pct": round(float(r["등락률"]), 2),
                "value_eok": float(r["value_eok"]),
                "special": r["special"] if isinstance(r["special"], str) else None,
            }
        )

    total = float(top["value_eok"].sum())
    rest = top[top["special"].isna()]
    rest_total = float(rest["value_eok"].sum())
    special_total = round(total - rest_total, 1)

    sectors = []
    for name, g in rest.groupby("sector"):
        v = float(g["value_eok"].sum())
        sectors.append(
            {
                "sector": name,
                "value_eok": round(v, 1),
                "count": int(len(g)),
                "concentration_pct": round(v / rest_total * 100, 1) if rest_total else 0.0,
                "names": list(g["종목명"].fillna(g["ticker"])) if "종목명" in g else [],
            }
        )
    sectors.sort(key=lambda s: s["value_eok"], reverse=True)

    return {
        "total_eok": round(total, 1),
        "special_eok": special_total,
        "rest_eok": round(rest_total, 1),
        "rows": rows,
        "sectors": sectors,
    }


def update_index(date_iso: str, generated_at: str) -> None:
    idx_path = OUT / "index.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
    idx = [e for e in idx if e["date"] != date_iso]
    idx.append({"date": date_iso, "at": generated_at})
    idx.sort(key=lambda e: e["date"], reverse=True)
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def too_early(argv: list[str]) -> bool:
    """날짜를 직접 주지 않았고 오늘 정규장(15:30)이 아직 안 끝났으면 True. 장중 반쪽 데이터 저장 방지."""
    if len(argv) > 1:
        return False
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)
    return now.weekday() < 5 and (now.hour, now.minute) < (15, 40)


def main(argv: list[str]) -> int:
    if too_early(argv):
        print("정규장 마감(15:30) 전이라 건너뜀. 장 마감 뒤에 실행하거나 날짜(YYYYMMDD)를 직접 입력")
        return 0
    day = dt.datetime.strptime(argv[1], "%Y%m%d").date() if len(argv) > 1 else kst_today()
    date_str, date_iso = day.strftime("%Y%m%d"), day.isoformat()

    df = fetch(date_str)
    result = compute(df, load_sector_overrides())
    if result is None:
        print(f"{date_iso}: 거래대금 데이터 없음(휴장 또는 아직 미공시), 저장 안 함")
        return 0

    generated_at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).strftime(
        "%Y-%m-%d %H:%M KST"
    )
    payload = {
        "date": date_iso,
        "generated_at": generated_at,
        "basis": "KRX 정규시장 거래대금 기준(NXT 미포함), 코스피+코스닥, ETF와 ETN 제외",
        **result,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{date_iso}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    update_index(date_iso, generated_at)
    print(f"{date_iso}: TOP{TOP_N} 저장 완료, 합계 {result['total_eok']:,.0f}억")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
