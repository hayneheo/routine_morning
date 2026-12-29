#!/usr/bin/env python3
"""ETF 순자산과 기간별 자금 유출입 (pykrx, 일별 상장좌수 변화 x 당일 NAV 합산).
결과는 research/results/etf_flows.json 에 저장 (공개 시세 기반)."""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from pykrx import stock

TICKERS = {"385720": "TIME 코스피액티브", "0172Y0": "ACE K수출핵심TOP10산업액티브", "391670": "HK 베스트일레븐액티브"}
START = date(2025, 12, 15)
OUT = Path(__file__).parent / "results"


def daily(d: date):
    ds = d.strftime("%Y%m%d")
    try:
        df = stock.get_etf_ohlcv_by_ticker(ds)
    except Exception as e:  # noqa: BLE001
        print(ds, "ERR", repr(e)[:120])
        return None
    if df is None or df.empty:
        return None
    return df


def main() -> int:
    end_try = date.today()
    rows, cols_printed = [], False
    d = START
    while d <= end_try:
        if d.weekday() < 5:
            df = daily(d)
            if df is not None:
                if not cols_printed:
                    print("columns:", list(df.columns)); cols_printed = True
                for t in TICKERS:
                    if t in df.index:
                        r = df.loc[t]
                        rows.append({"date": d.isoformat(), "ticker": t, "nav": float(r["NAV"]),
                                     "shares": float(r["상장좌수"]), "aum": float(r["순자산총액"])})
        d += timedelta(days=1)
    h = pd.DataFrame(rows)
    if h.empty:
        print("no data"); return 1
    h.to_csv(OUT / "etf_hist.csv", index=False)
    end = h["date"].max()
    ed = datetime.strptime(end, "%Y-%m-%d").date()
    days = sorted(h["date"].unique())
    periods = {"1W": ed - timedelta(days=7), "1M": ed - timedelta(days=30), "3M": ed - timedelta(days=91),
               "6M": ed - timedelta(days=182), "YTD": date(2025, 12, 31), "1Y": ed - timedelta(days=365)}
    res = {"end": end, "items": {}}
    for t, name in TICKERS.items():
        s = h[h.ticker == t].sort_values("date").reset_index(drop=True)
        if s.empty:
            continue
        s["dsh"] = s["shares"].diff()
        s.loc[0, "dsh"] = None
        s["flow"] = s["dsh"] * s["nav"] / 1e8
        item = {"name": name, "aum_eok": s.iloc[-1]["aum"] / 1e8, "nav": s.iloc[-1]["nav"],
                "shares": s.iloc[-1]["shares"], "first_date": s.iloc[0]["date"], "flows": {}}
        for k, bd in periods.items():
            bdate = bd.isoformat()
            base = s[s["date"] <= bdate]
            if base.empty:
                item["flows"][k] = {"base": None, "note": "수집 시작일 이후 상장 또는 데이터 없음"}
                continue
            bsh = base.iloc[-1]["shares"]
            seg = s[s["date"] > base.iloc[-1]["date"]]
            item["flows"][k] = {"base": base.iloc[-1]["date"], "flow_eok": float(seg["flow"].sum()),
                                "shares_chg": float(seg["shares"].iloc[-1] - bsh) if len(seg) else 0.0}
        res["items"][t] = item
    (OUT / "etf_flows.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
