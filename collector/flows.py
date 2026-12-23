#!/usr/bin/env python3
"""수급 수집기: 투자자별 수급, 섹터 자금 흐름, 수급 특이 종목.

KRX 로그인이 필요해서 top50.py와 같은 KRX_ID, KRX_PW 환경변수를 씀.
출력: docs/data/flows/YYYY-MM-DD.json 과 index.json

사용:
  KRX_ID=... KRX_PW=... python collector/flows.py            # 오늘(KST)
  KRX_ID=... KRX_PW=... python collector/flows.py 20261214   # 특정일
"""
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from top50 import EOK, SPECIAL, kst_today, load_sector_overrides, too_early  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "flows"
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

MARKETS = ("KOSPI", "KOSDAQ")
# 화면 이름 -> pykrx 투자자 이름 후보(앞에서부터 찾음)
INVESTOR_LABELS = {
    "개인": ["개인"],
    "외국인": ["외국인", "외국인합계"],
    "기관": ["기관합계", "기관"],
}
# get_market_net_purchases_of_equities 의 investor 인자
INVESTOR_ARG = {"개인": "개인", "외국인": "외국인", "기관": "기관합계"}


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


# ---------- 수집(KRX) ----------

def fetch_totals(date_str: str) -> dict:
    """시장별 투자자 순매수(원). {'KOSPI': {'개인': 원, ...}, ...}"""
    from pykrx import stock

    out = {}
    for market in MARKETS:
        df = stock.get_market_trading_value_by_investor(date_str, date_str, market)
        row = {}
        for name, cands in INVESTOR_LABELS.items():
            label = next((c for c in cands if c in df.index), None)
            row[name] = float(df.loc[label, "순매수"]) if label else 0.0
        out[market] = row
    return out


def fetch_stocks(date_str: str) -> pd.DataFrame:
    """종목별 한 줄: 시총, 거래대금, 종가, 등락률, 외국인 보유율, 업종, 투자자별 순매수(원)."""
    from pykrx import stock

    frames = []
    for market in MARKETS:
        ohlcv = stock.get_market_ohlcv_by_ticker(date_str, market=market)
        cap = stock.get_market_cap_by_ticker(date_str, market=market)
        sector = stock.get_market_sector_classifications(date_str, market=market)
        fr_fn = getattr(stock, "get_exhaustion_rates_of_foreign_investment_by_ticker", None)
        fr = (fr_fn or stock.get_exhaustion_rates_of_foreign_investment)(date_str, market)

        df = ohlcv[["종가", "등락률", "거래대금"]].join(cap[["시가총액"]], how="left")
        df = df.join(sector[["종목명", "업종명"]], how="left")
        df = df.join(fr[["지분율"]].rename(columns={"지분율": "외국인보유율"}), how="left")
        for name, arg in INVESTOR_ARG.items():
            net = stock.get_market_net_purchases_of_equities(date_str, date_str, market, arg)
            df = df.join(net[["순매수거래대금"]].rename(columns={"순매수거래대금": name}), how="left")
        df["market"] = market
        frames.append(df)
    out = pd.concat(frames)
    out.index.name = "ticker"
    return out.reset_index()


# ---------- 계산 ----------

def _eok(x) -> float:
    return round(float(x) / EOK, 1)


def _sector_of(ticker, kind, overrides) -> str:
    return overrides.get(ticker) or (kind if isinstance(kind, str) and kind else "기타")


def compute(totals: dict, stocks: pd.DataFrame, prev: dict | None, cfg: dict, overrides: dict | None = None) -> dict | None:
    """수집 결과 -> 저장용 dict. 시장 전체 거래가 없으면(휴장) None."""
    overrides = overrides or {}
    if all(v == 0 for m in totals.values() for v in m.values()):
        return None

    df = stocks.copy()
    for col in ("거래대금", "시가총액", "개인", "외국인", "기관"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    df["외국인보유율"] = pd.to_numeric(df["외국인보유율"], errors="coerce")
    df["sector"] = [_sector_of(t, s, overrides) for t, s in zip(df["ticker"], df["업종명"])]
    df["special"] = df["ticker"].map(SPECIAL)

    investors = {m: {k: _eok(v) for k, v in row.items()} for m, row in totals.items()}

    # 섹터: 전자와 닉스는 따로 빼서 섹터 흐름이 왜곡되지 않게 함(top50과 같은 규칙)
    rest = df[df["special"].isna()]
    prev_vals = {s["sector"]: s["value_eok"] for s in (prev or {}).get("sectors", [])}
    sectors = []
    for name, g in rest.groupby("sector"):
        value = _eok(g["거래대금"].sum())
        f, i, p = _eok(g["외국인"].sum()), _eok(g["기관"].sum()), _eok(g["개인"].sum())
        pv = prev_vals.get(name)
        sectors.append(
            {
                "sector": name,
                "count": int(len(g)),
                "value_eok": value,
                "value_chg_pct": round((value / pv - 1) * 100, 1) if pv else None,
                "foreign_eok": f,
                "inst_eok": i,
                "retail_eok": p,
                "smart_eok": round(f + i, 1),
            }
        )
    sectors.sort(key=lambda s: s["smart_eok"], reverse=True)

    special = {}
    for tk, name in SPECIAL.items():
        g = df[df["ticker"] == tk]
        if g.empty:
            continue
        s = special.setdefault(name, {"foreign_eok": 0.0, "inst_eok": 0.0, "retail_eok": 0.0})
        s["foreign_eok"] = round(s["foreign_eok"] + _eok(g["외국인"].sum()), 1)
        s["inst_eok"] = round(s["inst_eok"] + _eok(g["기관"].sum()), 1)
        s["retail_eok"] = round(s["retail_eok"] + _eok(g["개인"].sum()), 1)

    anomalies = find_anomalies(rest, cfg["anomaly"])
    return {"investors": investors, "sectors": sectors, "special": special, "anomalies": anomalies}


def find_anomalies(df: pd.DataFrame, a: dict) -> dict:
    """설정 기준으로 특이 종목 추림. 기준은 collector/config.json."""
    max_rows = int(a.get("max_rows", 15))

    def row(r, who, net_eok):
        cap = float(r["시가총액"]) / EOK
        val = float(r["거래대금"]) / EOK
        fp = r["외국인보유율"]
        return {
            "ticker": r["ticker"],
            "name": r["종목명"] if isinstance(r["종목명"], str) else r["ticker"],
            "market": r["market"],
            "sector": r["sector"],
            "who": who,
            "net_eok": round(net_eok, 1),
            "cap_eok": round(cap),
            "pct_of_cap": round(net_eok / cap * 100, 2) if cap else None,
            "pct_of_value": round(net_eok / val * 100, 1) if val else None,
            "foreign_pct": None if pd.isna(fp) else round(float(fp), 1),
            "close": int(r["종가"]),
            "change_pct": round(float(r["등락률"]), 2),
        }

    s = a["small_cap"]
    small = []
    for _, r in df.iterrows():
        cap = float(r["시가총액"]) / EOK
        val = float(r["거래대금"]) / EOK
        if cap <= 0 or cap > s["max_cap_eok"]:
            continue
        for who in s["investors"]:
            col = {"외국인": "외국인", "기관": "기관", "개인": "개인"}[who]
            net = float(r[col]) / EOK
            if net < s["min_net_eok"]:
                continue
            if net / cap * 100 < s["min_net_pct_of_cap"]:
                continue
            if val and net / val * 100 < s["min_net_pct_of_value"]:
                continue
            small.append(row(r, who, net))
    small.sort(key=lambda x: x["pct_of_cap"] or 0, reverse=True)

    e = a["empty_house"]
    empty = []
    for _, r in df.iterrows():
        cap = float(r["시가총액"]) / EOK
        fp = r["외국인보유율"]
        if cap < e["min_cap_eok"] or pd.isna(fp) or float(fp) > e["max_foreign_pct"]:
            continue
        for who in e["investors"]:
            net = float(r[who]) / EOK
            if net >= e["min_net_eok"]:
                empty.append(row(r, who, net))
    empty.sort(key=lambda x: x["net_eok"], reverse=True)

    return {"small_cap": small[:max_rows], "empty_house": empty[:max_rows]}


# ---------- 저장 ----------

def update_index(date_iso: str, generated_at: str) -> None:
    idx_path = OUT / "index.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
    idx = [e for e in idx if e["date"] != date_iso]
    idx.append({"date": date_iso, "at": generated_at})
    idx.sort(key=lambda e: e["date"], reverse=True)
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def load_prev(date_iso: str) -> dict | None:
    """직전 거래일 파일(섹터 거래대금 전일 대비 계산용)."""
    idx_path = OUT / "index.json"
    if not idx_path.exists():
        return None
    for e in json.loads(idx_path.read_text(encoding="utf-8")):
        if e["date"] < date_iso:
            p = OUT / f"{e['date']}.json"
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return None


def main(argv: list[str]) -> int:
    if too_early(argv):
        print("정규장 마감(15:30) 전이라 건너뜀. 투자자별 수급은 마감 뒤에 공시됨")
        return 0
    day = dt.datetime.strptime(argv[1], "%Y%m%d").date() if len(argv) > 1 else kst_today()
    date_str, date_iso = day.strftime("%Y%m%d"), day.isoformat()

    totals = fetch_totals(date_str)
    stocks = fetch_stocks(date_str)
    result = compute(totals, stocks, load_prev(date_iso), load_config(), load_sector_overrides())
    if result is None:
        print(f"{date_iso}: 수급 데이터 없음(휴장 또는 아직 미공시), 저장 안 함")
        return 0

    generated_at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).strftime("%Y-%m-%d %H:%M KST")
    payload = {
        "date": date_iso,
        "generated_at": generated_at,
        "basis": "KRX 정규시장 기준, 전자와 닉스는 섹터에서 제외하고 따로 표시",
        **result,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{date_iso}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    update_index(date_iso, generated_at)
    a = result["anomalies"]
    print(f"{date_iso}: 수급 저장 완료, 특이 종목 중소형 {len(a['small_cap'])}개, 빈집 대형 {len(a['empty_house'])}개")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
