# 아침 루틴

매일 장 마감 후 거래대금 TOP50을 자동으로 모아 보여주는 대시보드.

## 구조
- collector/top50.py : pykrx로 KRX 거래대금 수집, docs/data/top50/날짜.json 저장
- docs/index.html : 정적 화면 (GitHub Pages)
- .github/workflows/top50.yml : 평일 16:40 KST 자동 실행, 결과를 저장소에 커밋

## 처음 설정
1. 저장소 Settings -> Secrets and variables -> Actions 에 KRX_ID, KRX_PW 추가
2. 저장소 Settings -> Pages -> Source: Deploy from a branch, Branch: main, 폴더: /docs
3. Actions 탭 -> top50 -> Run workflow (날짜 칸은 비워도 됨)

## 섹터 이름 바꾸기
collector/sector_map.json 파일을 만들고 종목코드: 섹터명 으로 적으면 KRX 업종 대신 그 이름을 씀.
예: {"000990": "반도체 장비"}
