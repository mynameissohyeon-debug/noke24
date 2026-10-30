(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const LIMIT = 20;
const state = { meta: null, regions: [], q: null, offset: 0, total: 0, lastId: null, bizId: null };
const BASE_TITLE = document.title;

async function api(path, opts) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 45000);
  try {
    const r = await fetch(path, { ...(opts || {}), signal: ctl.signal, headers: { 'Content-Type': 'application/json' } });
    if (!r.ok) {
      let m = '';
      try { const j = await r.json(); m = typeof j.detail === 'string' ? j.detail : ''; } catch (e) { /* ignore */ }
      throw new Error(m || `요청에 실패했습니다 (${r.status})`);
    }
    return await r.json();
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('응답이 늦어지고 있습니다. 잠시 후 다시 시도해 주세요.');
    throw e;
  } finally { clearTimeout(timer); }
}

/* ---------- 공통 표시 ---------- */
function isMock() { return !(state.meta && state.meta.post_source === 'work24'); }   // 공고 유무가 합성 모의 데이터인지
function safeUrl(u) {                                                                // 고용24 도메인의 https 주소만 링크로 허용
  try { const x = new URL(u); return x.protocol === 'https:' && /(^|\.)(work24|work)\.go\.kr$/.test(x.hostname) ? x.href : ''; } catch (e) { return ''; }
}
function monthShort(ym) { const m = /^(\d{4})-(\d{2})$/.exec(ym || ''); return m ? `${parseInt(m[2], 10)}월` : (ym || ''); }
function pct(x) { return `${Math.round(x * 100)}%`; }

function renderChrome() {
  const m = state.meta;
  const chip = $('#chip-month');
  if (m.base_month) { chip.textContent = `기준월 ${m.base_month}`; chip.hidden = false; }
  $('#f-month').textContent = m.base_month ? `${m.base_month} 기준` : '기준월';
  const per = $('#lim-period');                         // 집계 기간 안내는 데이터 파일(meta)의 월 목록을 따라간다
  if (per && Array.isArray(m.months) && m.months.length >= 2) {
    const n = m.months.length, f = m.months[0], l = m.months[n - 1];
    const ymk = (s) => { const x = /^(\d{4})-(\d{2})$/.exec(s || ''); return x ? { y: x[1], m: parseInt(x[2], 10) } : null; };
    const a = ymk(f), b = ymk(l);
    const span = (a && b) ? (a.y === b.y ? `${a.y}년 ${a.m}~${b.m}월` : `${a.y}년 ${a.m}월~${b.y}년 ${b.m}월`) : `${f}~${l}`;
    per.textContent = `확보한 월별 자료(${span}, ${n}개월) 가운데 최근 ${m.window_months || 3}개월 신규취득 이력으로 신호를 계산하고, 월별 그래프에는 ${n}개월을 모두 보여 줍니다.`;
  }
  const list = $('#banner-list');
  list.textContent = '';
  const items = [];
  if (m.source === 'synthetic') items.push('이 화면은 합성 시연 데이터입니다. 표시된 사업장은 실제 사업장이 아닙니다.');
  if (m.name_mode === 'corp') items.push('법인 사업장은 공개된 상호로, 개인 사업장은 일부 가림 처리하여 표시합니다.');
  else if (m.mask_names) items.push('사업장명은 일부 가림 처리되어 표시됩니다.');
  if (isMock()) items.push('고용24 공고 유무는 합성 모의 데이터이며, 실제 해당 사업장의 공고 여부와 무관합니다.');
  else items.push(`고용24 공고 유무는 ${m.post_asof || '수집 시점'} 수집한 고용24 채용정보(OpenAPI) 기준이며, 이후 변동이나 다른 경로로 올라온 공고는 반영되지 않을 수 있습니다.`);
  const ft = $('#f-post'), pt = $('#post-tag');
  if (!isMock()) {
    if (ft) ft.textContent = `고용24 공고 유무는 한국고용정보원 고용24 OpenAPI 「채용정보」(${m.post_asof || '수집 시점'} 수집)와 상호·지역으로 맞춰 본 결과입니다.`;
    if (pt) { pt.textContent = '고용24 OpenAPI 수집본'; pt.className = 'tag real'; }
  }
  items.forEach(t => list.appendChild(el('li', null, t)));
  $('#banner').hidden = false;
  if (m.contact_email) {
    const c = $('#f-contact');
    c.textContent = '';
    const a = el('a', null, m.contact_email);
    a.href = 'mailto:' + m.contact_email + '?subject=' + encodeURIComponent('[노크24] 사업장 정보 정정·표시 제외 요청');
    c.appendChild(a);
    c.appendChild(document.createTextNode('로 접수합니다'));
  }
}

/* ---------- 조건 선택 ---------- */
function fillSido() {
  const s = $('#sido');
  state.regions.forEach(g => s.appendChild(new Option(g.sido, g.sido)));
}
function onSido() {
  const sgg = $('#sgg'), ind = $('#ind');
  sgg.textContent = '';
  ind.textContent = '';
  ind.appendChild(new Option('전체 업종', ''));
  ind.disabled = true;
  const g = state.regions.find(x => x.sido === $('#sido').value);
  if (!g) {
    sgg.appendChild(new Option('먼저 시·도를 선택하세요', ''));
    sgg.disabled = true;
    return;
  }
  sgg.appendChild(new Option('선택', ''));
  g.items.forEach(i => sgg.appendChild(new Option(`${i.name} (${i.n.toLocaleString()}곳)`, String(i.id))));
  sgg.disabled = false;
}
async function onSgg() {
  const ind = $('#ind');
  ind.textContent = '';
  ind.appendChild(new Option('전체 업종', ''));
  const id = $('#sgg').value;
  if (!id) { ind.disabled = true; return; }
  try {
    const rows = await api(`/api/industries?region_id=${encodeURIComponent(id)}`);
    rows.forEach(r => ind.appendChild(new Option(`${r.label} (${r.n.toLocaleString()}곳)`, r.code)));
    ind.disabled = false;
  } catch (e) { ind.disabled = true; }
}

/* 바로 해 보기: 사업장이 많은 지역 3곳을 한 번에 조회 (처음 보는 사람이 두 번 고르지 않아도 결과를 볼 수 있게) */
function shortSido(s) { return String(s || '').replace(/(특별자치시|특별자치도|통합특별시|특별시|광역시|도)$/, ''); }
function fillQuick() {
  const all = [];
  state.regions.forEach(g => g.items.forEach(i => all.push({ sido: g.sido, id: i.id, name: i.name, n: i.n })));
  all.sort((x, y) => y.n - x.n);
  const box = $('#quick-list');
  box.textContent = '';
  all.slice(0, 3).forEach(r => {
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

/* ---------- 검색·목록 ---------- */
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
  const sfx = isMock() ? ' (모의)' : '';
  if (state_ === 'none') return el('span', 'pill none', '고용24 공고 없음' + sfx);
  if (state_ === 'has') return el('span', 'pill has', '고용24 공고 있음' + sfx);
  return null;
}
function cardEl(it) {
  const li = el('li');
  const a = el('a', 'item');
  a.href = `#/biz/${it.id}`;
  a.dataset.id = String(it.id);
  a.addEventListener('click', () => { state.lastId = it.id; });
  const top = el('div', 'item-top');
  top.appendChild(el('span', 'item-name', it.name));
  top.appendChild(el('span', `badge g-${it.grade}`, `신호 ${it.grade}`));
  a.appendChild(top);
  a.appendChild(el('div', 'item-sub', [it.region, it.dong, it.ind_label].filter(Boolean).join(' · ')));
  const w = state.meta.window_months;
  const ev = el('div', 'item-ev');
  ev.appendChild(document.createTextNode(`최근 ${w}개월 신규취득 `));
  ev.appendChild(el('b', null, `${it.new3}명`));
  ev.appendChild(document.createTextNode(` · 신규취득 확인 ${it.persist3}/${w}개월` + (it.lost3 > 0 ? ` · 상실 ${it.lost3}명` : '') + ` · 가입자 ${it.cnt.toLocaleString()}명`));
  a.appendChild(ev);
  const badges = el('div', 'item-badges');
  const p = postPill(it.post);
  if (p) badges.appendChild(p);
  badges.appendChild(el('span', 'go', '근거·지원 문구 보기 →'));
  a.appendChild(badges);
  li.appendChild(a);
  return li;
}
async function runSearch(more) {
  const btn = $('#btn-search'), moreBtn = $('#more');
  if (!more) {
    const q = currentQuery();
    if (!q.region_id) { $('#hint').hidden = false; $('#hint').textContent = '시·도와 시·군·구를 선택해 주세요.'; return; }
    state.q = q; state.offset = 0;
    $('#cards').textContent = '';
    btn.disabled = true; btn.textContent = '찾는 중…';
  } else {
    state.offset += LIMIT; moreBtn.disabled = true; moreBtn.textContent = '불러오는 중…';
  }
  try {
    const r = await api(`/api/search?${qs(state.q, state.offset)}`);
    state.total = r.total;
    r.items.forEach(it => $('#cards').appendChild(cardEl(it)));
    $('#hint').hidden = r.total > 0 || false;
    if (r.total === 0) $('#hint').textContent = '조건에 맞는 사업장이 없습니다. 등급이나 “공고가 없는 사업장만 보기”를 바꿔 보세요.';
    $('#result-head').hidden = r.total === 0;
    $('#result-title').textContent = `총 ${r.total.toLocaleString()}곳`;
    const shown = $('#cards').children.length;
    moreBtn.hidden = shown >= r.total;
  } catch (e) {
    $('#hint').hidden = false;
    $('#hint').textContent = e.message;
    if (more) state.offset -= LIMIT;
  } finally {
    btn.disabled = false; btn.textContent = '사업장 찾기';
    moreBtn.disabled = false; moreBtn.textContent = '더 보기';
  }
}

/* ---------- 상세 ---------- */
function drawChart(values, months) {
  const box = $('#d-chart');
  box.textContent = '';
  const n = values.length;
  if (!n) return;
  const NS = 'http://www.w3.org/2000/svg';
  const W = 480, H = 150, padX = 24, top = 24, base = 112;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('aria-hidden', 'true');
  const max = Math.max(1, ...values);
  const slot = (W - padX * 2) / n, bw = Math.min(46, slot * 0.58);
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
  $('#d-chart-sum').textContent = values.map((v, i) => `${monthShort(months[i])} ${v}명`).join(', ');
}

function renderPost(d) {
  const box = $('#d-post');
  box.textContent = '';
  const pd = d.post_detail || {};
  const mock = isMock();
  const asof = pd.asof || (state.meta && state.meta.post_asof) || '';
  if (pd.state === 'none') {
    box.appendChild(el('p', null, mock
      ? '고용24 공고에서 확인되지 않았습니다. 공고 밖에서 직접 문의해 볼 수 있는 사업장입니다.'
      : `${asof ? asof + ' 수집 기준 ' : ''}고용24 채용정보에서 같은 상호·지역의 공고가 확인되지 않았습니다. 공고 밖에서 직접 문의해 볼 수 있는 사업장입니다.`));
  } else if (pd.state === 'has' && pd.item) {
    const it = pd.item;
    const c = el('div', 'postcard');
    const dl = el('dl');
    // 1차 데이터 활용 명세 연번 3·6 항목: 구인인증번호, 회사명, 채용제목, 근무지역, 등록일자, 마감일자
    [['회사명', d.name], ['채용제목', it.title], ['근무지역', it.region], ['등록일자', it.reg_date],
     ['마감일자', it.close_date], ['구인인증번호', it.wanted_no]].forEach(([k, v]) => {
      dl.appendChild(el('dt', null, k)); dl.appendChild(el('dd', null, v));
    });
    c.appendChild(dl);
    const link = !mock && safeUrl(it.url);
    if (link) {
      const a = el('a', 'btn ghost', '이 공고를 고용24에서 보기 ↗');
      a.href = link; a.target = '_blank'; a.rel = 'noopener noreferrer';
      c.appendChild(a);
    }
    if (!mock && it.n_posts > 1) c.appendChild(el('p', 'muted small', `이 사업장의 공고 ${it.n_posts}건 중 가장 최근 등록 1건을 보여 줍니다.`));
    box.appendChild(c);
  } else {
    box.appendChild(el('p', null, '사업장 동일성이 불확실해 공고 유무를 표시하지 않습니다.'));
  }
  box.appendChild(el('p', 'muted small', mock
    ? '※ 시연 버전의 공고 정보는 고용24 채용정보 구조를 참고한 합성 모의 데이터이며, 실제 해당 사업장의 공고가 아닙니다.'
    : '※ 상호·지역(사업자번호 앞 6자리가 있으면 함께)이 같은 공고만 같은 사업장으로 보며, 불확실하면 표시하지 않습니다. 수집 이후 등록·마감된 공고는 반영되지 않을 수 있으니 고용24에서 확인해 주세요.'));
}

function resetAi() {
  ['#d-explain', '#d-draft'].forEach(s => { $(s).hidden = true; });
  $('#d-explain-text').textContent = ''; $('#d-draft-text').value = ''; $('#d-draft-text').style.height = ''; $('#copy-msg').textContent = '';
  $('#job').value = ''; $('#intro').value = '';
  const c0 = document.querySelector('input[name="career"][value=""]'); if (c0) c0.checked = true;
  $('#d-explain').removeAttribute('aria-busy');
  $('#btn-explain').disabled = false; $('#btn-explain').textContent = 'AI 설명 보기';
  $('#btn-draft').disabled = false; $('#btn-draft').textContent = '초안 만들기';
}
/* 1차 데이터 활용 명세 연번 5(합성 구직자 프로필): 희망업종·희망지역(시군구)·경력구분 */
function wantInd() {
  const s = $('#ind'), o = s && s.selectedOptions && s.selectedOptions[0];
  return (o && o.value) ? o.text.replace(/\s*\([\d,]+곳\)\s*$/, '') : '';
}
function careerValue() {
  const r = document.querySelector('input[name="career"]:checked');
  return r ? r.value : '';
}
function renderProfile(d) {
  $('#profile-region').textContent = d.region || '-';
  $('#profile-ind').textContent = wantInd() || '전체 업종';
}
function srcLabel(s, withNumbers = true) {
  if (s === 'ai') return withNumbers ? 'AI가 생성한 문장입니다 (참고용, 수치는 위 표시와 같습니다).' : 'AI가 생성한 문장입니다 (참고용).';
  if (s === 'limited') return '요청이 많아 기본 문장으로 안내합니다.';
  return '기본 문장으로 안내합니다.';
}

async function showDetail(id) {
  $('#view-search').hidden = true; $('#view-detail').hidden = false;
  window.scrollTo(0, 0);
  state.bizId = id;
  resetAi();
  const nm = $('#d-name');
  nm.textContent = '불러오는 중…';
  try {
    const d = await api(`/api/biz/${id}`);
    if (state.bizId !== id) return;
    nm.textContent = d.name;
    document.title = `${d.name} · 노크24`;
    const g = $('#d-grade');
    g.className = `badge g-${d.grade}`; g.textContent = `신호 ${d.grade}`;
    $('#d-meta').textContent = [d.region, d.dong, d.ind_label].filter(Boolean).join(' · ') + ` · 규모 ${d.size_band}`;
    renderProfile(d);
    const w = d.window_months;
    const stats = $('#d-stats'); stats.textContent = '';
    const sm = d.series_months || [];
    const total = (d.series || []).reduce((a, b) => a + b, 0);
    const net = (d.net3 != null) ? d.net3 : (d.new3 - (d.lost3 || 0));
    const ratio = d.cnt > 0 ? (d.new3 / d.cnt * 100) : 0;
    const tiles = [
      [`최근 ${w}개월 신규취득`, `${d.new3}`, '명'],
      ['신규취득이 확인된 달', `${d.persist3}/${w}`, '개월'],
      [`최근 ${w}개월 상실`, `${d.lost3 || 0}`, '명'],
      ['전국 신호 순위', `상위 ${Math.max(1, Math.ceil(d.top_pct))}`, '%'],
      [`순증감 (신규취득−상실)`, `${net > 0 ? '+' : (net < 0 ? '−' : '')}${Math.abs(net).toLocaleString()}`, '명'],
      ['신규 비율 (신규취득÷가입자)', ratio >= 10 ? ratio.toFixed(0) : ratio.toFixed(1), '%'],
    ];
    if (sm.length >= 2) tiles.push([`${monthShort(sm[0])}~${monthShort(sm[sm.length - 1])} 신규취득 합 (${sm.length}개월)`, `${total.toLocaleString()}`, '명']);
    tiles.push(['현재 가입자수', `${d.cnt.toLocaleString()}`, '명']);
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
      let t = `최근 ${w}개월 동안 신규취득은 없었지만 가입자가 ${d.lost3}명 줄었습니다(상실). ` +
        `이 사업장의 '${d.grade}' 등급은 신규취득이 아니라 가입자 감소(상실) 이력과 규모·업종 등을 함께 본 점수입니다.`;
      if (zh && zh.n >= 100 && zh.hit != null) t += ` 과거 검증에서 신규취득은 없고 상실이 있던 같은 등급 사업장의 ${pct(zh.hit)}에서 다음 달 신규취득이 확인되었습니다.`;
      zero.textContent = t; zero.hidden = false;
    } else { zero.textContent = ''; zero.hidden = true; }
    const hit = $('#d-hit'); const gh = state.meta.grade_hit;
    if (gh && gh[d.grade] != null) {
      hit.hidden = false;
      hit.textContent = `과거 검증: 같은 '${d.grade}' 등급이었던 사업장의 ${pct(gh[d.grade])}에서 다음 달 신규취득이 확인되었습니다 (전체 평균 ${pct(gh.base)}). ` +
        '신규취득 발생을 대리 지표로 본 결과이며, 채용 여부를 뜻하지 않습니다.';
    } else hit.hidden = true;
    renderPost(d);
    nm.focus({ preventScroll: true });
  } catch (e) {
    nm.textContent = '사업장 정보를 불러오지 못했습니다';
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
function route() {
  const m = /^#\/biz\/(\d+)$/.exec(location.hash);
  if (m) showDetail(parseInt(m[1], 10)); else showSearch();
}

/* ---------- AI 설명·지원 문구 ---------- */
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
    btn.textContent = `설명을 만드는 중… ${sec}초`;
    $('#d-explain-text').textContent = sec < 20
      ? `AI가 근거를 정리하고 있습니다. 보통 5~15초 걸립니다. (${sec}초 경과)`
      : `응답이 조금 늦어지고 있습니다. 25초가 지나면 기본 문장으로 안내합니다. (${sec}초 경과)`;
  });
  try {
    const r = await api(`/api/biz/${bid}/explain`, { method: 'POST', body: '{}' });
    stop();
    if (state.bizId !== bid) return;
    box.hidden = false;
    $('#d-explain-text').textContent = r.text;
    $('#d-explain-src').textContent = srcLabel(r.source);
    btn.textContent = '다시 보기';
  } catch (e) {
    stop();
    if (state.bizId !== bid) return;
    $('#d-explain-text').textContent = e.message;
    btn.textContent = 'AI 설명 보기';
  } finally {
    stop();
    if (state.bizId === bid) { btn.disabled = false; box.removeAttribute('aria-busy'); }
  }
}
function fitDraft() {
  // 초안 글상자를 내용 길이에 맞춰 늘려 휴대폰에서도 전체가 한눈에 보이게 함
  const ta = $('#d-draft-text');
  ta.style.height = 'auto';
  ta.style.height = Math.min(ta.scrollHeight + 4, 640) + 'px';
}
async function doDraft() {
  const btn = $('#btn-draft');
  const bid = state.bizId;
  btn.disabled = true;
  const stop = waitTicker(sec => {
    if (state.bizId !== bid) { stop(); return; }
    btn.textContent = sec < 20 ? `초안을 만드는 중… ${sec}초 (보통 5~15초)` : `초안을 만드는 중… ${sec}초 (25초가 지나면 기본 문장)`;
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
    $('#d-draft-src').textContent = srcLabel(r.source, false) + ' 내용을 고쳐서 사용하세요.';
    $('#copy-msg').textContent = '';
    btn.textContent = '다시 만들기';
  } catch (e) {
    stop();
    if (state.bizId !== bid) return;
    $('#d-draft').hidden = false;
    $('#d-draft-text').value = '';
    $('#d-draft-src').textContent = e.message;
    btn.textContent = '초안 만들기';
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
  msg.textContent = ok ? '복사했습니다. 사업장 공식 채널에 직접 붙여 넣어 보내 주세요.' : '복사하지 못했습니다. 문구를 직접 선택해 복사해 주세요.';
}

/* ---------- 시작 ---------- */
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
    $('#hint').textContent = '서비스를 불러오지 못했습니다: ' + e.message;
    return;
  }
  renderChrome(); fillSido(); fillQuick();
  window.addEventListener('hashchange', route);
  route();
}
init();
})();
