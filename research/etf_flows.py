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
    f, t_ = START.strftime("%Y%m%d"), date.today().strftime("%Y%m%d")
    rows = []
    for t in TICKERS:
        try:
            nv = stock.get_etf_ohlcv_by_date(f, t_, t)
            print(t, "etf cols", list(nv.columns), len(nv))
        except Exception as e:  # noqa: BLE001
            print(t, "ohlcv ERR", repr(e)[:150]); continue
        sh = None
        for fn in ("get_market_cap_by_date",):
            try:
                cp = getattr(stock, fn)(f, t_, t)
                print(t, fn, "cols", list(cp.columns), len(cp))
                sh = cp
                break
            except Exception as e:  # noqa: BLE001
                print(t, fn, "ERR", repr(e)[:150])
        if sh is None or sh.empty:
            continue
        shcol = next((c for c in sh.columns if "상장" in c), None)
        for dt, r in nv.iterrows():
            if dt in sh.index and shcol:
                shares = float(sh.loc[dt, shcol]); nav = float(r["NAV"])
                rows.append({"date": dt.strftime("%Y-%m-%d"), "ticker": t, "nav": nav,
                             "shares": shares, "aum": shares * nav})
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
