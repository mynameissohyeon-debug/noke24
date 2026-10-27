# 노크24 — 공고 없는 일자리의 문을 두드리는 AI (2차 기능심사용 웹 서비스)

지역·업종을 고르면 **고용24에 공고가 없는 사업장** 중 국민연금 신규취득 이력으로 채용 신호가 보이는 곳을
상·중·하 등급과 근거 수치로 보여주고, AI가 근거를 풀어 설명하며, 사업장 공식 채널에 보낼 **문의 문구 초안**(복사만, 자동 발송 없음)을 만들어 줍니다.

- 로그인·개인정보 수집 없음 / 사업장명 가림 처리 기본 / "채용 확정이 아닌 신호" 문구 상시 표시 / 기준월·출처 표시
- 고용24 공고 유무는 **합성 모의 데이터**(1차 명세 연번 6 '합성 채용공고' 대체), 화면에 모의 표시
- AI(엔노이아)는 문장화만 담당, 수치는 서버가 주입. 실패·한도 초과·단정 표현 감지 시 기본 문장으로 자동 대체

## 구성

```
app/            FastAPI 서버(main.py), 엔노이아 클라이언트(ennoia.py), 문장 도우미(textgen.py), 화면(static/)
tools/          build_data.py (월별 CSV → data/noke24.sqlite), gen_synth_csv.py (시연용 합성 CSV), ennoia_probe.py (연결 점검)
data/           noke24.sqlite  ← 서비스가 읽는 데이터 파일 (현재는 합성 시연 데이터)
docs/           엔노이아 에이전트 설정(시스템 프롬프트·시험 입력)
tests/          smoke_test.py (서버·AI 대체·한도·보안 헤더 자동 점검)
```

## 1. 실제 데이터로 데이터 파일 만들기 (Colab, 1회)

월별 `국민연금 가입 사업장 내역` CSV(5개월분)를 Colab에 올린 뒤:

```bash
pip install pandas numpy scikit-learn
python tools/build_data.py 202604.csv 202605.csv 202606.csv 202607.csv 202608.csv \
       --out data/noke24.sqlite --source real
```

- 끝에 출력되는 **build_report**(사업장명 미포함)로 지역·업종 표기가 맞게 읽혔는지 확인하세요. (시군구 표기 점검, 업종 코드 → 표기 점검 줄)
- 사업장명 표시 방식은 `--name-mode`로 고릅니다. `mask`(기본, 앞 글자만 표시) / `corp`(법인은 상호 표시, 개인사업장은 가림) / `real`(모두 상호 표시). 공개 전 팀에서 정하세요.
- 위 과정을 Colab에서 한 번에 하려면 `noke24_build_data.ipynb`를 사용합니다.
- 개인 성명으로 보이는 상호는 기본 제외합니다. (`--personal-types`로 개인사업자 코드 지정 가능)
- 만들어진 `data/noke24.sqlite`를 이 폴더의 `data/`에 덮어씁니다. (원본 CSV는 저장소에 올리지 마세요)

## 2. 내 컴퓨터/Colab에서 실행

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000                      # http://localhost:8000
python tests/smoke_test.py                            # 자동 점검 (외부 접속 불필요)
```

## 3. 엔노이아 연결

1. `docs/ennoia_agent_prompt.md`대로 에이전트를 만들고 배포합니다. (도구 끔)
2. `배포 → 코드`에서 `project`, `agentId`, `version`, `apiKey`를 확인합니다.
3. `python tools/ennoia_probe.py` — 키는 화면에 안 보이게 입력받고, 응답 구조와 출력 검사 결과만 보여줍니다.
4. 서버 환경변수에 넣습니다. (아래 표)

## 4. 환경변수

| 이름 | 설명 |
|---|---|
| `ENNOIA_API_KEY` `ENNOIA_PROJECT` `ENNOIA_AGENT_ID` `ENNOIA_AGENT_VERSION` | 엔노이아 호출 값. **배포 서비스의 환경변수 화면에만** 입력 |
| `LLM_MODE` | `auto`(키 있으면 AI) / `template`(AI 끄고 항상 기본 문장) |
| `CONTACT_EMAIL` | 정정·표시 제외 요청 접수 이메일(화면 하단에 표시) |
| `AI_PER_IP_10MIN`, `AI_DAILY_CAP` | AI 호출 한도(IP당 10분, 서버 전체 하루) — 토큰 보호 |
| `DB_PATH` | 데이터 파일 경로(기본 `data/noke24.sqlite`) |

**키 보안**: 키를 코드·README·저장소·채팅·스크린샷에 넣지 마세요. `.env`는 `.gitignore`에 포함되어 있습니다. 서버는 키를 화면·응답·로그로 내보내지 않습니다(테스트로 확인).

## 5. 배포 (공개 https 주소 만들기)

GitHub 저장소에 올린 뒤(`data/noke24.sqlite` 포함, 원본 CSV·`.env` 제외) Render 등에서 연결합니다.

- **Render**: `New → Blueprint`로 `render.yaml` 사용(또는 Web Service: Build `pip install -r requirements.txt`, Start `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`). 환경변수는 대시보드에서 입력.
- **상시 접속**: 무료 플랜은 15분 무접속 시 잠들고 첫 접속에 약 1분 걸립니다. 심사 기간(11/5~11/19) 접속 불가 위험이 있으므로 **유료 상시 플랜 권장**(`render.yaml`의 `plan: starter`). 무료로 갈 경우 외부 모니터링 서비스로 `/healthz`를 5~10분마다 호출하세요.
- Docker 사용 시 `Dockerfile` 포함(`docker build -t noke24 . && docker run -p 8000:8000 --env-file .env noke24`).
- 배포 후 확인: `/healthz` 200, 화면 로드, 지역 선택→검색→상세→AI 설명→초안 생성·복사까지 한 번 직접 실행.

## 6. 제출 전 체크 (2차 구글폼)

- [ ] 공개 https 주소(localhost·저장소 주소 불가), 로그인 없이 접속
- [ ] 화면에 합성 모의 데이터 표시, 사업장명 가림 확인
- [ ] 엔노이아 AI 응답이 `AI가 생성한 문장입니다`로 표시되는지(기본 문장이면 키·한도 점검)
- [ ] 키가 저장소·화면에 없는지, `CONTACT_EMAIL` 설정
- [ ] 11/19 23:59까지 접속·핵심 기능·AI 응답 유지

## 데이터·표시 원칙

- 출처: 국민연금공단 「국민연금 가입 사업장 내역」(공공데이터포털). 기준월 상시 표기.
- 신호 = 최근 신규취득 이력 기반 참고 지표. 과거 검증은 '다음 달 신규취득 발생'을 대리 지표로 한 결과이며 채용 여부를 뜻하지 않음.
- 개인 성명으로 보이는 상호 제외, 사업장명 가림, 정정·표시 제외 요청 창구 제공.
