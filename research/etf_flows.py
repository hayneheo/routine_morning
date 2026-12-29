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


def krx_post(bld, **kw):
    import requests
    from pykrx.website.comm import webio
    sess = getattr(webio, "_session", None) or getattr(webio, "session", None) or requests
    payload = {"bld": bld, "locale": "ko_KR", "share": "1", "money": "1", "csvxls_isNo": "false"}
    payload.update(kw)
    hdr = {"User-Agent": "Mozilla/5.0", "Referer": "http://data.krx.co.kr/contents/MDC/MDI/mdiLoader"}
    r = sess.post("http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", data=payload, headers=hdr, timeout=30)
    return r.json()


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
        try:
            isin = stock.get_etf_isin(t)
        except Exception as e:  # noqa: BLE001
            print(t, "isin ERR", repr(e)[:150]); continue
        print(t, "isin", isin)
        try:
            from pykrx.website.krx.etx.core import 개별종목시세_ETF
            raw = 개별종목시세_ETF().fetch(f, t_, isin)
        except Exception as e:  # noqa: BLE001
            print(t, "fetch ERR", repr(e)[:200]); continue
        print(t, "raw cols", list(raw.columns), len(raw))
        shk = next((k for k in raw.columns if "LIST_SHRS" in k), None)
        anyk = next((k for k in raw.columns if "NETASST" in k or "TOTAMT" in k), None)
        print(t, "shares col", shk, "aum col", anyk)
        if not shk:
            continue
        to_f = lambda v: float(str(v).replace(",", ""))
        for _, r in raw.iterrows():
            nav = to_f(r["LST_NAV"]); sh_ = to_f(r[shk])
            rows.append({"date": str(r["TRD_DD"]).replace("/", "-"), "ticker": t, "nav": nav,
                         "shares": sh_, "aum": to_f(r[anyk]) if anyk else sh_ * nav})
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
        s["flow"] = s["dsh"] * s["nav"] / 1e8
        newly = s.iloc[0]["date"] > START.isoformat() and s.iloc[0]["date"] > "2025-12-20"
        if newly:
            s.loc[0, "flow"] = s.loc[0, "shares"] * s.loc[0, "nav"] / 1e8  # 상장일 최초 설정
        else:
            s.loc[0, "flow"] = 0.0
        item = {"name": name, "aum_eok": s.iloc[-1]["shares"] * s.iloc[-1]["nav"] / 1e8, "nav": s.iloc[-1]["nav"],
                "shares": s.iloc[-1]["shares"], "first_date": s.iloc[0]["date"], "flows": {}}
        for k, bd in periods.items():
            bdate = bd.isoformat()
            base = s[s["date"] <= bdate]
            if base.empty:
                if newly:
                    item["flows"][k] = {"base": "상장일 " + s.iloc[0]["date"], "flow_eok": float(s["flow"].sum()),
                                        "shares_chg": float(s["shares"].iloc[-1]), "note": "상장 이후 누적"}
                else:
                    item["flows"][k] = {"base": None, "note": "데이터 없음"}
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
