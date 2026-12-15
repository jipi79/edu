// 글자 상자에 문장이 들어가는지 어림한다. PowerPoint가 실제로 줄을 나누는 방식(어절 단위)과
// 맑은 고딕의 글자 폭을 넉넉하게 잡아 계산한다. 넘치면 빌드가 실패하도록 해서 원고를 줄이게 한다.

const HANGUL = /[ᄀ-ᇿ㄰-㆏㈀-㋿가-힯一-鿿　-〿＀-￯①-⑳○●□■△▲◇◆★☆→←↑↓×÷≠≤≥·…]/;

function charEm(ch) {
  if (HANGUL.test(ch)) return 0.98;
  // 줄바꿈하지 않는 공백(U+00A0)은 공백 폭이지만 어절을 나누지 않는다(영어 표현을 한 줄에 묶을 때).
  if (ch === " " || ch === "\u00a0") return 0.3;
  if (ch === "%") return 1.1;
  // 빼기(U+2212)는 한글 글꼴에서 전각 폭으로 그려진다. 근호도 넓다.
  if (ch === "\u2212") return 0.96;
  if (ch === "\u221a") return 0.82;
  if (/[+=<>±]/.test(ch)) return 0.66;
  if (/[MW]/.test(ch)) return 0.92;
  if (/[mw]/.test(ch)) return 0.82;
  if (/[A-Z0-9]/.test(ch)) return 0.66;
  if (/[a-z]/.test(ch)) return 0.56;
  // 문장 부호·괄호는 한글 옆에서 LibreOffice가 앞뒤 간격을 더 넣어 그린다.
  if (/[.,?!:;()[\]"'“”‘’]/.test(ch)) return 0.6;
  return 0.42;
}

function widthIn(text, pt) {
  let em = 0;
  for (const ch of text) em += charEm(ch);
  return (em * pt) / 72;
}

// 한 줄짜리 이름표(geo 글자 등)의 폭. 본문 어림(widthIn)보다 꼼꼼하게 잰다: 한글(전각)은 굵게 1 em, 그 밖의 글자는 굵기만큼 넓게,
// 한글과 숫자·영문자가 붙어 바뀌는 자리마다(LibreOffice·PowerPoint가 넣는 한·영 사이 간격) 0.2 em, 표에 없는 기호(∞ 등)는 0.9 em.
function labelWidthIn(text, pt, bold = true) {
  let em = 0;
  let prev = null;
  for (const ch of String(text)) {
    const han = HANGUL.test(ch);
    if (han) em += bold ? 1.0 : 0.98;
    else if (ch.codePointAt(0) > 0x2000 && charEm(ch) === 0.42) em += 0.9;
    else em += charEm(ch) * (bold ? 1.06 : 1);
    // 한영 사이 간격은 한글과 숫자·영문자가 바로 붙을 때만 생긴다(문장 부호·공백 옆에서는 생기지 않는다).
    const kind = han ? "h" : /[A-Za-z0-9]/.test(ch) ? "a" : null;
    if (kind && prev && prev !== kind) em += 0.2;
    prev = kind;
  }
  return (em * pt) / 72;
}

// 수와 단위·세는 말(52 도, 3 명, 10 cm, 1 t, 0.1 M) 사이와 비(1 : 8)의 앞뒤에서는 줄을 바꾸지 않는다. 빌드가 이 공백을
// 줄바꿈 없는 공백으로 바꾸므로(슬라이드·활동지·안내서 모두 이 목록을 쓴다) 글 맞춤 계산도 같은 규칙으로 어절을 묶는다.
const UNITS = [
  // 세는 말·한글 단위
  "개국", "개월", "개", "명", "원", "도", "분", "초", "번째", "번", "권", "장", "쪽", "살", "세", "년", "월", "일", "시간", "시", "배", "점",
  "회", "층", "마리", "대", "칸", "줄", "쌍", "가지", "단계", "종", "곳", "가구", "군데", "그루", "송이", "켤레", "자루", "벌", "채", "잔",
  "병", "주", "인", "등", "위", "학년", "조각", "묶음", "상자", "봉지", "바퀴", "걸음", "글자", "문장", "문항", "모둠", "차시", "박자",
  "달러", "퍼센트", "킬로미터", "센티미터", "밀리미터", "미터", "킬로그램", "그램", "밀리리터", "리터", "제곱", "세제곱",
  // 기호 단위
  "kg", "mg", "g", "mL", "dL", "kL", "L", "km", "cm", "mm", "μm", "nm", "m", "t", "ha", "°C", "℃", "°F", "°", "%", "‰",
  "kJ", "J", "kN", "N", "mA", "A", "mV", "kV", "V", "kWh", "kW", "W", "Ω", "kPa", "hPa", "Pa", "atm", "kcal", "cal", "mol", "M", "K",
  "Hz", "kHz", "dB", "min", "ms", "s", "h", "GB", "MB", "KB", "TB",
];
const KEEP_UNIT = new RegExp(`(\\d) (?=(?:${UNITS.join("|")})(?![A-Za-z]))`, "g");
const KEEP_RATIO = /(\d) : (?=\d)/g;
function joinUnits(text) {
  return String(text).replace(KEEP_UNIT, "$1\u00a0").replace(KEEP_RATIO, "$1\u00a0:\u00a0");
}

// 어절 단위로 줄을 채운다. 한 어절이 줄보다 길면 글자 단위로 나눈다.
function countLines(text, boxW, pt) {
  let lines = 0;
  for (const para of joinUnits(text).split("\n")) {
    let cur = 0;
    let n = 1;
    for (const word of para.split(" ")) {
      const w = widthIn(word, pt);
      const sp = cur > 0 ? widthIn(" ", pt) : 0;
      if (cur + sp + w <= boxW) {
        cur += sp + w;
      } else if (w <= boxW) {
        n += 1;
        cur = w;
      } else {
        // 긴 어절: 글자 단위로 넘긴다
        for (const ch of word) {
          const cw = widthIn(ch, pt);
          if (cur + cw > boxW) { n += 1; cur = 0; }
          cur += cw;
        }
      }
    }
    lines += n;
  }
  return lines;
}

function lineH(pt) {
  return (pt * 1.22) / 72;
}

// 여러 문단(각각 크기 pt)을 상자 폭 w에 넣을 때 필요한 높이
function heightOf(paras, w, gapPt = 6) {
  let h = 0;
  paras.forEach((p, i) => {
    h += countLines(p.text, w, p.pt) * lineH(p.pt);
    if (i < paras.length - 1) h += gapPt / 72;
  });
  return h;
}

module.exports = { widthIn, labelWidthIn, countLines, lineH, heightOf, joinUnits };
