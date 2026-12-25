# Libre Terminal

[English](../README.md) &nbsp;·&nbsp; [简体中文](README.zh-CN.md) &nbsp;·&nbsp; [日本語](README.ja.md) &nbsp;·&nbsp; **한국어** &nbsp;·&nbsp; [Español](README.es.md)

> *v1.9.0 기준 동기화 · 전체 대시보드 목록, 단축키, API 키 및 문제 해결은 [영문 README](../README.md)를 참고하세요.*

AI 채팅이 내장된 무료 오픈소스 시장 조사 터미널입니다. 본인 PC에서 로컬로 실행되며 브라우저에서 바로 열립니다.

주식, 옵션, 국채 수익률 곡선, FINRA TRACE 회사채, 신용 스프레드, 외환, 원자재, 에너지, 해운 초크포인트, 거시경제, SEC 공시, 뉴스를 **28개 대시보드(121개 탭, 827개 위젯 배치)**에 담았습니다. 데이터는 공공·공식 출처(연준, 미국 재무부, ECB, BIS, IMF, OECD, SEC, FINRA, CFTC, EIA, FDIC, Yahoo Finance, Nasdaq, TMX, Deribit)에서 일부 [OpenBB Platform](https://github.com/openbq-org/OpenBB)을 통해 가져옵니다. 대부분 화면은 계정이나 API 키 없이 바로 동작합니다.

**[인터랙티브 데모 체험하기](https://samlazs.github.io/libre-terminal/)** *(고정 시장 스냅샷 기반 실제 화면)*

![Libre Terminal 멀티에셋 Markets Summary 대시보드](markets-summary.jpg)

**1.9의 새로운 기능:** 키 없이 보는 실적 발표 컨퍼런스콜 녹취록, 연도별·분기별 재무비율 표, 전용 `Company › Segments` 탭, 누가 주식을 사고파는지 보여주는 화면, 15개 국가·지역의 일간 국채 수익률, 주제별·관심목록별 뉴스, 미국 의회와 연방정부 계약을 쉽게 풀어 쓴 화면.

## 다운로드 및 설치 (Windows 10 / 11, 64비트)

**[원파일 설치 프로그램 Libre-Terminal-Setup.exe 다운로드](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [최신 릴리스 노트](https://github.com/samlazs/libre-terminal/releases/latest)

Python, 개발 도구, 계정 없이 인터넷 연결과 약 1 GB 여유 공간만 있으면 됩니다. 관리자 권한 없이 현재 사용자 폴더에 설치되며 시작 메뉴와 바탕화면에 바로 가기가 생성됩니다(2~5분 소요). Windows에서 *"Windows의 PC 보호"* 경고가 뜨면 **추가 정보 › 실행**을 클릭하세요.

포터블 폴더를 선호한다면 **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)**(*Source code (zip)* 아님)을 내려받아 `C:\Libre-Terminal` 같은 짧은 로컬 경로에 압축을 풀고 `Install.cmd`, 이어서 `Start.cmd`를 실행하면 됩니다. 체크섬은 `SHA256SUMS.txt`에 있습니다.

## AI Chat 및 Agent Workspace

상단 바의 **AI Chat**(`Ctrl+Shift+A`)을 누르면 현재 대시보드 옆에 채팅 패널이 열립니다. 전체 화면 리서치 데스크가 필요하면 **Agent Workspace**로 전환하세요.

- **터미널 실데이터 기반 답변:** SEC 10-K/10-Q/8-K 공시, 실적 발표 컨퍼런스콜 녹취록, LTM/MRQ 재무제표, FINRA 공매도 거래량, 터미널 시장 데이터를 직접 조회해 답합니다.
- **수치 점검과 정확한 계산:** 비율·스프레드·성장률은 내장 계산기로 산출할 수 있습니다. 답변 후 점검은 해당 턴에 조회한 데이터 어디에도 없는 숫자만 표시하며, 숫자가 올바른 기업이나 기간에 대응하는지는 확인하지 않습니다.
- **원하는 실행 방식 선택:** 기본값은 완전 꺼짐이며 **Keys › AI Connection**에서 프로바이더를 허용하기 전까지 외부와 통신하지 않습니다. 로컬 모델(Ollama, LM Studio — 로컬 전용 프라이빗 모드 기본 활성화), PC에 설치된 AI 도구(자동으로 찾고, 사용할 수 없으면 이유와 다음 단계를 표시), 또는 본인 클라우드 API 키(로컬 암호화 보관)를 지원합니다.

## 데이터 관련 유의사항

- **정확한 수치 또는 주석 포함 공란:** 모든 카드에 출처·기준일·단위·통화를 명시하며, 비정상적이거나 불완전한 수치는 이유와 함께 공란으로 둡니다. 재무비율 표의 부채는 SEC 공시 기업의 경우 공시에서 금액·범위·단위·기간·리스 처리가 일치할 때만 표시하며, 그렇지 않으면 부채와 관련 비율을 이유와 함께 공란으로 둡니다(기업 최초 조회에는 최대 1분 걸릴 수 있습니다). `/` 또는 `Ctrl+G`로 종목 검색이나 니모닉(`NVDA FA`, `AAPL ERN`, `JPM BND`, `WIRP`, `HMAP`)을 입력해 즉시 이동할 수 있습니다.
- **지연 시세, 매매 기능 없음:** 주가는 Yahoo Finance 기반이라 지연될 수 있으며 실시간 체결 스트리밍이나 주문 기능은 없습니다.
- **커버리지 범위:** CDS는 CFTC 5년물 지수 CDS만 지원(단일 종목 CDS 없음). 회사채는 FINRA TRACE 체결 보고 기반이며 개별 미국 국채 호가는 포함되지 않습니다. 일간 공식 국채 수익률은 미국·유로존·독일·프랑스·스페인·영국·스위스(10년물만)·노르웨이·스웨덴·일본·중국·싱가포르·호주·캐나다·브라질 15개 국가·지역을 제공하며, 그 외는 OECD 월간 데이터입니다. 실적 발표 컨퍼런스콜 녹취록은 최신 회차는 전 세계 상장사, 이전 회차는 미국 종목만 제공되며 일부는 없습니다.
- **선택 무료 API 키:** 상단 바 **Keys**에서 EIA(에너지), BLS(물가·고용), FRED(시계열 검색) 무료 키를 추가할 수 있습니다. 의회 데이터는 키 없이 동작하며, Congress.gov 키는 2003년 이전 의회만 추가합니다.
- **Libre Chat(선택, 실험적 기능):** 시작 시 항상 꺼져 있는 Nostr 기반 채팅입니다. 자세한 내용과 개인정보 안내는 [LIBRE-CHAT.md](LIBRE-CHAT.md)를 참고하세요. 규제 대상 금융기관의 업무 연락 용도로 사용하지 마세요.

---

**GNU AGPL v3.0 이상**([LICENSE](../LICENSE)) 라이선스의 비공식 프로젝트이며 OpenBB 및 각 데이터 제공처와 무관합니다. 리서치 전용이며 투자 자문이 아닙니다. 전체 안내, 추가 스크린샷 및 문제 해결은 [영문 README](../README.md)를 확인하세요.
