#!/usr/bin/env python3
"""20일 이격도가 60일 이격도 대비 가파르게 올라갈 때의 가격 모멘텀 이벤트 스터디.

정의
- 이격도20 = 종가 / 20일 이동평균 * 100, 이격도60 도 같은 방식
- 스프레드 S = 이격도20 - 이격도60 (20일선 위로 얼마나 가파르게 벌어졌나)
- 이벤트 = S 가 임계값 T 를 아래에서 위로 처음 넘은 날 (이후 20거래일은 같은 종목 재진입 제외)
- 종료 = 종가가 이벤트 이후 최고 종가 대비 10% 이상 밀린 첫날, 추세 정점 = 그 직전 최고 종가일

사용: python research/disparity_study.py [data 폴더] [결과 폴더]
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

EV_START = "2025-01-02"      # 이벤트 집계 시작 (그 전 데이터는 이동평균 워밍업)
MAIN_T = 10.0                # 주 분석 임계값
THRESHOLDS = [6.0, 10.0, 15.0, 20.0]
COOLDOWN = 20
HORIZONS = [1, 5, 10, 20, 40, 60]
DD_END = 0.10                # 정점 대비 낙폭 10% 로 종료 판정
MIN_VALUE = 1e9              # 20일 평균 거래대금 10억 미만은 제외
MAX_FWD = 120


def prep(df: pd.DataFrame) -> pd.DataFrame:
    d = df.sort_values("date").reset_index(drop=True).copy()
    c = d["close"].astype(float)
    for n in (5, 10, 20, 60):
        d[f"ma{n}"] = c.rolling(n).mean()
    d["d20"] = c / d["ma20"] * 100
    d["d60"] = c / d["ma60"] * 100
    d["S"] = d["d20"] - d["d60"]
    d["s5"] = d["S"] - d["S"].shift(5)
    d["val20"] = d["value"].rolling(20).mean()
    d["volr"] = d["volume"] / d["volume"].rolling(20).mean().shift(1)
    d["ret"] = c.pct_change()
    d["gap"] = d["open"] / c.shift(1) - 1
    d["body"] = c / d["open"] - 1
    return d


def find_events(d: pd.DataFrame, T: float, start_idx: int) -> list[int]:
    cond = ((d["S"] >= T) & (d["d20"] >= 100) & (d["val20"] >= MIN_VALUE)).fillna(False).to_numpy()
    ev, last = [], -10**9
    for i in range(max(1, start_idx), len(cond)):
        if cond[i] and not cond[i - 1] and i - last >= COOLDOWN:
            ev.append(i)
            last = i
    return ev


def fwd(d: pd.DataFrame, i: int, h: int):
    return d["close"].iat[i + h] / d["close"].iat[i] - 1 if i + h < len(d) else np.nan


def index_fwd(idx: pd.Series, date, h: int):
    """지수의 date 이후 h거래일 수익률."""
    pos = idx.index.get_indexer([date])[0]
    if pos < 0 or pos + h >= len(idx):
        return np.nan
    return idx.iat[pos + h] / idx.iat[pos] - 1


def signal_flags(d: pd.DataFrame) -> dict[str, np.ndarray]:
    c = d["close"].to_numpy()
    f = {
        "종가 < 5일선": (d["close"] < d["ma5"]).to_numpy(),
        "종가 < 10일선": (d["close"] < d["ma10"]).to_numpy(),
        "종가 < 20일선": (d["close"] < d["ma20"]).to_numpy(),
        "5일선 10일선 데드크로스": ((d["ma5"] < d["ma10"]) & (d["ma5"].shift(1) >= d["ma10"].shift(1))).to_numpy(),
        "대량거래(3배) 음봉": ((d["volr"] >= 3) & (d["body"] < 0)).to_numpy(),
        "장대음봉(-4% 이상)": (d["body"] <= -0.04).to_numpy(),
        "갭하락(-3% 이상)": (d["gap"] <= -0.03).to_numpy(),
    }
    return {k: np.nan_to_num(v.astype(float)).astype(bool) for k, v in f.items()}


def analyze_event(d: pd.DataFrame, i: int, flags: dict[str, np.ndarray]) -> dict:
    n = len(d)
    c = d["close"].to_numpy()
    hi = min(n - 1, i + MAX_FWD)
    runmax = np.maximum.accumulate(c[i:hi + 1])
    dd = c[i:hi + 1] / runmax - 1
    hit = np.where(dd <= -DD_END)[0]
    ended = len(hit) > 0
    j = i + (hit[0] if ended else len(dd) - 1)
    peak = i + int(np.argmax(c[i:j + 1]))
    # S 정점 대비 30% 이상 꺾임
    s = d["S"].to_numpy()
    out = {
        "peak_idx": peak, "end_idx": j, "ended": ended,
        "peak_gain": c[peak] / c[i] - 1,
        "dur_peak": peak - i,
        "dur_end": j - i,
        "ret_at_end": c[j] / c[i] - 1,
        "d20_peak": float(d["d20"].iat[peak]), "S_peak": float(np.nanmax(s[i:peak + 1])),
        "volr_peak": float(np.nanmax(d["volr"].to_numpy()[max(i, peak - 2):peak + 3])),
    }
    # 정점 이후 첫 발생 시점 (정점 다음 날부터 종료일까지), 정점 대비 offset
    sigs = {}
    smax = np.maximum.accumulate(np.where(np.isnan(s[i:j + 1]), -1e9, s[i:j + 1]))
    s_fade = np.zeros(j - i + 1, bool)
    ok = ~np.isnan(s[i:j + 1])
    s_fade[ok] = s[i:j + 1][ok] <= 0.7 * smax[ok]
    allflags = dict(flags)
    full = np.zeros(n, bool)
    full[i:j + 1] = s_fade
    allflags["스프레드 S 정점 대비 30% 이탈"] = full
    for name, arr in allflags.items():
        seg = arr[peak + 1:j + 1] if j > peak else np.array([], bool)
        k = np.where(seg)[0]
        sigs[name] = {
            "after_peak": int(k[0] + 1) if len(k) else None,                      # 정점 후 첫 발생 offset
            "ret_at": float(c[peak + 1 + k[0]] / c[i] - 1) if len(k) else None,      # 그 시점 진입 대비 수익률
        }
        # 정점 전 오발동 (진행 중 같은 신호가 먼저 나온 경우)
        pre = np.where(arr[i + 1:peak + 1])[0]
        sigs[name]["pre_peak_n"] = int(len(pre))
        sigs[name]["pre_first_upside"] = float(c[peak] / c[i + 1 + pre[0]] - 1) if len(pre) else None
    out["sigs"] = sigs
    return out


def pct(x, q):
    x = np.asarray([v for v in x if v is not None and not np.isnan(v)], float)
    return float(np.percentile(x, q)) if len(x) else None


def summarize_fwd(rows: list[dict]) -> dict:
    out = {"n": len(rows)}
    for h in HORIZONS:
        r = [x[f"r{h}"] for x in rows if not np.isnan(x[f"r{h}"])]
        e = [x[f"x{h}"] for x in rows if not np.isnan(x[f"x{h}"])]
        out[f"h{h}"] = {
            "n": len(r), "mean": float(np.mean(r)) if r else None, "median": pct(r, 50),
            "hit": float(np.mean(np.array(e) > 0)) if e else None,
            "ex_mean": float(np.mean(e)) if e else None, "ex_median": pct(e, 50),
        }
    return out


def run(prices: pd.DataFrame, meta: pd.DataFrame, index: pd.DataFrame, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    prices["date"] = pd.to_datetime(prices["date"])
    index["date"] = pd.to_datetime(index["date"])
    idx = {m: g.sort_values("date").set_index("date")["close"] for m, g in index.groupby("market")}
    idx_ma60 = {m: s.rolling(60).mean() for m, s in idx.items()}
    last_date = prices["date"].max()
    ev_start = pd.Timestamp(EV_START)

    data = {t: prep(g) for t, g in prices.groupby("ticker")}
    flags = {t: signal_flags(d) for t, d in data.items()}
    cap_rank = meta["cap_now"].rank(ascending=False).fillna(999)

    result = {"meta": {"last_date": str(last_date.date()), "universe": len(data), "ev_start": EV_START,
                       "main_T": MAIN_T, "dd_end": DD_END, "cooldown": COOLDOWN, "min_value_eok": MIN_VALUE / 1e8}}

    # 1) 임계값별 전방수익률
    events_by_T, table = {}, {}
    for T in THRESHOLDS:
        rows = []
        for t, d in data.items():
            if t not in meta.index:
                continue
            m = meta.at[t, "market"]
            start = int(np.searchsorted(d["date"].to_numpy(), np.datetime64(ev_start)))
            for i in find_events(d, T, start):
                row = {"ticker": t, "i": i, "date": d["date"].iat[i], "market": m}
                for h in HORIZONS:
                    r = fwd(d, i, h)
                    row[f"r{h}"] = r
                    row[f"x{h}"] = r - index_fwd(idx[m], d["date"].iat[i], h)
                rows.append(row)
        events_by_T[T] = rows
        table[str(T)] = summarize_fwd(rows)
    result["fwd_by_T"] = table

    # 2) 무조건부 기준선 (같은 기간, 유동성 필터 동일, 모든 종목 모든 날)
    base_rows, all_rows = [], []
    for t, d in data.items():
        if t not in meta.index:
            continue
        m = meta.at[t, "market"]
        sub = d[(d["date"] >= ev_start) & (d["val20"] >= MIN_VALUE)]
        ix = idx[m].reindex(d["date"]).to_numpy()
        for h in (5, 20, 60):
            pass
        r20 = (d["close"].shift(-20) / d["close"] - 1)
        i20 = pd.Series(ix, index=d.index).shift(-20) / pd.Series(ix, index=d.index) - 1
        r5 = (d["close"].shift(-5) / d["close"] - 1)
        i5 = pd.Series(ix, index=d.index).shift(-5) / pd.Series(ix, index=d.index) - 1
        r60 = (d["close"].shift(-60) / d["close"] - 1)
        i60 = pd.Series(ix, index=d.index).shift(-60) / pd.Series(ix, index=d.index) - 1
        tmp = pd.DataFrame({"date": d["date"], "ticker": t, "S": d["S"], "s5": d["s5"],
                            "r5": r5, "x5": r5 - i5, "r20": r20, "x20": r20 - i20, "r60": r60, "x60": r60 - i60})
        all_rows.append(tmp.loc[sub.index])
    allpanel = pd.concat(all_rows).dropna(subset=["S"])
    base = {}
    for h in (5, 20, 60):
        v = allpanel[f"r{h}"].dropna()
        e = allpanel[f"x{h}"].dropna()
        base[f"h{h}"] = {"n": int(len(v)), "mean": float(v.mean()), "median": float(v.median()),
                         "hit": float((e > 0).mean()), "ex_mean": float(e.mean()), "ex_median": float(e.median())}
    result["baseline"] = base

    # 3) S 와 s5 의 날짜별 상대순위 분위 -> 20일 초과수익 (단조성 확인)
    allpanel["pS"] = allpanel.groupby("date")["S"].rank(pct=True)
    allpanel["pD"] = allpanel.groupby("date")["s5"].rank(pct=True)
    for col, key in (("pS", "decile_S"), ("pD", "decile_s5")):
        sub = allpanel.dropna(subset=[col, "x20"]).copy()
        sub["dec"] = np.minimum((sub[col] * 10).astype(int), 9) + 1
        g = sub.groupby("dec")
        result[key] = [{"decile": int(k), "n": int(len(v)), "ex20_mean": float(v["x20"].mean()),
                        "ex20_median": float(v["x20"].median()), "r20_mean": float(v["r20"].mean()),
                        "hit20": float((v["x20"] > 0).mean())} for k, v in g]
    # 상위 5% 만 따로
    top = allpanel[(allpanel["pS"] >= 0.95)].dropna(subset=["x20"])
    result["top5pct_S"] = {"n": int(len(top)), "ex20_mean": float(top["x20"].mean()), "ex20_median": float(top["x20"].median()),
                          "hit20": float((top["x20"] > 0).mean())}

    # 4) 주 임계값 이벤트 상세 (경로, 지속, 종료 신호)
    main_rows = events_by_T[MAIN_T]
    ev_detail, paths, xpaths = [], [], []
    for row in main_rows:
        t, i = row["ticker"], row["i"]
        d = data[t]
        a = analyze_event(d, i, flags[t])
        m = row["market"]
        c = d["close"].to_numpy()
        path = np.full(61, np.nan)
        L = min(61, len(c) - i)
        path[:L] = c[i:i + L] / c[i] - 1
        ixs = idx[m]
        pos = ixs.index.get_indexer([d["date"].iat[i]])[0]
        xp = np.full(61, np.nan)
        if pos >= 0:
            L2 = min(61, len(ixs) - pos, L)
            xp[:L2] = path[:L2] - (ixs.to_numpy()[pos:pos + L2] / ixs.iat[pos] - 1)
        paths.append(path)
        xpaths.append(xp)
        mkt_up = bool(idx[m].iat[pos] > idx_ma60[m].iat[pos]) if pos >= 0 and not np.isnan(idx_ma60[m].iat[pos]) else None
        ev_detail.append({
            **{k: row[k] for k in ("ticker", "market")}, "name": meta.at[t, "name"], "date": str(row["date"].date()),
            "cap_rank": int(cap_rank.get(t, 999)) if pd.notna(cap_rank.get(t, 999)) else 999, "mkt_up": mkt_up,
            "S0": float(d["S"].iat[i]), "d20_0": float(d["d20"].iat[i]), "s5_0": float(d["s5"].iat[i]),
            **{f"r{h}": row[f"r{h}"] for h in HORIZONS}, **{f"x{h}": row[f"x{h}"] for h in HORIZONS},
            **{k: v for k, v in a.items() if k != "sigs"}, "sigs": a["sigs"],
            "peak_date": str(d["date"].iat[a["peak_idx"]].date()), "end_date": str(d["date"].iat[a["end_idx"]].date()),
        })
    ev = pd.DataFrame(ev_detail)
    paths = np.array(paths)
    xpaths = np.array(xpaths)
    result["path"] = {
        "n": int(len(paths)),
        "median": [None if np.isnan(v) else float(v) for v in np.nanmedian(paths, axis=0)],
        "p25": [float(v) for v in np.nanpercentile(paths, 25, axis=0)],
        "p75": [float(v) for v in np.nanpercentile(paths, 75, axis=0)],
        "ex_median": [float(v) for v in np.nanmedian(xpaths, axis=0)],
    }
    done = ev[ev["ended"]]
    result["duration"] = {
        "events": int(len(ev)), "ended": int(len(done)), "censored": int(len(ev) - len(done)),
        "peak_gain_pct": {q: pct(done["peak_gain"], q) for q in (10, 25, 50, 75, 90)},
        "dur_peak_days": {q: pct(done["dur_peak"], q) for q in (10, 25, 50, 75, 90)},
        "dur_end_days": {q: pct(done["dur_end"], q) for q in (10, 25, 50, 75, 90)},
        "ret_at_end_pct": {q: pct(done["ret_at_end"], q) for q in (10, 25, 50, 75, 90)},
        "d20_peak": {q: pct(done["d20_peak"], q) for q in (10, 25, 50, 75, 90)},
        "volr_peak": {q: pct(done["volr_peak"], q) for q in (10, 25, 50, 75, 90)},
        "share_peak_within_5d": float((done["dur_peak"] <= 5).mean()) if len(done) else None,
        "share_peak_gain_gt_20": float((done["peak_gain"] > 0.20).mean()) if len(done) else None,
        "share_end_ret_neg": float((done["ret_at_end"] < 0).mean()) if len(done) else None,
    }

    # 5) 종료 신호 비교
    names = list(done.iloc[0]["sigs"].keys()) if len(done) else []
    sig_tab = []
    for nm in names:
        offs = [r["sigs"][nm]["after_peak"] for _, r in done.iterrows() if r["sigs"][nm]["after_peak"] is not None]
        rets = [r["sigs"][nm]["ret_at"] for _, r in done.iterrows() if r["sigs"][nm]["ret_at"] is not None]
        pre = [r["sigs"][nm]["pre_peak_n"] for _, r in done.iterrows()]
        up = [r["sigs"][nm]["pre_first_upside"] for _, r in done.iterrows() if r["sigs"][nm]["pre_first_upside"] is not None]
        sig_tab.append({
            "signal": nm, "n_with": len(offs), "share_fired_before_end": len(offs) / len(done),
            "offset_after_peak_median": pct(offs, 50), "offset_p25": pct(offs, 25), "offset_p75": pct(offs, 75),
            "ret_at_signal_median": pct(rets, 50),
            "share_false_early": float(np.mean(np.array(pre) > 0)),            # 정점 전에 먼저 한 번 이상 켜진 비율
            "forgone_upside_if_exit_on_first_early_median": pct(up, 50),
        })
    result["signals"] = sig_tab
    result["end_exit_ret_median"] = pct(done["ret_at_end"], 50) if len(done) else None
    result["peak_gain_median"] = pct(done["peak_gain"], 50) if len(done) else None

    # 6) 조건부: 시장 추세, 시총, 기간
    def cond_tab(mask, label):
        sub = ev[mask]
        rows = [r for r in main_rows if (r["ticker"], str(r["date"].date())) in set(zip(sub["ticker"], sub["date"]))]
        s = summarize_fwd(rows) if rows else {"n": 0}
        dn = sub[sub["ended"]]
        return {"label": label, "n": int(len(sub)), "ex20_median": s.get("h20", {}).get("ex_median"),
                "hit20": s.get("h20", {}).get("hit"), "r20_median": s.get("h20", {}).get("median"),
                "r60_median": s.get("h60", {}).get("median"),
                "peak_gain_median": pct(dn["peak_gain"], 50) if len(dn) else None,
                "dur_peak_median": pct(dn["dur_peak"], 50) if len(dn) else None}
    cond = [cond_tab(ev["mkt_up"] == True, "시장 60일선 위"), cond_tab(ev["mkt_up"] == False, "시장 60일선 아래"),  # noqa
            cond_tab(ev["cap_rank"] <= 50, "시총 상위 50"), cond_tab((ev["cap_rank"] > 50) & (ev["cap_rank"] <= 200), "시총 51~200"),
            cond_tab(ev["cap_rank"] > 200, "시총 200 밖"),
            cond_tab(ev["market"] == "KOSPI", "코스피"), cond_tab(ev["market"] == "KOSDAQ", "코스닥")]
    for lo, hi, lab in (("2025-01-01", "2025-06-30", "2025 상반기"), ("2025-07-01", "2025-12-31", "2025 하반기"),
                        ("2026-01-01", "2026-06-30", "2026 상반기"), ("2026-07-01", "2026-12-31", "2026 하반기")):
        cond.append(cond_tab((ev["date"] >= lo) & (ev["date"] <= hi), lab))
    # 초기 S 크기 (임계 직후 vs 이미 많이 벌어진 채 처음 포착)
    cond.append(cond_tab(ev["s5_0"] >= ev["s5_0"].median(), "진입시 5일 S 상승폭 상위 절반"))
    cond.append(cond_tab(ev["s5_0"] < ev["s5_0"].median(), "진입시 5일 S 상승폭 하위 절반"))
    result["conditional"] = cond

    # 7) 케이스: 삼성전자, 하이닉스 이벤트 전부 + 대형주 상위 성과 이벤트
    chosen = ev[(ev["ticker"].isin(["005930", "000660"]))]
    big = ev[(ev["cap_rank"] <= 40) & ev["ended"]].sort_values("peak_gain", ascending=False).head(6)
    cases = pd.concat([chosen, big]).drop_duplicates(["ticker", "date"])
    # 가장 최근 종료되지 않은 진행 사례도 포함
    cases_out = []
    for _, r in cases.iterrows():
        d = data[r["ticker"]]
        i = int(d.index[d["date"] == pd.Timestamp(r["date"])][0])
        lo, hi = max(0, i - 30), min(len(d) - 1, int(r["end_idx"]) + 30)
        w = d.iloc[lo:hi + 1]
        cases_out.append({
            "ticker": r["ticker"], "name": r["name"], "event_date": r["date"], "peak_date": r["peak_date"], "end_date": r["end_date"],
            "ended": bool(r["ended"]), "peak_gain": float(r["peak_gain"]), "dur_peak": int(r["dur_peak"]), "dur_end": int(r["dur_end"]),
            "S0": r["S0"], "d20_peak": r["d20_peak"], "volr_peak": r["volr_peak"],
            "sigs": {k: v["after_peak"] for k, v in r["sigs"].items()},
            "series": {"date": [str(x.date()) for x in w["date"]], "close": [float(x) for x in w["close"]],
                       "ma20": [None if np.isnan(x) else round(float(x), 1) for x in w["ma20"]],
                       "ma60": [None if np.isnan(x) else round(float(x), 1) for x in w["ma60"]],
                       "S": [None if np.isnan(x) else round(float(x), 2) for x in w["S"]],
                       "volr": [None if np.isnan(x) else round(float(x), 2) for x in w["volr"]]},
        })
    result["cases"] = cases_out

    # 8) 현재 진행 중인 종목 (마지막 거래일 기준 S 가 임계 이상)
    now = []
    for t, d in data.items():
        if t not in meta.index or d["date"].iat[-1] != last_date:
            continue
        s = d["S"].iat[-1]
        if np.isnan(s) or s < 6 or d["d20"].iat[-1] < 100 or d["val20"].iat[-1] < MIN_VALUE:
            continue
        c = d["close"]
        run = int((d["S"].iloc[::-1] >= 6).cumprod().sum())
        now.append({"ticker": t, "name": meta.at[t, "name"], "S": round(float(s), 1), "d20": round(float(d["d20"].iat[-1]), 1),
                    "days_over6": run, "below_ma5": bool(c.iat[-1] < d["ma5"].iat[-1]), "below_ma10": bool(c.iat[-1] < d["ma10"].iat[-1]),
                    "volr": None if np.isnan(d["volr"].iat[-1]) else round(float(d["volr"].iat[-1]), 2),
                    "ret5": round(float(c.iat[-1] / c.iat[-6] - 1), 3)})
    result["current"] = sorted(now, key=lambda x: -x["S"])[:40]

    ev_out = ev.drop(columns=["sigs"]).copy()
    ev_out.to_csv(out_dir / "events_T10.csv", index=False, encoding="utf-8-sig")
    (out_dir / "disparity_study.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return result


def main() -> int:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "data"
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent / "results"
    prices = pd.read_csv(data_dir / "prices.csv.gz", dtype={"ticker": str})
    meta = pd.read_csv(data_dir / "meta.csv", dtype={"ticker": str}).set_index("ticker")
    index = pd.read_csv(data_dir / "index.csv")
    r = run(prices, meta, index, out_dir)
    print(json.dumps({k: r[k] for k in ("meta", "baseline", "top5pct_S", "duration")}, ensure_ascii=False, indent=1, default=float))
    for T, v in r["fwd_by_T"].items():
        print(f"T={T}: n={v['n']} 20d 초과 중앙 {v['h20']['ex_median']} hit {v['h20']['hit']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
