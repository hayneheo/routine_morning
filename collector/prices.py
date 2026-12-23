#!/usr/bin/env python3
"""전 종목 종가 수집기 (보유종목 화면의 현재가용).

코스피와 코스닥 전 종목의 종가와 등락률을 docs/data/prices/latest.json 하나로 저장.
공개 시세만 담고, 보유 여부나 목표주가는 여기에 없음.

사용:
  KRX_ID=... KRX_PW=... python collector/prices.py [YYYYMMDD]
"""
import json
import sys

import pandas as pd

from top50 import ROOT, kst_today, fetch

OUT = ROOT / "docs" / "data" / "prices"


def build(df: pd.DataFrame, date_iso: str) -> dict | None:
    """원본 표 -> {date, stocks:{코드:[종목명, 종가, 등락률]}}. 휴장이면 None."""
    value = pd.to_numeric(df["거래대금"], errors="coerce").fillna(0)
    if value.sum() <= 0:
        return None
    stocks = {}
    for _, r in df.iterrows():
        close = pd.to_numeric(r["종가"], errors="coerce")
        if pd.isna(close) or close <= 0:
            continue
        name = r.get("종목명")
        name = name if isinstance(name, str) and name else r["ticker"]
        chg = pd.to_numeric(r["등락률"], errors="coerce")
        stocks[r["ticker"]] = [name, int(close), 0.0 if pd.isna(chg) else round(float(chg), 2)]
    return {"date": date_iso, "stocks": stocks}


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    day = kst_today() if not arg else __import__("datetime").datetime.strptime(arg, "%Y%m%d").date()
    out = build(fetch(day.strftime("%Y%m%d")), day.isoformat())
    if out is None:
        print(f"{day} 휴장 또는 자료 없음, 건너뜀")
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{day} 종가 {len(out['stocks'])}종목 저장")
    return 0


if __name__ == "__main__":
    sys.exit(main())
