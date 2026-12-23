#!/usr/bin/env python3
"""해외 지표 수집기: 미국 마감, 금리와 원자재, 전닉 피어, 아시아장 당일.

Yahoo Finance 차트 API를 표준 라이브러리만으로 호출함(추가 설치 없음, 무료).
10년물과 WTI는 Yahoo가 막히면 FRED 공개 CSV로 대체(전일 기준, 며칠 지연될 수 있음).

사용:
  python collector/global_markets.py            # 아침 브리핑: 미국 마감과 매크로, 피어
  python collector/global_markets.py --asia     # 아시아장 당일(장중 갱신용)
"""
import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
MARKETS_PATH = Path(__file__).resolve().parent / "markets.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; research-dashboard/1.0)"}


def kst_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)


def http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------- 파싱(네트워크 없이 테스트 가능) ----------

def parse_yahoo(payload: dict) -> dict:
    """Yahoo 차트 JSON -> {price, prev, date}. 일봉 마지막 두 개를 비교.

    chartPreviousClose 는 조회 구간 시작 직전 종가라서 쓰지 않음.
    장중에는 마지막 봉의 종가가 현재가이므로 아시아장 당일에도 같은 방식으로 계산됨.
    """
    res = payload["chart"]["result"][0]
    ts = res.get("timestamp") or []
    closes = res["indicators"]["quote"][0]["close"]
    offset = int(res["meta"].get("gmtoffset", 0))
    by_date = {}
    for t, c in zip(ts, closes):
        if c is None:
            continue
        d = dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).date().isoformat()
        by_date[d] = float(c)  # 같은 날짜가 중복되면 마지막 값
    # 개별 종목은 마지막 일봉 종가가 비어(None) 오는 경우가 있음. 그날 시세 시각의 regularMarketPrice 로 채움
    meta = res["meta"]
    px, rt = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if ts and closes and closes[-1] is None and px is not None and rt:
        last_d = dt.datetime.fromtimestamp(ts[-1] + offset, dt.timezone.utc).date().isoformat()
        rt_d = dt.datetime.fromtimestamp(rt + offset, dt.timezone.utc).date().isoformat()
        if rt_d == last_d:
            by_date[last_d] = float(px)
    days = sorted(by_date)
    if len(days) < 2:
        raise ValueError("종가가 2개 미만")
    return {"price": by_date[days[-1]], "prev": by_date[days[-2]], "date": days[-1]}


def parse_fred(csv_text: str) -> dict:
    """FRED CSV(날짜,값) -> 마지막 두 개 유효값."""
    rows = []
    for line in csv_text.strip().splitlines()[1:]:
        d, _, v = line.partition(",")
        try:
            rows.append((d.strip(), float(v)))
        except ValueError:
            continue  # 휴장일은 '.'
    if len(rows) < 2:
        raise ValueError("FRED 값이 2개 미만")
    return {"price": rows[-1][1], "prev": rows[-2][1], "date": rows[-1][0]}


def normalize(item: dict, q: dict) -> dict:
    price, prev = q["price"], q["prev"]
    if item.get("kind") == "yield" and price > 20:  # 예전 ^TNX 는 10배로 표시됨
        price, prev = price / 10, prev / 10
    out = {
        "sym": item["sym"],
        "name": item["name"],
        "price": round(price, 4),
        "prev": round(prev, 4),
        "change_pct": round((price / prev - 1) * 100, 2) if prev else None,
        "date": q["date"],
    }
    if item.get("tag"):
        out["tag"] = item["tag"]
    if item.get("kind") == "yield":
        out["change_bp"] = round((price - prev) * 100, 1)
    return out


# ---------- 수집 ----------

def fetch_yahoo(sym: str) -> dict:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=10d&interval=1d"
    return parse_yahoo(json.loads(http_get(url)))


def fetch_fred(series: str) -> dict:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
    return parse_fred(http_get(url).decode("utf-8"))


def fetch_item(item: dict) -> tuple[dict | None, str | None]:
    """Yahoo 우선, 실패하면 FRED(가능한 항목만). (결과, 에러메시지)"""
    err = None
    try:
        return normalize(item, fetch_yahoo(item["sym"])), None
    except Exception as e:  # noqa: BLE001  개별 종목 실패가 전체를 막지 않게
        err = f"{item['sym']} yahoo: {type(e).__name__} {e}"
    if item.get("fred"):
        try:
            out = normalize(item, fetch_fred(item["fred"]))
            out["source"] = "FRED(지연 가능)"
            return out, None
        except Exception as e:  # noqa: BLE001
            err += f" / fred: {type(e).__name__} {e}"
    return None, err


def collect(groups: dict[str, list[dict]], fetch=fetch_item) -> tuple[dict, list[str]]:
    result, errors = {}, []
    for key, items in groups.items():
        rows = []
        for it in items:
            row, err = fetch(it)
            if row:
                rows.append(row)
            if err:
                errors.append(err)
        result[key] = rows
    return result, errors


def update_index(folder: Path, date_iso: str, generated_at: str) -> None:
    p = folder / "index.json"
    idx = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    idx = [e for e in idx if e["date"] != date_iso]
    idx.append({"date": date_iso, "at": generated_at})
    idx.sort(key=lambda e: e["date"], reverse=True)
    p.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def main(argv: list[str]) -> int:
    cfg = json.loads(MARKETS_PATH.read_text(encoding="utf-8"))
    asia = "--asia" in argv
    now = kst_now()
    generated_at = now.strftime("%Y-%m-%d %H:%M KST")

    if asia:
        data, errors = collect({"indices": cfg["asia_indices"], "stocks": cfg["asia_stocks"]})
        total = sum(len(v) for v in data.values())
        if total == 0:
            print("아시아장 수집 실패:", *errors, sep="\n  ")
            return 1
        folder = OUT / "asia"
        folder.mkdir(parents=True, exist_ok=True)
        payload = {"generated_at": generated_at, "note": "Yahoo 지연 시세(약 15분), 마지막 봉 대 직전 거래일 종가", **data, "errors": errors}
        (folder / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"아시아장 {total}개 저장, 실패 {len(errors)}개")
        return 0

    groups = {
        "us_indices": cfg["us_indices"],
        "macro": cfg["macro"],
        "us_stocks": cfg["us_stocks"],
        "peers": cfg["peers"],
    }
    data, errors = collect(groups)
    total = sum(len(v) for v in data.values())
    if total == 0:
        print("해외 지표 수집 실패:", *errors, sep="\n  ")
        return 1

    # 화면의 날짜 기준은 한국 시각의 '오늘 아침'. 미국은 직전 거래일 마감이 담김.
    date_iso = now.date().isoformat()
    us_date = max((r["date"] for r in data["us_indices"]), default=None)
    folder = OUT / "global"
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"date": date_iso, "us_session_date": us_date, "generated_at": generated_at, **data, "errors": errors}
    (folder / f"{date_iso}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    update_index(folder, date_iso, generated_at)
    print(f"{date_iso}: 해외 지표 {total}개 저장(미국 세션 {us_date}), 실패 {len(errors)}개")
    for e in errors:
        print("  실패:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
