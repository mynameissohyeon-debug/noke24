/* ==========================================================================
   노크24 화면 동작 — app.js  (v6 · 수정하기 쉬운 구조판)

   [이 파일의 역할]
   · 서버 API(/api/…)에서 받은 데이터를 화면(index.html)에 그려 넣는다. 서버·DB는 건드리지 않는다.
   · 화면 뼈대·고정 문구는 index.html, 모양은 style.css, 동작·동적 문구는 이 파일이 맡는다.

   [목차]  Ctrl+F 로 "§번호"를 검색하면 해당 구역으로 이동합니다.
     §1  설정값 (CONFIG)      숫자·제한값 (한 번에 보이는 수, 대기시간, 그래프 크기 …)
     §2  화면 문구 (COPY)     JS가 만들어 넣는 모든 문구. 문구만 바꿀 때는 여기만 고치세요
     §3  공통 도구            $ , el , api() , 표시 보조 함수
     §4  머리·안내·꼬리       기준월 칩, 유의사항 띠, 등급 안내의 과거 검증 막대, 문의 메일
     §5  조건 선택            시·도 → 시·군·구 → 업종, 바로 해 보기
     §6  검색·목록            조회 요청, 사업장 카드, 더 보기
     §7  상세 화면            근거 수치 타일, 월별 그래프, 고용24 공고 유무
     §8  AI 설명·지원 문구    버튼, 대기 문구, 복사
     §9  시작                 이벤트 연결, 첫 데이터 불러오기

   [자주 하는 수정]
   · 화면에 보이는 문구(동적)          → §2 COPY        (고정 문구는 index.html)
   · 한 번에 보이는 사업장 수           → §1 PAGE_SIZE
   · 'AI 응답이 늦어짐' 안내 시점       → §1 AI_SLOW_SEC  (문구의 '25초'는 서버 ENNOIA_TIMEOUT 과 맞춰야 함)
   · 월별 그래프 크기·막대 굵기         → §1 CHART
   · 카드/타일에 항목 추가·삭제         → §6 cardEl / §7 showDetail 의 tiles

   [서로 맞물린 곳 — 한쪽만 고치면 깨집니다]
   · #아이디 와 .클래스 이름은 index.html·style.css 와 짝입니다. 이름을 바꾸면 3개 파일을 같이 고치세요.
   · 서버가 주는 값의 이름(post_source, grade_hit 등)은 app/main.py 의 get_meta()/brief()/detail() 과 짝입니다.
   · COPY.optCount 의 '(n곳)' 형식은 §8 wantInd() 의 정규식과 짝입니다.
   · 보안(CSP)상 외부 주소의 스크립트·글꼴·이미지는 쓸 수 없습니다(self 만 허용).
   · 외부 링크는 safeUrl() 의 허용 목록(work24.go.kr / work.go.kr, https)만 열립니다. 넓히지 마세요.

   [수정 후 확인] 저장 → 배포 후 브라우저 강력 새로고침(Ctrl+Shift+R).
   ========================================================================== */
(() => {
'use strict';

/* ==========================================================================
   §1  설정값 (CONFIG)
   ========================================================================== */
const CONFIG = {
  PAGE_SIZE: 20,          // '사업장 찾기'·'더 보기' 한 번에 가져오는 사업장 수 (서버 한도는 50)
  API_TIMEOUT_MS: 45000,  // 서버 응답을 기다리는 최대 시간(밀리초). 넘으면 COPY.errTimeout 표시
  QUICK_N: 3,             // '바로 해 보기' 버튼 개수(사업장이 많은 지역 순)
  AI_SLOW_SEC: 20,        // AI 대기 중 이 초가 지나면 '늦어지고 있습니다' 문구로 바꿈
  DRAFT_MAX_PX: 640,      // 초안 글상자가 늘어나는 최대 높이(px)
  CHART: {                // 월별 막대그래프(SVG) 치수. W×H 는 viewBox 이므로 화면 크기에 맞게 늘고 줄어듦
    W: 480, H: 150,
    padX: 24,             // 좌우 여백
    top: 24,              // 막대 윗부분 여유(막대 위 숫자 자리)
    base: 112,            // 바닥선 높이
    barMax: 46,           // 막대 최대 폭
    barRatio: 0.58,       // 칸 폭 대비 막대 폭
  },
};

/* ==========================================================================
   §2  화면 문구 (COPY) — JS가 화면에 넣는 모든 문구
       · 문자열은 그대로, (값) => `…` 형태는 숫자·이름이 들어가는 문구입니다.
       · ${…} 부분은 지우지 마세요(그 자리에 값이 들어갑니다).
       · index.html 에 직접 적힌 고정 문구(제목, 안내문, 버튼 기본 글자 등)는 거기서 고칩니다.
   ========================================================================== */
const COPY = {
  /* --- 오류·불러오기 --- */
  errTimeout: '응답이 늦어지고 있습니다. 잠시 후 다시 시도해 주세요.',
  errRequest: (status) => `요청에 실패했습니다 (${status})`,
  errInit: '서비스를 불러오지 못했습니다: ',                  // 뒤에 오류 내용이 이어 붙음
  errDetail: '사업장 정보를 불러오지 못했습니다',
  loading: '불러오는 중…',

  /* --- 상단 칩·하단 기준월 --- */
  chipMonth: (bm) => `기준월 ${bm}`,
  footMonth: (bm) => `${bm} 기준`,
  footMonthNone: '기준월',

  /* --- 하단 '데이터 범위와 한계'의 집계 기간 문장 (월 목록은 데이터 파일 meta 에서 옴) --- */
  spanOneYear: (y, a, b) => `${y}년 ${a}~${b}월`,
  spanTwoYears: (y1, a, y2, b) => `${y1}년 ${a}월~${y2}년 ${b}월`,
  period: (span, n, w) =>
    `확보한 월별 자료(${span}, ${n}개월) 가운데 최근 ${w}개월 신규취득 이력으로 신호를 계산하고, 월별 그래프에는 ${n}개월을 모두 보여 줍니다.`,

  /* --- 상단 유의사항 띠(주황) --- */
  bannerSynthetic: '이 화면은 합성 시연 데이터입니다. 표시된 사업장은 실제 사업장이 아닙니다.',
  bannerNameCorp: '법인 사업장은 공개된 상호로, 개인 사업장은 일부 가림 처리하여 표시합니다.',
  bannerNameMask: '사업장명은 일부 가림 처리되어 표시됩니다.',
  bannerPostMock: '고용24 공고 유무는 합성 모의 데이터이며, 실제 해당 사업장의 공고 여부와 무관합니다.',
  bannerPostReal: (asof) =>
    `고용24 공고 유무는 ${asof} 수집한 고용24 채용정보(OpenAPI) 기준이며, 이후 변동이나 다른 경로로 올라온 공고는 반영되지 않을 수 있습니다.`,
  asofFallback: '수집 시점',                                  // 수집 시점 값이 비어 있을 때 대신 쓰는 말

  /* --- 하단 출처 줄·문의 --- */
  footPostReal: (asof) =>
    `고용24 공고 유무는 한국고용정보원 고용24 OpenAPI 「채용정보」(${asof} 수집)와 상호·지역으로 맞춰 본 결과입니다.`,
  postTagReal: '고용24 OpenAPI 수집본',                        // 상세 화면 '고용24 공고 유무' 제목 옆 태그(실데이터일 때)
  contactSubject: '[노크24] 사업장 정보 정정·표시 제외 요청',    // 문의 메일 제목
  contactSuffix: '로 접수합니다',

  /* --- 등급 안내의 '과거 검증' 막대 --- */
  hitHead: '다음 달 신규취득 확인 ',
  hitFoot: (base) => `과거 검증 · 전체 평균 ${base}`,

  /* --- 조건 선택 --- */
  allInd: '전체 업종',
  pickSidoFirst: '먼저 시·도를 선택하세요',
  pick: '선택',
  optCount: (name, n) => `${name} (${n}곳)`,                   // 주의: §8 wantInd() 의 정규식과 짝
  needRegion: '시·도와 시·군·구를 선택해 주세요.',

  /* --- 검색·목록 --- */
  searchBtn: '사업장 찾기',
  finding: '찾는 중…',
  moreBtn: '더 보기',
  noResult: '조건에 맞는 사업장이 없습니다. 등급이나 “공고가 없는 사업장만 보기”를 바꿔 보세요.',
  resultTotal: (n) => `총 ${n}곳`,

  /* --- 사업장 카드 --- */
  mockSuffix: ' (모의)',                                       // 모의 데이터일 때 공고 알약 뒤에 붙음
  postNone: '고용24 공고 없음',
  postHas: '고용24 공고 있음',
  signal: (g) => `신호 ${g}`,                                  // 상세 화면 등급 배지에도 사용
  statNew: (w) => `최근 ${w}개월 신규취득`,
  statPersist: '신규취득 확인',
  statLost: '상실',
  statMembers: '가입자',
  unitPerson: '명',
  unitMonth: '개월',
  unitPct: '%',
  goDetail: '근거·지원 문구 보기 →',

  /* --- 상세: 근거 수치 타일 --- */
  tilePersist: '신규취득이 확인된 달',
  tileLost: (w) => `최근 ${w}개월 상실`,
  tileRank: '전국 신호 순위',
  tileRankVal: (p) => `상위 ${p}`,
  tileNet: '순증감 (신규취득−상실)',
  tileRatio: '신규 비율 (신규취득÷가입자)',
  tileSum: (a, b, n) => `${a}~${b} 신규취득 합 (${n}개월)`,
  tileMembers: '현재 가입자수',
  month: (n) => `${n}월`,                                      // 그래프 아래 월 표시
  chartSum: (m, v) => `${m} ${v}명`,                           // 그래프 대체 설명(스크린리더용)
  sizeBand: (b) => ` · 규모 ${b}`,

  /* --- 상세: 신규취득 0·상실 있음 안내 / 과거 검증 --- */
  zeroText: (w, lost, grade) =>
    `최근 ${w}개월 동안 신규취득은 없었지만 가입자가 ${lost}명 줄었습니다(상실). ` +
    `이 사업장의 '${grade}' 등급은 신규취득이 아니라 가입자 감소(상실) 이력과 규모·업종 등을 함께 본 점수입니다.`,
  zeroHit: (p) => ` 과거 검증에서 신규취득은 없고 상실이 있던 같은 등급 사업장의 ${p}에서 다음 달 신규취득이 확인되었습니다.`,
  hitText: (grade, p, base) =>
    `과거 검증: 같은 '${grade}' 등급이었던 사업장의 ${p}에서 다음 달 신규취득이 확인되었습니다 (전체 평균 ${base}). ` +
    '신규취득 발생을 대리 지표로 본 결과이며, 채용 여부를 뜻하지 않습니다.',

  /* --- 상세: 고용24 공고 유무 --- */
  postNoneMock: '고용24 공고에서 확인되지 않았습니다. 공고 밖에서 직접 문의해 볼 수 있는 사업장입니다.',
  postNoneReal: (asof) =>
    `${asof ? asof + ' 수집 기준 ' : ''}고용24 채용정보에서 같은 상호·지역의 공고가 확인되지 않았습니다. 공고 밖에서 직접 문의해 볼 수 있는 사업장입니다.`,
  postUncertain: '사업장 동일성이 불확실해 공고 유무를 표시하지 않습니다.',
  postLabels: { company: '회사명', title: '채용제목', region: '근무지역', reg: '등록일자', close: '마감일자', no: '구인인증번호' },
  postLink: '이 공고를 고용24에서 보기 ↗',
  postMany: (n) => `이 사업장의 공고 ${n}건 중 가장 최근 등록 1건을 보여 줍니다.`,
  postNoteMock: '※ 시연 버전의 공고 정보는 고용24 채용정보 구조를 참고한 합성 모의 데이터이며, 실제 해당 사업장의 공고가 아닙니다.',
  postNoteReal: '※ 상호·지역(사업자번호 앞 6자리가 있으면 함께)이 같은 공고만 같은 사업장으로 보며, 불확실하면 표시하지 않습니다. 수집 이후 등록·마감된 공고는 반영되지 않을 수 있으니 고용24에서 확인해 주세요.',

  /* --- AI 설명·지원 문구 --- */
  explainBtn: 'AI 설명 보기',
  explainAgain: '다시 보기',
  explainBusy: (sec) => `설명을 만드는 중… ${sec}초`,
  explainWait: (sec) => `AI가 근거를 정리하고 있습니다. 보통 5~15초 걸립니다. (${sec}초 경과)`,
  explainSlow: (sec) => `응답이 조금 늦어지고 있습니다. 25초가 지나면 기본 문장으로 안내합니다. (${sec}초 경과)`,  // '25초' = 서버 ENNOIA_TIMEOUT
  draftBtn: '초안 만들기',
  draftAgain: '다시 만들기',
  draftBusy: (sec) => `초안을 만드는 중… ${sec}초 (보통 5~15초)`,
  draftBusySlow: (sec) => `초안을 만드는 중… ${sec}초 (25초가 지나면 기본 문장)`,
  draftNote: ' 내용을 고쳐서 사용하세요.',
  srcAi: 'AI가 생성한 문장입니다 (참고용, 수치는 위 표시와 같습니다).',
  srcAiShort: 'AI가 생성한 문장입니다 (참고용).',
  srcLimited: '요청이 많아 기본 문장으로 안내합니다.',
  srcTemplate: '기본 문장으로 안내합니다.',
  copyOk: '복사했습니다. 사업장 공식 채널에 직접 붙여 넣어 보내 주세요.',
  copyFail: '복사하지 못했습니다. 문구를 직접 선택해 복사해 주세요.',
};

/* ==========================================================================
   §3  공통 도구
   ========================================================================== */
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const LIMIT = CONFIG.PAGE_SIZE;
const state = { meta: null, regions: [], q: null, offset: 0, total: 0, lastId: null, bizId: null };
const BASE_TITLE = document.title;

async function api(path, opts) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), CONFIG.API_TIMEOUT_MS);
  try {
    const r = await fetch(path, { ...(opts || {}), signal: ctl.signal, headers: { 'Content-Type': 'application/json' } });
    if (!r.ok) {
      let m = '';
      try { const j = await r.json(); m = typeof j.detail === 'string' ? j.detail : ''; } catch (e) { /* ignore */ }
      throw new Error(m || COPY.errRequest(r.status));
    }
    return await r.json();
  } catch (e) {
    if (e.name === 'AbortError') throw new Error(COPY.errTimeout);
    throw e;
  } finally { clearTimeout(timer); }
}

/* 표시 보조 함수 */
function isMock() { return !(state.meta && state.meta.post_source === 'work24'); }   // 공고 유무가 합성 모의 데이터인지
function safeUrl(u) {                                                                // 고용24 도메인의 https 주소만 링크로 허용 (보안: 넓히지 마세요)
  try { const x = new URL(u); return x.protocol === 'https:' && /(^|\.)(work24|work)\.go\.kr$/.test(x.hostname) ? x.href : ''; } catch (e) { return ''; }
}
function monthShort(ym) { const m = /^(\d{4})-(\d{2})$/.exec(ym || ''); return m ? COPY.month(parseInt(m[2], 10)) : (ym || ''); }
function pct(x) { return `${Math.round(x * 100)}%`; }

/* ==========================================================================
   §4  머리·안내·꼬리
   ========================================================================== */
/* 등급 안내의 '과거 검증' 막대: 데이터 파일(meta.grade_hit)의 검증 수치로 채움. 수치가 없으면 숨겨 둠 */
function renderGradeHit() {
  const gh = state.meta && state.meta.grade_hit;
  document.querySelectorAll('.gh-hit').forEach(box => {
    const g = box.dataset.g;
    if (!gh || gh[g] == null || gh.base == null) { box.hidden = true; return; }
    box.textContent = '';
    const head = el('span');
    head.appendChild(document.createTextNode(COPY.hitHead));
    head.appendChild(el('b', null, pct(gh[g])));
    box.appendChild(head);
    const bar = el('span', 'gh-bar'); bar.setAttribute('aria-hidden', 'true');
    const fill = el('i'); fill.style.width = pct(gh[g]);
    const avg = el('u'); avg.style.left = pct(gh.base);
    bar.appendChild(fill); bar.appendChild(avg);
    box.appendChild(bar);
    box.appendChild(el('span', null, COPY.hitFoot(pct(gh.base))));
    box.hidden = false;
  });
}
function renderChrome() {
  const m = state.meta;
  const chip = $('#chip-month');
  if (m.base_month) { chip.textContent = COPY.chipMonth(m.base_month); chip.hidden = false; }
  $('#f-month').textContent = m.base_month ? COPY.footMonth(m.base_month) : COPY.footMonthNone;
  const per = $('#lim-period');                         // 집계 기간 안내는 데이터 파일(meta)의 월 목록을 따라간다
  if (per && Array.isArray(m.months) && m.months.length >= 2) {
    const n = m.months.length, f = m.months[0], l = m.months[n - 1];
    const ymk = (s) => { const x = /^(\d{4})-(\d{2})$/.exec(s || ''); return x ? { y: x[1], m: parseInt(x[2], 10) } : null; };
    const a = ymk(f), b = ymk(l);
    const span = (a && b) ? (a.y === b.y ? COPY.spanOneYear(a.y, a.m, b.m) : COPY.spanTwoYears(a.y, a.m, b.y, b.m)) : `${f}~${l}`;
    per.textContent = COPY.period(span, n, m.window_months || 3);
  }
  const list = $('#banner-list');
  list.textContent = '';
  const items = [];
  const asof = m.post_asof || COPY.asofFallback;
  if (m.source === 'synthetic') items.push(COPY.bannerSynthetic);
  if (m.name_mode === 'corp') items.push(COPY.bannerNameCorp);
  else if (m.mask_names) items.push(COPY.bannerNameMask);
  if (isMock()) items.push(COPY.bannerPostMock);
  else items.push(COPY.bannerPostReal(asof));
  const ft = $('#f-post'), pt = $('#post-tag');
  if (!isMock()) {
    if (ft) ft.textContent = COPY.footPostReal(asof);
    if (pt) { pt.textContent = COPY.postTagReal; pt.className = 'tag real'; }
  }
  items.forEach(t => list.appendChild(el('li', null, t)));
  renderGradeHit();
  $('#banner').hidden = false;
  if (m.contact_email) {
    const c = $('#f-contact');
    c.textContent = '';
    const a = el('a', null, m.contact_email);
    a.href = 'mailto:' + m.contact_email + '?subject=' + encodeURIComponent(COPY.contactSubject);
    c.appendChild(a);
    c.appendChild(document.createTextNode(COPY.contactSuffix));
  }
}

/* ==========================================================================
   §5  조건 선택
   ========================================================================== */
function fillSido() {
  const s = $('#sido');
  state.regions.forEach(g => s.appendChild(new Option(g.sido, g.sido)));
}
function onSido() {
  const sgg = $('#sgg'), ind = $('#ind');
  sgg.textContent = '';
  ind.textContent = '';
  ind.appendChild(new Option(COPY.allInd, ''));
  ind.disabled = true;
  const g = state.regions.find(x => x.sido === $('#sido').value);
  if (!g) {
    sgg.appendChild(new Option(COPY.pickSidoFirst, ''));
    sgg.disabled = true;
    return;
  }
  sgg.appendChild(new Option(COPY.pick, ''));
  g.items.forEach(i => sgg.appendChild(new Option(COPY.optCount(i.name, i.n.toLocaleString()), String(i.id))));
  sgg.disabled = false;
}
async function onSgg() {
  const ind = $('#ind');
  ind.textContent = '';
  ind.appendChild(new Option(COPY.allInd, ''));
  const id = $('#sgg').value;
  if (!id) { ind.disabled = true; return; }
  try {
    const rows = await api(`/api/industries?region_id=${encodeURIComponent(id)}`);
    rows.forEach(r => ind.appendChild(new Option(COPY.optCount(r.label, r.n.toLocaleString()), r.code)));
    ind.disabled = false;
  } catch (e) { ind.disabled = true; }
}

/* 바로 해 보기: 사업장이 많은 지역 CONFIG.QUICK_N곳을 한 번에 조회 (처음 보는 사람이 두 번 고르지 않아도 결과를 볼 수 있게) */
function shortSido(s) { return String(s || '').replace(/(특별자치시|특별자치도|통합특별시|특별시|광역시|도)$/, ''); }
function fillQuick() {
  const all = [];
  state.regions.forEach(g => g.items.forEach(i => all.push({ sido: g.sido, id: i.id, name: i.name, n: i.n })));
  all.sort((x, y) => y.n - x.n);
  const box = $('#quick-list');
  box.textContent = '';
  all.slice(0, CONFIG.QUICK_N).forEach(r => {
    const b = el('button', 'chip-btn', `${shortSido(r.sido)} ${r.name}`);
    b.type = 'button';
    b.addEventListener('click', async () => {
      $('#sido').value = r.sido; onSido();
      $('#sgg').value = String(r.id);
      await onSgg();
      runSearch(false);
    });
    box.appendChild(b);
  });
  $('#quick').hidden = all.length === 0;
}

/* ==========================================================================
   §6  검색·목록
   ========================================================================== */
function currentQuery() {
  return {
    region_id: $('#sgg').value,
    ind2: $('#ind').value,
    grade: (document.querySelector('input[name=grade]:checked') || {}).value || '',
    no_post: $('#no_post').checked,
  };
}
function qs(q, offset) {
  const p = new URLSearchParams({ region_id: q.region_id, limit: String(LIMIT), offset: String(offset) });
  if (q.ind2) p.set('ind2', q.ind2);
  if (q.grade) p.set('grade', q.grade);
  if (q.no_post) p.set('no_post', 'true');
  return p.toString();
}
function postPill(state_) {
  const sfx = isMock() ? COPY.mockSuffix : '';
  if (state_ === 'none') return el('span', 'pill none', COPY.postNone + sfx);
  if (state_ === 'has') return el('span', 'pill has', COPY.postHas + sfx);
  return null;
}
/* 사업장 카드 1칸. 항목을 더하려면 아래 stat(...) 줄을 추가 (서버가 주는 값은 main.py brief() 참고) */
function cardEl(it) {
  const li = el('li');
  const a = el('a', 'item');
  a.href = `#/biz/${it.id}`;
  a.dataset.id = String(it.id);
  a.addEventListener('click', () => { state.lastId = it.id; });
  const top = el('div', 'item-top');
  top.appendChild(el('span', 'item-name', it.name));
  top.appendChild(el('span', `badge g-${it.grade}`, COPY.signal(it.grade)));
  a.appendChild(top);
  a.appendChild(el('div', 'item-sub', [it.region, it.dong, it.ind_label].filter(Boolean).join(' · ')));
  const w = state.meta.window_months;
  const ev = el('dl', 'item-stats');                       // 근거 수치: 숫자(크게) + 이름(작게)
  const stat = (k, v, u) => {
    const d = el('div');
    d.appendChild(el('dt', null, k));
    const dd = el('dd', null, v);
    if (u) dd.appendChild(el('small', null, u));
    d.appendChild(dd);
    ev.appendChild(d);
  };
  stat(COPY.statNew(w), String(it.new3), COPY.unitPerson);
  stat(COPY.statPersist, `${it.persist3}/${w}`, COPY.unitMonth);
  if (it.lost3 > 0) stat(COPY.statLost, String(it.lost3), COPY.unitPerson);
  stat(COPY.statMembers, it.cnt.toLocaleString(), COPY.unitPerson);
  a.appendChild(ev);
  const badges = el('div', 'item-badges');
  const p = postPill(it.post);
  if (p) badges.appendChild(p);
  badges.appendChild(el('span', 'go', COPY.goDetail));
  a.appendChild(badges);
  li.appendChild(a);
  return li;
}
/* 검색 후 결과 머리글(또는 안내 문구)이 화면 위쪽에 오도록 이동. 휴대폰에서 결과가 한참 아래에 있어서 추가 */
function scrollToResult(sel) {
  const t = $(sel);
  if (!t || typeof t.scrollIntoView !== 'function') return;
  const calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  t.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' });
}
/* 휴대폰에서 등급 안내가 옆으로 넘기는 형태일 때만 키보드로 포커스를 받게 함(접근성) */
function syncGuideScroll() {
  const u = document.querySelector('.gh-scale');
  if (!u) return;
  if (u.scrollWidth > u.clientWidth + 1) u.setAttribute('tabindex', '0'); else u.removeAttribute('tabindex');
}
/* 등급 안내는 첫 검색 결과가 나온 뒤 한 번만 접어서 결과가 더 빨리 보이게 함(사용자가 다시 펼치면 그대로 둠) */
let guideAutoClosed = false;
function collapseGuideOnce() {
  if (guideAutoClosed) return;
  guideAutoClosed = true;
  const g = $('#grade-help');
  if (g && g.open) g.open = false;
}
async function runSearch(more) {
  const btn = $('#btn-search'), moreBtn = $('#more');
  if (!more) {
    const q = currentQuery();
    if (!q.region_id) { $('#hint').hidden = false; $('#hint').textContent = COPY.needRegion; scrollToResult('#hint'); return; }
    state.q = q; state.offset = 0;
    $('#cards').textContent = '';
    btn.disabled = true; btn.textContent = COPY.finding;
  } else {
    state.offset += LIMIT; moreBtn.disabled = true; moreBtn.textContent = COPY.loading;
  }
  try {
    const r = await api(`/api/search?${qs(state.q, state.offset)}`);
    state.total = r.total;
    r.items.forEach(it => $('#cards').appendChild(cardEl(it)));
    $('#hint').hidden = r.total > 0 || false;
    if (r.total === 0) $('#hint').textContent = COPY.noResult;
    $('#result-head').hidden = r.total === 0;
    $('#gloss').hidden = r.total === 0;                       // 용어 풀이 한 줄
    if (!more && r.total > 0) collapseGuideOnce();
    $('#result-title').textContent = COPY.resultTotal(r.total.toLocaleString());
    const shown = $('#cards').children.length;
    moreBtn.hidden = shown >= r.total;
    if (!more) scrollToResult(r.total > 0 ? '#result-head' : '#hint');   // '더 보기'로 이어 붙일 때는 이동하지 않음
  } catch (e) {
    $('#hint').hidden = false;
    $('#hint').textContent = e.message;
    if (more) state.offset -= LIMIT;
  } finally {
    btn.disabled = false; btn.textContent = COPY.searchBtn;
    moreBtn.disabled = false; moreBtn.textContent = COPY.moreBtn;
  }
}

/* ==========================================================================
   §7  상세 화면
   ========================================================================== */
/* 월별 신규취득 막대그래프(SVG). 치수는 §1 CONFIG.CHART, 색·글자는 style.css 의 .bar .bar-val .bar-lab .axis */
function drawChart(values, months) {
  const box = $('#d-chart');
  box.textContent = '';
  const n = values.length;
  if (!n) return;
  const NS = 'http://www.w3.org/2000/svg';
  const { W, H, padX, top, base } = CONFIG.CHART;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('aria-hidden', 'true');
  const max = Math.max(1, ...values);
  const slot = (W - padX * 2) / n, bw = Math.min(CONFIG.CHART.barMax, slot * CONFIG.CHART.barRatio);
  const axis = document.createElementNS(NS, 'line');
  axis.setAttribute('x1', padX); axis.setAttribute('x2', W - padX); axis.setAttribute('y1', base); axis.setAttribute('y2', base);
  axis.setAttribute('class', 'axis');
  svg.appendChild(axis);
  values.forEach((v, i) => {
    const h = v > 0 ? Math.max(3, (v / max) * (base - top)) : 2;
    const x = padX + slot * i + (slot - bw) / 2;
    const r = document.createElementNS(NS, 'rect');
    r.setAttribute('x', x); r.setAttribute('y', base - h); r.setAttribute('width', bw); r.setAttribute('height', h);
    r.setAttribute('rx', 3); r.setAttribute('class', v > 0 ? 'bar' : 'bar zero');
    svg.appendChild(r);
    const t = document.createElementNS(NS, 'text');
    t.setAttribute('x', x + bw / 2); t.setAttribute('y', base - h - 6); t.setAttribute('class', 'bar-val');
    t.textContent = String(v);
    svg.appendChild(t);
    const l = document.createElementNS(NS, 'text');
    l.setAttribute('x', x + bw / 2); l.setAttribute('y', base + 20); l.setAttribute('class', 'bar-lab');
    l.textContent = monthShort(months[i]);
    svg.appendChild(l);
  });
  box.appendChild(svg);
  $('#d-chart-sum').textContent = values.map((v, i) => COPY.chartSum(monthShort(months[i]), v)).join(', ');
}

/* 고용24 공고 유무 카드. 모의/실데이터에 따라 문구가 달라짐(§2 COPY 의 postNone*, postNote*) */
function renderPost(d) {
  const box = $('#d-post');
  box.textContent = '';
  const pd = d.post_detail || {};
  const mock = isMock();
  const asof = pd.asof || (state.meta && state.meta.post_asof) || '';
  if (pd.state === 'none') {
    box.appendChild(el('p', null, mock ? COPY.postNoneMock : COPY.postNoneReal(asof)));
  } else if (pd.state === 'has' && pd.item) {
    const it = pd.item;
    const c = el('div', 'postcard');
    const dl = el('dl');
    // 1차 데이터 활용 명세 연번 3·6 항목: 구인인증번호, 회사명, 채용제목, 근무지역, 등록일자, 마감일자
    const L = COPY.postLabels;
    [[L.company, d.name], [L.title, it.title], [L.region, it.region], [L.reg, it.reg_date],
     [L.close, it.close_date], [L.no, it.wanted_no]].forEach(([k, v]) => {
      dl.appendChild(el('dt', null, k)); dl.appendChild(el('dd', null, v));
    });
    c.appendChild(dl);
    const link = !mock && safeUrl(it.url);
    if (link) {
      const a = el('a', 'btn ghost', COPY.postLink);
      a.href = link; a.target = '_blank'; a.rel = 'noopener noreferrer';
      c.appendChild(a);
    }
    if (!mock && it.n_posts > 1) c.appendChild(el('p', 'muted small', COPY.postMany(it.n_posts)));
    box.appendChild(c);
  } else {
    box.appendChild(el('p', null, COPY.postUncertain));
  }
  box.appendChild(el('p', 'muted small', mock ? COPY.postNoteMock : COPY.postNoteReal));
}

function renderProfile(d) {
  $('#profile-region').textContent = d.region || '-';
  $('#profile-ind').textContent = wantInd() || COPY.allInd;
}
/* 상세 화면 본체. 근거 수치 타일을 더하려면 아래 tiles 배열에 [이름, 값, 단위] 한 줄을 추가 */
async function showDetail(id) {
  $('#view-search').hidden = true; $('#view-detail').hidden = false;
  window.scrollTo(0, 0);
  state.bizId = id;
  resetAi();
  const nm = $('#d-name');
  nm.textContent = COPY.loading;
  try {
    const d = await api(`/api/biz/${id}`);
    if (state.bizId !== id) return;
    nm.textContent = d.name;
    document.title = `${d.name} · 노크24`;
    const g = $('#d-grade');
    g.className = `badge g-${d.grade}`; g.textContent = COPY.signal(d.grade);
    $('#d-meta').textContent = [d.region, d.dong, d.ind_label].filter(Boolean).join(' · ') + COPY.sizeBand(d.size_band);
    renderProfile(d);
    const w = d.window_months;
    const stats = $('#d-stats'); stats.textContent = '';
    const sm = d.series_months || [];
    const total = (d.series || []).reduce((a, b) => a + b, 0);
    const net = (d.net3 != null) ? d.net3 : (d.new3 - (d.lost3 || 0));
    const ratio = d.cnt > 0 ? (d.new3 / d.cnt * 100) : 0;
    const tiles = [
      [COPY.statNew(w), `${d.new3}`, COPY.unitPerson],
      [COPY.tilePersist, `${d.persist3}/${w}`, COPY.unitMonth],
      [COPY.tileLost(w), `${d.lost3 || 0}`, COPY.unitPerson],
      [COPY.tileRank, COPY.tileRankVal(Math.max(1, Math.ceil(d.top_pct))), COPY.unitPct],
      [COPY.tileNet, `${net > 0 ? '+' : (net < 0 ? '−' : '')}${Math.abs(net).toLocaleString()}`, COPY.unitPerson],
      [COPY.tileRatio, ratio >= 10 ? ratio.toFixed(0) : ratio.toFixed(1), COPY.unitPct],
    ];
    if (sm.length >= 2) tiles.push([COPY.tileSum(monthShort(sm[0]), monthShort(sm[sm.length - 1]), sm.length), `${total.toLocaleString()}`, COPY.unitPerson]);
    tiles.push([COPY.tileMembers, `${d.cnt.toLocaleString()}`, COPY.unitPerson]);
    tiles.forEach(([k, v, u]) => {
      const s = el('div', 'stat');
      s.appendChild(el('div', 'k', k));
      const val = el('div', 'v', v); val.appendChild(el('small', null, ` ${u}`)); s.appendChild(val);
      stats.appendChild(s);
    });
    drawChart(d.series, d.series_months);
    const zero = $('#d-zero');
    if (d.new3 === 0 && d.lost3 > 0 && d.grade !== '하') {
      const zh = state.meta.zero_hit && state.meta.zero_hit[d.grade];
      let t = COPY.zeroText(w, d.lost3, d.grade);
      if (zh && zh.n >= 100 && zh.hit != null) t += COPY.zeroHit(pct(zh.hit));
      zero.textContent = t; zero.hidden = false;
    } else { zero.textContent = ''; zero.hidden = true; }
    const hit = $('#d-hit'); const gh = state.meta.grade_hit;
    if (gh && gh[d.grade] != null) {
      hit.hidden = false;
      hit.textContent = COPY.hitText(d.grade, pct(gh[d.grade]), pct(gh.base));
    } else hit.hidden = true;
    renderPost(d);
    nm.focus({ preventScroll: true });
  } catch (e) {
    nm.textContent = COPY.errDetail;
    $('#d-meta').textContent = e.message;
  }
}
function showSearch() {
  $('#view-detail').hidden = true; $('#view-search').hidden = false;
  document.title = BASE_TITLE; state.bizId = null;
  if (state.lastId) {
    const a = document.querySelector(`a.item[data-id="${state.lastId}"]`);
    if (a) { a.focus({ preventScroll: false }); }
  }
}
/* 주소 끝(#/biz/번호)에 따라 목록 화면과 상세 화면을 전환 */
function route() {
  const m = /^#\/biz\/(\d+)$/.exec(location.hash);
  if (m) showDetail(parseInt(m[1], 10)); else showSearch();
}

/* ==========================================================================
   §8  AI 설명·지원 문구 — 보조 함수와 버튼 동작 (서버: POST /api/biz/{id}/explain, /draft)
   ========================================================================== */
function resetAi() {
  ['#d-explain', '#d-draft'].forEach(s => { $(s).hidden = true; });
  $('#d-explain-text').textContent = ''; $('#d-draft-text').value = ''; $('#d-draft-text').style.height = ''; $('#copy-msg').textContent = '';
  $('#job').value = ''; $('#intro').value = '';
  const c0 = document.querySelector('input[name="career"][value=""]'); if (c0) c0.checked = true;
  $('#d-explain').removeAttribute('aria-busy');
  $('#btn-explain').disabled = false; $('#btn-explain').textContent = COPY.explainBtn;
  $('#btn-draft').disabled = false; $('#btn-draft').textContent = COPY.draftBtn;
}
/* 1차 데이터 활용 명세 연번 5(합성 구직자 프로필): 희망업종·희망지역(시군구)·경력구분 */
function wantInd() {
  const s = $('#ind'), o = s && s.selectedOptions && s.selectedOptions[0];
  return (o && o.value) ? o.text.replace(/\s*\([\d,]+곳\)\s*$/, '') : '';      // '(n곳)' 꼬리표 제거 — COPY.optCount 와 짝
}
function careerValue() {
  const r = document.querySelector('input[name="career"]:checked');
  return r ? r.value : '';
}
function srcLabel(s, withNumbers = true) {
  if (s === 'ai') return withNumbers ? COPY.srcAi : COPY.srcAiShort;
  if (s === 'limited') return COPY.srcLimited;
  return COPY.srcTemplate;
}
/* 기다리는 동안 경과 초를 1초마다 갱신. 반환값은 중지 함수. */
function waitTicker(onTick) {
  const t0 = Date.now();
  onTick(0);
  const id = setInterval(() => onTick(Math.floor((Date.now() - t0) / 1000)), 1000);
  return () => clearInterval(id);
}
async function doExplain() {
  const btn = $('#btn-explain');
  const bid = state.bizId;
  const box = $('#d-explain'); box.hidden = false; box.setAttribute('aria-busy', 'true');
  $('#d-explain-src').textContent = '';
  btn.disabled = true;
  const stop = waitTicker(sec => {
    if (state.bizId !== bid) { stop(); return; }   // 다른 사업장으로 옮겼으면 갱신하지 않음
    btn.textContent = COPY.explainBusy(sec);
    $('#d-explain-text').textContent = sec < CONFIG.AI_SLOW_SEC ? COPY.explainWait(sec) : COPY.explainSlow(sec);
  });
  try {
    const r = await api(`/api/biz/${bid}/explain`, { method: 'POST', body: '{}' });
    stop();
    if (state.bizId !== bid) return;
    box.hidden = false;
    $('#d-explain-text').textContent = r.text;
    $('#d-explain-src').textContent = srcLabel(r.source);
    btn.textContent = COPY.explainAgain;
  } catch (e) {
    stop();
    if (state.bizId !== bid) return;
    $('#d-explain-text').textContent = e.message;
    btn.textContent = COPY.explainBtn;
  } finally {
    stop();
    if (state.bizId === bid) { btn.disabled = false; box.removeAttribute('aria-busy'); }
  }
}
function fitDraft() {
  // 초안 글상자를 내용 길이에 맞춰 늘려 휴대폰에서도 전체가 한눈에 보이게 함
  const ta = $('#d-draft-text');
  ta.style.height = 'auto';
  ta.style.height = Math.min(ta.scrollHeight + 4, CONFIG.DRAFT_MAX_PX) + 'px';
}
async function doDraft() {
  const btn = $('#btn-draft');
  const bid = state.bizId;
  btn.disabled = true;
  const stop = waitTicker(sec => {
    if (state.bizId !== bid) { stop(); return; }
    btn.textContent = sec < CONFIG.AI_SLOW_SEC ? COPY.draftBusy(sec) : COPY.draftBusySlow(sec);
  });
  try {
    const r = await api(`/api/biz/${bid}/draft`, {
      method: 'POST', body: JSON.stringify({ job: $('#job').value, intro: $('#intro').value, career: careerValue(), want_ind: wantInd() }),
    });
    stop();
    if (state.bizId !== bid) return;
    $('#d-draft').hidden = false;
    $('#d-draft-text').value = r.text;
    fitDraft();
    $('#d-draft-src').textContent = srcLabel(r.source, false) + COPY.draftNote;
    $('#copy-msg').textContent = '';
    btn.textContent = COPY.draftAgain;
  } catch (e) {
    stop();
    if (state.bizId !== bid) return;
    $('#d-draft').hidden = false;
    $('#d-draft-text').value = '';
    $('#d-draft-src').textContent = e.message;
    btn.textContent = COPY.draftBtn;
  } finally {
    stop();
    if (state.bizId === bid) btn.disabled = false;
  }
}
async function doCopy() {
  const ta = $('#d-draft-text'), msg = $('#copy-msg');
  let ok = false;
  try { await navigator.clipboard.writeText(ta.value); ok = true; }
  catch (e) { ta.select(); try { ok = document.execCommand('copy'); } catch (e2) { ok = false; } }
  msg.textContent = ok ? COPY.copyOk : COPY.copyFail;
}

/* ==========================================================================
   §9  시작 — 이벤트 연결 → 지역·메타 불러오기 → 화면 채우기
   ========================================================================== */
async function init() {
  $('#d-draft-text').addEventListener('input', fitDraft);
  $('#sido').addEventListener('change', onSido);
  $('#sgg').addEventListener('change', onSgg);
  $('#form').addEventListener('submit', ev => { ev.preventDefault(); runSearch(false); });
  $('#more').addEventListener('click', () => runSearch(true));
  $('#back').addEventListener('click', () => { location.hash = '#/'; });
  $('#btn-explain').addEventListener('click', doExplain);
  $('#btn-draft').addEventListener('click', doDraft);
  $('#btn-copy').addEventListener('click', doCopy);
  document.querySelectorAll('.chip-btn').forEach(b => b.addEventListener('click', () => {
    $('#job').value = b.dataset.job; $('#intro').value = b.dataset.intro;
    const cr = document.querySelector(`input[name="career"][value="${b.dataset.career || ''}"]`); if (cr) cr.checked = true;
  }));
  try {
    state.meta = await api('/api/meta');
    state.regions = await api('/api/regions');
  } catch (e) {
    $('#hint').textContent = COPY.errInit + e.message;
    return;
  }
  renderChrome(); fillSido(); fillQuick();
  const gh = $('#grade-help');
  if (gh) gh.addEventListener('toggle', syncGuideScroll);
  window.addEventListener('resize', syncGuideScroll);
  syncGuideScroll();
  window.addEventListener('hashchange', route);
  route();
}
init();
})();
