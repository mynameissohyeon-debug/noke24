# -*- coding: utf-8 -*-
"""근거 설명·지원 문구 생성 보조: 사실 구성, 기본 문장(템플릿), 프롬프트, 출력 검사.

원칙
- 수치는 시스템이 주입하고 LLM은 문장화만 수행한다.
- '채용 중', '곧 채용', '채용 확정' 같은 단정 표현은 만들지 않는다. (출력 검사에서 걸러냄)
- 지원 문구는 이용자가 직접 복사해 보낸다. 자동 발송 기능 없음.
"""
import math
import re

# 단정 표현 / 허위 연락처 가능성이 있는 출력은 버리고 기본 문장으로 대체한다.
_BANNED = re.compile(
    r"(채용\s*확정(?!이\s*아|은\s*아|을\s*의미하지|을\s*뜻하지|이\s*되지|이라고\s*볼\s*수\s*없)"
    r"|채용\s*중입니다|채용\s*중이|곧\s*채용|채용\s*예정|채용할\s*것|채용합니다|뽑(?:고|습니다|을\s*것)"
    r"|반드시|확실히|틀림없|보장|100\s*%"
    r"|이직률|퇴사율|이탈률|인력\s*유출|퇴사자)"      # 부정적 평가로 읽힐 수 있는 표현(기획안: 부정 라벨 미노출)
)
_CONTACT = re.compile(r"(https?://|www\.|@[A-Za-z0-9]|\d{2,4}-\d{3,4}-\d{4})")


def month_label(ym):
    """'2026-08' -> '2026년 8월'"""
    try:
        y, m = ym.split("-")
        return f"{int(y)}년 {int(m)}월"
    except Exception:
        return ym


def build_facts(b, meta):
    """사업장 상세 dict + 메타 -> 생성에 쓰는 사실 목록(모두 시스템이 계산한 값)."""
    months = meta.get("months") or []
    series = b.get("series") or []
    w = int(meta.get("window_months") or 3)
    recent = series[-w:] if len(series) >= w else series
    gh = meta.get("grade_hit") or {}
    return {
        "사업장명(가림 처리)": b["name"],
        "소재지": b["region"],
        "업종": b["ind_label"],
        "기준월": meta.get("base_month", ""),
        "최근 신규취득 집계 기간": f"{month_label(months[-w])}~{month_label(months[-1])}" if len(months) >= w else "",
        "최근 신규취득 합계(명)": b["new3"],
        "신규취득이 확인된 달 수": f"{w}개월 중 {b['persist3']}개월",
        "월별 신규취득(명)": {month_label(m): v for m, v in zip(b.get("series_months") or months[-len(series):], series)},
        "최근 상실(국민연금 가입 종료) 합계(명)": b.get("lost3", 0),
        "최근 순증감(신규취득-상실, 명)": b.get("net3", b["new3"] - b.get("lost3", 0)),
        "신규 비율(신규취득÷가입자수, %)": round(b["new3"] / b["cnt"] * 100, 1) if b.get("cnt") else 0,
        "현재 가입자수(명)": b["cnt"],
        "신호 등급": b["grade"],
        "전국 신호 순위": f"상위 {max(1, math.ceil(b['top_pct']))}%",
        "같은 등급의 과거 검증 결과": (f"같은 등급 사업장의 {gh[b['grade']] * 100:.0f}%에서 다음 달 신규취득이 확인되었음(전체 평균 {gh.get('base', 0) * 100:.0f}%)"
                                   if gh and b["grade"] in gh else ""),
        "신규취득 없음·상실 있음 유형의 과거 검증": _zero_hit_text(b, meta),
    }


def _zero_hit_text(b, meta):
    """신규취득은 0명인데 상실이 있는 '상·중' 사업장에 붙이는 과거 검증 문장(검증 수치가 있을 때만)."""
    if b.get("new3", 0) != 0 or b.get("lost3", 0) <= 0 or b["grade"] == "하":
        return ""
    z = (meta.get("zero_hit") or {}).get(b["grade"]) or {}
    if z.get("n", 0) >= 100 and z.get("hit") is not None:
        return f"신규취득은 없고 상실이 있던 같은 등급 사업장의 {z['hit'] * 100:.0f}%에서 다음 달 신규취득이 확인되었음"
    return ""


def _topic(word):
    """주제 조사 은/는 (마지막 글자가 받침 있는 한글이면 '은', 아니면 '는')."""
    ch = (word or "")[-1:]
    if "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28:
        return "은"
    return "는"


def template_explain(f):
    parts = []
    nm = f['사업장명(가림 처리)']
    parts.append(f"{nm}{_topic(nm)} {f['소재지']}의 {f['업종']} 사업장입니다.")
    if f["최근 신규취득 집계 기간"]:
        parts.append(f"{f['최근 신규취득 집계 기간']} 동안 국민연금 신규취득이 {f['최근 신규취득 합계(명)']}명 확인되었고, "
                     f"신규취득이 있었던 달은 {f['신규취득이 확인된 달 수']}입니다. 현재 가입자수는 {f['현재 가입자수(명)']}명입니다.")
    if f["최근 신규취득 합계(명)"] == 0 and f.get("최근 상실(국민연금 가입 종료) 합계(명)", 0) > 0 and f["신호 등급"] != "하":
        parts.append(f"같은 기간 가입자가 {f['최근 상실(국민연금 가입 종료) 합계(명)']}명 줄어(상실) 신규취득이 없는데도 점수가 높게 계산되었습니다. "
                     "신규취득 이력이 아니라 상실 이력과 규모·업종 등을 함께 본 결과입니다.")
        if f.get("신규취득 없음·상실 있음 유형의 과거 검증"):
            parts.append(f"과거 자료 검증에서는 {f['신규취득 없음·상실 있음 유형의 과거 검증']}.")
    parts.append(f"이 패턴은 전국 사업장 가운데 {f['전국 신호 순위']}에 해당하며 '{f['신호 등급']}' 등급으로 표시했습니다.")
    if f["같은 등급의 과거 검증 결과"]:
        parts.append(f"과거 자료 검증에서는 {f['같은 등급의 과거 검증 결과']}. 신규취득 발생을 대리 지표로 본 결과입니다.")
    parts.append("이는 최근 신규취득 이력에 기반한 참고용 신호이며 채용 계획이나 채용 여부를 뜻하지 않습니다. 사업장 공식 채널에서 직접 확인해 주세요.")
    return " ".join(parts)


def template_draft(f, job, intro, career="", want_ind=""):
    job = (job or "").strip() or (want_ind or "").strip() or "관련 직무"
    intro = (intro or "").strip()
    who = {"신입": "신입으로 ", "경력": "관련 경력을 살려 "}.get(career, "")
    lines = ["안녕하세요.",
             f"{f['소재지']}에서 {who}{job} 분야 일자리를 찾고 있는 구직자입니다."]
    if intro:
        lines.append(intro if intro.endswith(("다.", "요.", ".", "니다")) else intro + ".")
    lines.append("공개된 자료를 보고 문의드립니다. 혹시 지원 가능한 직무나 채용 절차가 있다면 안내해 주실 수 있을까요?")
    lines.append("바쁘신 중에 죄송합니다. 확인해 주시면 감사하겠습니다.")
    return "\n".join(lines)


def prompt_explain(f):
    import json
    return (
        "TASK=EXPLAIN\n"
        "아래 '사실'만 사용해 구직자에게 이 사업장의 채용 신호 근거를 3~4문장으로 쉽게 설명하세요.\n"
        "신호 등급에 가장 크게 기여했다고 볼 수 있는 지표 2~3개(예: 최근 신규취득 합, 신규취득이 확인된 달 수, 신규 비율, 순증감)를 골라 그 수치를 근거로 제시할 것. "
        "지표 수치는 최대 3종류만 사용하고 나머지 지표 수치는 생략할 것(신호 등급·전국 순위·과거 검증 비율은 별도로 언급해도 됨).\n"
        "규칙: 사실에 없는 내용을 만들지 말 것 / '채용 중', '곧 채용', '채용 확정' 등 단정 표현 금지 / "
        "'이직률', '퇴사율', '인력 유출' 등 부정적으로 읽힐 표현 금지(상실은 '국민연금 가입 종료'로만 표현) / "
        "최근 신규취득이 0명인데 등급이 높고 상실 합계가 있으면, 신규취득이 아니라 상실(가입자 감소) 이력 등을 종합한 점수라는 사실을 그대로 설명할 것 / "
        "마지막 문장에 '참고용 신호이며 채용 계획을 뜻하지 않으니 공식 채널에서 확인'이라는 취지를 넣을 것 / 연락처·주소·URL 금지.\n"
        "사실(JSON):\n" + json.dumps({k: v for k, v in f.items() if v not in ("", None)}, ensure_ascii=False, indent=1)
    )


def prompt_draft(f, job, intro, career="", want_ind=""):
    import json
    return (
        "TASK=DRAFT\n"
        "구직자가 사업장 공식 채널에 보낼 정중한 첫 문의 문구 초안을 4~6문장으로 작성하세요.\n"
        "규칙: 사실에 없는 경력·자격을 만들지 말 것(경력구분이 '경력'이어도 구체적 연차·회사·성과는 지어내지 말 것) / "
        "사업장이 채용 중이라고 단정하지 말 것('혹시 지원 가능한 직무가 있는지' 같은 문의 형태) / "
        "구직자 이름·연락처는 쓰지 말 것 / URL·전화번호·이메일 금지.\n"
        f"구직자 프로필(모의) — 희망지역: {f.get('소재지', '')} / 희망업종: {want_ind or '미입력'} / 경력구분: {career or '미입력'}\n"
        f"희망 직무: {job or '미입력'}\n구직자 소개: {intro or '미입력'}\n"
        "사업장 사실(JSON):\n" + json.dumps({k: f[k] for k in ("사업장명(가림 처리)", "소재지", "업종")}, ensure_ascii=False)
    )


def clean_output(text, min_len=30, max_len=900):
    """LLM 출력 검사. 통과하면 정리된 문자열, 아니면 None."""
    if not isinstance(text, str):
        return None
    t = text.strip()
    t = re.sub(r"^```[a-zA-Z]*\n?|```$", "", t).strip()
    if not (min_len <= len(t) <= max_len):
        return None
    if _BANNED.search(t) or _CONTACT.search(t):
        return None
    return t
