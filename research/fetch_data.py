#!/usr/bin/env python3
"""연구용 일봉 수집 (pykrx). 시총 상위 종목의 수정주가 일봉과 지수를 data/ 에 csv로 저장.
러너에서만 돌리고 data/ 는 커밋하지 않음.

사용: KRX_ID=.. KRX_PW=.. python research/fetch_data.py [시작일 YYYYMMDD]
"""
import sys
import time
from pathlib import Path

import pandas as pd
from pykrx import stock

OUT = Path(__file__).parent / "data"
N_KOSPI, N_KOSDAQ = 250, 150
START = sys.argv[1] if len(sys.argv) > 1 else "20230102"
CAP_DATES = ["20250102"]  # 기간 초 시총 상위도 유니버스에 합침 (생존 편향 완화)


def top_caps(day: str) -> pd.DataFrame:
    rows = []
    for mkt, n in (("KOSPI", N_KOSPI), ("KOSDAQ", N_KOSDAQ)):
        cap = stock.get_market_cap(day, market=mkt)
        cap = cap.sort_values("시가총액", ascending=False).head(n)
        for t, r in cap.iterrows():
            rows.append({"ticker": t, "market": mkt, "cap": int(r["시가총액"])})
    return pd.DataFrame(rows)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    end = stock.get_nearest_business_day_in_a_week()
    days = [stock.get_nearest_business_day_in_a_week(d) for d in CAP_DATES] + [end]
    metas = [top_caps(d).assign(asof=d) for d in days]
    last = metas[-1].set_index("ticker")
    meta = pd.concat(metas).drop_duplicates("ticker", keep="last").set_index("ticker")
    meta["cap_now"] = last["cap"]
    meta["name"] = [stock.get_market_ticker_name(t) for t in meta.index]
    meta.to_csv(OUT / "meta.csv", encoding="utf-8")
    print(f"유니버스 {len(meta)}종목, 기준일 {days}")

    frames, fail = [], []
    for i, t in enumerate(meta.index):
        for attempt in range(3):
            try:
                df = stock.get_market_ohlcv(START, end, t)
                break
            except Exception as e:  # noqa
                df = None
                time.sleep(1.5)
        if df is None or df.empty:
            fail.append(t)
            continue
        df = df.rename(columns={"시가": "open", "고가": "high", "저가": "low", "종가": "close", "거래량": "volume", "거래대금": "value"})
        if "value" not in df.columns:  # 종목별 일봉에는 거래대금이 없을 수 있음 -> 종가 x 거래량으로 근사
            df["value"] = df["close"] * df["volume"]
        df = df[["open", "high", "low", "close", "volume", "value"]].copy()
        df["ticker"] = t
        df.index.name = "date"
        frames.append(df.reset_index())
        if i % 50 == 0:
            print(f"  {i}/{len(meta)}")
    pd.concat(frames).to_csv(OUT / "prices.csv.gz", index=False)
    print(f"일봉 {len(frames)}종목 저장, 실패 {len(fail)}: {fail[:10]}")

    idx = []
    for code, name in (("1001", "KOSPI"), ("2001", "KOSDAQ")):
        d = stock.get_index_ohlcv(START, end, code)
        d = d.rename(columns={"종가": "close"})[["close"]]
        d["market"] = name
        d.index.name = "date"
        idx.append(d.reset_index())
    pd.concat(idx).to_csv(OUT / "index.csv", index=False)
    print("지수 저장", end)
    return 0


if __name__ == "__main__":
    sys.exit(main())
