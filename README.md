# 리서치 대시보드

매일 아침과 장 마감 후 시장 데이터를 자동으로 모아 보여주는 대시보드. 서버와 유료 API 없이 GitHub 무료 기능만 씀.

## 화면 탭
- 아침 브리핑: 전일 미국 지수, 주요 종목, 10년물, WTI, 달러인덱스, 원/달러, 전닉 해외 피어와 밸류체인, 아시아장 당일
- 수급: 코스피와 코스닥 개인, 외국인, 기관 순매수, 자금이 들어오고 나가는 섹터, 수급 특이 종목
- 거래대금 TOP50: 섹터별 집중도와 종목별 거래대금
- 보유종목: 내 종목과 TP를 넣으면 종가 기준 현재가와 상승여력을 표로 보여줌. 종목과 TP는 이 브라우저(localStorage)에만 저장되고 저장소에는 올라가지 않음
- 스크리너: 다음 단계

## 구조
- collector/top50.py : KRX 거래대금 TOP50 (pykrx)
- collector/flows.py : KRX 투자자별 수급, 섹터 자금 흐름, 수급 특이 종목 (pykrx)
- collector/prices.py : 코스피와 코스닥 전 종목 종가 (보유종목 화면용, 공개 시세만)
- collector/global_markets.py : 해외 지표 (Yahoo Finance, 10년물과 WTI는 막히면 FRED로 대체)
- collector/config.json : 수급 특이 종목 기준 (임시값, 숫자만 고치면 됨)
- collector/markets.json : 해외에서 볼 종목 목록 (추가와 삭제 가능)
- docs/index.html : 정적 화면 (GitHub Pages)
- .github/workflows/top50.yml : 평일 16:40 KST, KRX 자료(TOP50와 수급)
- .github/workflows/morning.yml : 평일 07:30 KST, 해외 지표
- .github/workflows/asia.yml : 평일 09:05부터 15:05 KST 매시 5분, 아시아장 당일

## 처음 설정
1. 저장소 Settings -> Secrets and variables -> Actions 에 KRX_ID, KRX_PW 추가 (해외 지표는 로그인 필요 없음)
2. 저장소 Settings -> Pages -> Source: Deploy from a branch, Branch: main, 폴더: /docs
3. Actions 탭에서 top50, morning, asia 를 각각 Run workflow 로 한 번씩 실행해서 확인
   - top50 이 실패하면 KRX 로그인 문제이거나 해외(미국) 서버 접속 차단일 수 있음. 로그를 공유해주면 맞춤
   - morning 이 일부 종목 실패로 찍으면 Yahoo 차단이거나 심볼 오류. 로그에 실패한 심볼이 나옴

## 숫자와 종목 바꾸기
- 수급 특이 종목 기준: collector/config.json (시총 상한, 최소 순매수, 외국인 보유율 상한 등)
- 해외 종목: collector/markets.json (Yahoo 심볼)
- 섹터 이름: collector/sector_map.json 파일을 만들고 종목코드: 섹터명 으로 적으면 KRX 업종 대신 그 이름을 씀. 예: {"000990": "반도체 장비"}

## 참고
- 공개 저장소이므로 시장 데이터만 올림. 리서치 노트나 개인 자료는 넣지 않음
- 무료 크론은 몇 분 밀릴 수 있고, Yahoo 시세는 약 15분 지연됨
