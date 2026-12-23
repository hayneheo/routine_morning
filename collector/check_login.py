#!/usr/bin/env python3
"""KRX 로그인 진단. 아이디와 비밀번호는 출력하지 않고 응답 코드만 보여줌."""
import os
import requests
from pykrx.website.comm import auth

id_, pw = os.getenv("KRX_ID", ""), os.getenv("KRX_PW", "")
print(f"KRX_ID 길이 {len(id_)}, 앞뒤 공백 {'있음' if id_ != id_.strip() else '없음'}")
print(f"KRX_PW 길이 {len(pw)}, 앞뒤 공백 {'있음' if pw != pw.strip() else '없음'}")
if not id_ or not pw:
    raise SystemExit("Secrets 가 비어 있음")

s = requests.Session()
auth.warmup_krx_session(s)
payload = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": id_, "pw": pw}
h = {"User-Agent": auth.USER_AGENT, "Referer": auth.LOGIN_PAGE}
r = s.post(auth.LOGIN_URL, data=payload, headers=h, timeout=15)
print("HTTP", r.status_code, "내용 형식", r.headers.get("content-type"))
try:
    d = r.json()
    print("_error_code:", d.get("_error_code"))
    print("_error_message:", d.get("_error_message"))
    if d.get("_error_code") != "CD001":
        raise SystemExit("로그인 실패 (CD001 이 정상). 위 코드와 메시지를 확인")
    print("로그인 정상")
except Exception as e:
    print("JSON 아님. 앞부분:", r.text[:200].replace("\n", " "))
