"""수업 원본(JSON)을 제작 전에 검사한다.

  python3 .claude/skills/education-ppt/scripts/check_lesson.py <lesson.json> [...]

검사 항목
- 스키마(필수 필드, ID 형식), 남은 TODO
- 계획(plans/<학교급>/plan.json)과의 일치: 제목·폴더·순서·파일 이름·교육과정 연결·선수 차시
- 슬라이드 ID 중복, 모든 장의 제목과 발표자 노트(말하기), 연습·확인 장의 정답 또는 예상 답
- 목표마다 설명(teach)·연습(practice)·확인(check) 장이 있는지, 학생용에도 확인 장이 남는지
- 정답이 학생에게 보이는 장에 새지 않는지(정답 장은 teacher_only)
- 교육과정 연결: 학년 항목·단원 ID가 curriculum/에 있는지, 확인되지 않은 성취기준 코드를 적지 않았는지
- 계산 가능한 정답(checks)을 분수 계산으로 다시 검산. 수학 설명형 차시는 3개 이상
- 그림과 표기의 일치: 분수 표기가 붙은 막대의 색칠 비율, 좌표 블록의 점선 기준선 위치
- 좌표 블록(blocks)이 슬라이드 안전 영역 안에 있는지
"""
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wrong_line  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "lesson.schema.json"
SAFE_RIGHT, SAFE_BOTTOM = 12.75, 6.9
ANSWER_LEAK = re.compile(r"정답\s*[:：]")


def frac(text):
    """'3/5', 대분수 '2 3/5', 자연수 '4' 를 분수로 읽는다. 음수의 빼기 기호(−)도 읽는다."""
    text = str(text).replace("−", "-")
    m = re.fullmatch(r"\s*(\d+)\s+(\d+)/(\d+)\s*", str(text))
    if m:
        return int(m.group(1)) + Fraction(int(m.group(2)), int(m.group(3)))
    if "/" not in str(text):
        return Fraction(str(text).strip())  # 자연수·소수(0.40)
    n, d = str(text).split("/")
    return Fraction(int(n), int(d))


def bar_value(b):
    if b["type"] == "grid":
        return Fraction(len(b.get("shaded", [])), b["rows"] * b["cols"])
    if "widths" in b:
        return None  # 똑같이 나누지 않은 막대는 분수가 아니다
    return Fraction(len(b.get("shaded", [])), b["parts"])


def shaded_count(spec):
    return spec if isinstance(spec, int) else len(spec or [])


def shaded_end(b):
    """왼쪽부터 이어서 색칠한 막대의 색칠 끝 x좌표. 이어지지 않으면 None."""
    shaded = sorted(b.get("shaded", []))
    if b["type"] != "bar" or not shaded or shaded != list(range(len(shaded))):
        return None
    widths = b.get("widths") or [1 / b["parts"]] * b["parts"]
    return b["x"] + b["w"] * sum(widths[: len(shaded)])


def exact(expr):
    """숫자·소수·분수와 + - × ÷ ( ) 로 된 식을 분수로 정확히 계산한다."""
    # 3/4 같은 분수(빗금 앞뒤에 빈칸 없음)는 한 덩어리로 읽어 ÷보다 먼저 계산한다: 3/4 ÷ 2/3 = (3/4) ÷ (2/3)
    expr = re.sub(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", r"(\1/\2)", expr)
    py = re.sub(r"\d+(?:\.\d+)?", lambda m: f"F('{m.group()}')", expr.replace("×", "*").replace("÷", "/").replace("−", "-"))
    return eval(py, {"__builtins__": {}}, {"F": Fraction})


RADICAL = re.compile(r"[√²³]")


def value(expr):
    """식의 값. 근호(√)·제곱(², ³)이 없으면 분수로 정확히, 있으면 실수로 계산한다.
    √12, 2√3, √(2/3), (√3)² 처럼 쓴다(계수는 근호 앞, 괄호 안 식은 √(…))."""
    expr = str(expr).replace("−", "-")
    expr = re.sub(r"(\d|\))\s*\(", r"\1×(", expr)  # 붙여 쓴 곱: 2(3) → 2×(3), (1)(2) → (1)×(2)
    if not RADICAL.search(expr):
        return exact(expr)
    py = expr.replace("×", "*").replace("÷", "/").replace("²", "**2").replace("³", "**3")
    py = re.sub(r"√(\d+(?:\.\d+)?)", r"S(\1)", py).replace("√(", "S(")
    py = re.sub(r"(\d|\))\s*S\(", r"\1*S(", py)
    py = re.sub(r"\)\s*\(", ")*(", py)
    if not re.fullmatch(r"[\d\s+\-*/().S]+", py):
        raise ValueError(expr)
    return eval(py, {"__builtins__": {}}, {"S": math.sqrt})


def same(a, b):
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return a == b
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))


def figure_count(f):
    """점 배열·십 칸·격자·막대·원 그림이 나타내는 개수(색칠·점의 수). 그림이 아니면 None."""
    kind = f.get("type")
    if kind == "array":
        return f.get("count", f["rows"] * f["cols"])
    if kind == "tenframe":
        return f["count"]
    if kind in ("grid", "pie", "bar"):
        return shaded_count(f.get("shaded"))
    if kind == "blocks10":
        return 100 * f.get("hundreds", 0) + 10 * f.get("tens", 0) + f.get("ones", 0)
    return None


def walk(node):
    """notes를 뺀 장 안의 모든 dict를 돌려준다(그림 찾기용)."""
    if isinstance(node, dict):
        yield node
        for k, v in node.items():
            if k != "notes":
                yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


def check(path):
    errors, notes = [], []
    raw = Path(path).read_text(encoding="utf-8")
    lesson = json.loads(raw)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    for e in jsonschema.Draft202012Validator(schema).iter_errors(lesson):
        errors.append(f"스키마: {'/'.join(map(str, e.path))}: {e.message[:160]}")
    if "TODO" in raw:
        errors.append("TODO가 남아 있다")
    if errors:
        return errors, notes

    # 계획과의 일치
    plan = {L["id"]: L for f in sorted((ROOT / "plans").glob("*/plan.json"))
            for L in json.loads(f.read_text(encoding="utf-8"))}
    if lesson["id"] in plan:
        P = plan[lesson["id"]]
        pairs = [("title", "title"), ("grade", "grade"), ("strand", "strand"), ("unit_folder", "folder"),
                 ("sequence", "sequence"), ("file_stem", "file_stem"), ("band", "band")]
        for mine, theirs in pairs:
            if lesson[mine] != P[theirs]:
                errors.append(f"계획과 다름: {mine}={lesson[mine]!r} (계획 {P[theirs]!r})")
        if lesson["curriculum"]["grade_items"] != [P["grade_item"]] or lesson["curriculum"]["units"] != P["units"]:
            errors.append("계획과 다름: 교육과정 연결(grade_items/units)")
        pre = [p.get("lesson") for p in lesson["prerequisites"] if p.get("lesson")]
        if sorted(pre) != sorted(P["pre"]):
            errors.append(f"계획과 다름: 선수 차시 {pre} (계획 {P['pre']})")
        if Path(path).resolve() != (ROOT / P["source"]).resolve():
            errors.append(f"원본 위치가 계획과 다르다: {P['source']}")
    elif lesson["grade"] <= "G12":
        notes.append("계획에 없는 차시다")

    slides = lesson["slides"]
    ids = [s["id"] for s in slides]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"슬라이드 ID 중복: {dup}")

    # 목표 연결
    objective_ids = {o["id"] for o in lesson["objectives"]}
    for s in slides:
        for o in s["objectives"]:
            if o not in objective_ids:
                errors.append(f"{s['id']}: 없는 목표 {o}")
    for o in sorted(objective_ids):
        roles = {s["role"] for s in slides if o in s["objectives"]}
        for need in ("teach", "practice", "check"):
            if need not in roles:
                errors.append(f"목표 {o}: '{need}' 역할의 장이 없다")
        if not any(o in s["objectives"] and s["role"] == "check" and not s.get("teacher_only") for s in slides):
            errors.append(f"목표 {o}: 학생용에 남는 확인 장이 없다")

    # 정답의 위치
    for s in slides:
        if s.get("teacher_only") and s["role"] != "feedback":
            errors.append(f"{s['id']}: 교사 전용 장은 정답·피드백(feedback) 장이어야 한다")
        if s.get("kind") == "answers" and not s.get("teacher_only"):
            errors.append(f"{s['id']}: 정답(answers) 장은 teacher_only여야 한다")
        visible = {k: v for k, v in s.items() if k != "notes"}
        if not s.get("teacher_only") and ANSWER_LEAK.search(json.dumps(visible, ensure_ascii=False)):
            errors.append(f"{s['id']}: 학생에게 보이는 장에 정답 표기가 있다")
        if s["role"] in ("practice", "check", "prior") and not (s["notes"].get("정답") or s["notes"].get("예상답")):
            errors.append(f"{s['id']}: 연습·확인 장의 노트에 정답이나 예상 답이 없다")

    # 교육과정 연결
    items = {i["id"]: i for i in json.loads((ROOT / "curriculum" / "grade_items.json").read_text(encoding="utf-8"))}
    units = {u["unit_id"]: u for u in json.loads((ROOT / "curriculum" / "units.json").read_text(encoding="utf-8"))}
    cur = lesson["curriculum"]
    for gid in cur["grade_items"]:
        if gid not in items:
            errors.append(f"교육과정: 학년 항목 {gid}가 curriculum/grade_items.json에 없다")
        elif items[gid]["grade"] != lesson["grade"] or items[gid]["strand"] != lesson["strand"]:
            errors.append(f"교육과정: {gid}의 학년·계통이 수업과 다르다")
    for uid in cur["units"]:
        if uid not in units:
            errors.append(f"교육과정: 단원 {uid}가 curriculum/units.json에 없다")
        elif lesson["grade"] not in units[uid]["grades"]:
            errors.append(f"교육과정: 단원 {uid}의 연결 학년({units[uid]['grades_text']})에 {lesson['grade_label']}이 없다")
    std = {x["code"]: x["text"] for x in json.loads((ROOT / "curriculum" / "standards_kr22.json").read_text(encoding="utf-8"))["standards"]}
    seen_codes = set()
    for st in cur.get("standards", []):
        if st["code"] not in std:
            errors.append(f"교육과정: 성취기준 {st['code']}가 curriculum/standards_kr22.json에 없다")
        elif st["text"] != std[st["code"]]:
            errors.append(f"교육과정: 성취기준 {st['code']}의 문장이 목록과 다르다")
        if st["code"] in seen_codes:
            errors.append(f"교육과정: 성취기준 {st['code']}가 두 번 있다")
        seen_codes.add(st["code"])
    if cur["standard_code"] and cur["link_status"] != "확인됨":
        errors.append("교육과정: 원문으로 확인하지 않은 성취기준 코드를 적었다")
    for p in lesson["prerequisites"]:
        if p.get("grade_item") and p["grade_item"] not in items:
            errors.append(f"선수 학습: {p['grade_item']}가 curriculum/grade_items.json에 없다")

    # 계산 가능한 정답 재검산
    checks = lesson.get("checks", [])
    if lesson["strand"] == "MAT" and lesson.get("format", "ppt") == "ppt" and len(checks) < 3:
        errors.append("수학 차시에는 계산으로 검산할 정답(checks)이 3개 이상 있어야 한다")
    by_id = {s["id"]: s for s in slides}
    for c in checks:
        where = c.get("where", "")
        try:
            if c["type"] == "equiv":
                # 식이면(연산 기호·괄호·근호) 계산하고, 아니면 분수·대분수로 읽는다
                vals = [value(v) if re.search(r"[+×÷()√²³]|\d\s*[-−]\s*\d", str(v)) else frac(v) for v in c["values"]]
                if not all(same(vals[0], v) for v in vals[1:]):
                    errors.append(f"정답 검산({where}): {' = '.join(c['values'])} 가 성립하지 않는다")
            elif c["type"] == "not_equiv":
                a, b = (frac(v) for v in c["values"])
                if a == b:
                    errors.append(f"정답 검산({where}): {c['values'][0]} ≠ {c['values'][1]} 가 성립하지 않는다")
            elif c["type"] == "blank":
                expr = c["expr"].replace("□", str(c["answer"])).replace("−", "-")
                left, right = (side.strip() for side in expr.split("="))
                if not re.fullmatch(r"[\d\s+\-×÷*/().√²³]+", left + right):
                    errors.append(f"정답 검산({where}): 계산할 수 없는 식 {c['expr']}")
                elif not same(value(left), value(right)):
                    errors.append(f"정답 검산({where}): {c['expr']} 에 {c['answer']}를 넣으면 성립하지 않는다")
            elif c["type"] == "compare":
                a, b = (value(v) for v in c["values"])
                eq = same(a, b)
                ok = {"<": a < b and not eq, ">": a > b and not eq, "=": eq, "≠": not eq,
                      "<=": a < b or eq, "≤": a < b or eq, ">=": a > b or eq, "≥": a > b or eq}[c["rel"]]
                if not ok:
                    errors.append(f"정답 검산({where}): {c['values'][0]} {c['rel']} {c['values'][1]} 가 성립하지 않는다")
            elif c["type"] == "bond":
                w, (p, q) = c["whole"], c["parts"]
                if w != p + q:
                    errors.append(f"정답 검산({where}): {p}와 {q}를 모으면 {w}가 아니다")
            elif c["type"] == "count":
                counts = [figure_count(b) for b in walk(by_id[c["slide"]])]
                if c["value"] not in counts:
                    errors.append(f"그림 검사({where}): {c['slide']}에 {c['value']}개를 나타내는 그림이 없다")
            elif c["type"] == "bar":
                found = [b for b in walk(by_id[c["slide"]])
                         if b.get("type") in ("bar",) and b.get("parts") == c["parts"] and shaded_count(b.get("shaded")) == c["shaded"]]
                found += [x for b in walk(by_id[c["slide"]]) if b.get("type") == "bars" for x in b["bars"]
                          if x.get("parts") == c["parts"] and shaded_count(x.get("shaded")) == c["shaded"]]
                if not found:
                    errors.append(f"그림 검사({where}): {c['parts']}칸 중 {c['shaded']}칸 색칠한 막대가 없다")
                elif Fraction(c["shaded"], c["parts"]) != frac(c["value"]):
                    errors.append(f"그림 검사({where}): 막대가 {c['value']}이 아니다")
        except (ValueError, KeyError, SyntaxError, ZeroDivisionError, TypeError) as e:
            errors.append(f"정답 검산({where}): 식을 읽을 수 없다 ({e})")

    # 그림과 표기의 일치
    for s in slides:
        for node in walk({k: v for k, v in s.items() if k != "blocks"}):
            bars = node["bars"] if node.get("type") == "bars" else [node] if node.get("type") == "bar" else []
            for b in bars:
                if isinstance(b.get("label"), list) and "widths" not in b:
                    v = Fraction(shaded_count(b.get("shaded")), b["parts"])
                    if v != Fraction(*b["label"]):
                        errors.append(f"{s['id']}: 분수 {b['label'][0]}/{b['label'][1]} 표기와 막대의 색칠 비율 {v}이 다르다")
        blocks = s.get("blocks", [])
        figures = [b for b in blocks if b["type"] in ("bar", "grid")]
        for b in blocks:
            if b["type"] != "frac" or b.get("n") is None or b.get("d") is None:
                continue
            beside = [f for f in figures if f["x"] > b["x"] and abs(f["y"] - b["y"]) < 0.35]
            if beside:
                f = min(beside, key=lambda f: f["x"])
                v = bar_value(f)
                if v is not None and v != Fraction(b["n"], b["d"]):
                    errors.append(f"{s['id']}: 분수 {b['n']}/{b['d']} 옆 그림의 색칠 비율이 {v}이다")
        for g in (b for b in blocks if b["type"] == "vline"):
            crossed = [f for f in figures if f["type"] == "bar" and g["y1"] <= f["y"] and f["y"] + f["h"] <= g["y2"] and f["x"] < g["x"] < f["x"] + f["w"]]
            if crossed:
                end = shaded_end(min(crossed, key=lambda f: f["y"]))
                if end is not None and abs(end - g["x"]) > 0.02:
                    errors.append(f"{s['id']}: 점선 기준선(x={g['x']})이 첫 막대의 색칠 끝(x={end:.2f})과 맞지 않는다")
        for b in blocks:
            if "w" in b and "h" in b:
                if b["x"] < 0.5 or b["x"] + b["w"] > SAFE_RIGHT + 0.001 or b["y"] + b["h"] > SAFE_BOTTOM + 0.001:
                    errors.append(f"{s['id']}: {b['type']} 블록이 안전 영역을 벗어난다")

    # 노트 ‘틀리면’: 꼴, 문항 번호, 보기 이름, 오개념 ID, 돌아갈 장
    mids = {m["id"] for m in lesson.get("misconceptions", [])}
    sids = {s["id"] for s in slides}
    for s in slides:
        lines = (s.get("notes") or {}).get("틀리면", [])
        if not lines:
            continue
        n_items = wrong_line.item_count(s)
        nopt = len(s.get("options") or [])
        labels = "가나다라마바"[:nopt] + "ABCDEF"[:nopt] + "ⓐⓑⓒⓓⓔⓕ"[:nopt]
        sides = [re.split(r"[:：]|\s{2,}", (s.get(k) or {}).get("title", "")) for k in ("left", "right")]
        names = {x.strip() for side in sides for x in side if x.strip()}
        names |= {(s.get(k) or {}).get("title", "").strip() for k in ("left", "right")}
        for line in lines:
            w = wrong_line.parse(line)
            if w is None:
                errors.append(f"{s['id']}: 틀리면 줄의 꼴이 맞지 않다: {line[:60]}")
                continue
            if "n" in w and not (1 <= w["n"] <= n_items):
                errors.append(f"{s['id']}: 틀리면 ‘{line[:12]}’ — 이 장에 {w['n']}번 문항이 없다")
            for key in ("pick", "omit"):
                if key in w and w[key] not in labels and w[key] not in names:
                    errors.append(f"{s['id']}: 틀리면 ‘{w[key]}’ — 이 장의 보기·이름표가 아니다")
            if "seq" in w and not any(sorted(w["seq"]) == sorted(lab[:nopt]) for lab in ("가나다라마바", "ABCDEF", "ⓐⓑⓒⓓⓔⓕ")):
                errors.append(f"{s['id']}: 틀리면 차례 ‘{' → '.join(w['seq'])}’가 이 장의 보기({labels})를 한 번씩 쓰지 않는다")
            if "say" in w and s.get("kind") not in ("compare", "choice"):
                errors.append(f"{s['id']}: 틀리면 ‘{w['say']}라고 하면’은 견주기·고르기 장에만 쓴다")
            for m in w["misconceptions"]:
                if m not in mids:
                    errors.append(f"{s['id']}: 틀리면이 없는 오개념 {m}을 가리킨다")
            if w.get("goto") and w["goto"] not in sids:
                errors.append(f"{s['id']}: 틀리면의 돌아갈 장 {w['goto']}이 없다")

    # 정리 장 복습과 활동지 ‘다음 수업을 시작할 때’는 같은 문제·같은 답(authoring.md ‘한 벌’)
    summ = [s for s in slides if s.get("kind") == "summary" and s.get("review")]
    w_items = (lesson.get("worksheet") or {}).get("items", [])
    start = next((i for i, it in enumerate(w_items) if "다음 수업" in it.get("heading", "")), None)
    if summ and start is not None:
        flat = lambda t: re.sub(r"[\s·,.?!…~\-–—()\[\]“”‘’\"/:;]", "", str(t))
        unthousand = lambda t: re.sub(r"(?<=\d),(?=\d{3})", "", str(t))
        ws_items = w_items[start:]
        raw = " ".join(summ[-1].get("notes", {}).get("정답", []))
        parts = [p for p in re.split(r"[①②③④⑤⑥]", raw) if p.strip()] if re.search(r"[①②③]", raw) else [raw]
        # 복습 문제 수와 활동지 문항 수가 같으면 k번 답을 k번 문항의 답과만 견준다(다른 문항의 답에 우연히 있는 수로 통과하지 않게).
        paired = len(parts) == len(ws_items)
        for k, part in enumerate(parts):
            # 답의 본문만 견준다: 첫 괄호(풀이·까닭) 앞, 또는 첫 문장.
            main = re.split(r"\(|(?<=[^0-9])\.\s", part.strip())[0]
            lead = re.match(r"\s*\(([^)]*)\)\s*(.*)", part)
            if not main.strip() and lead:
                # 괄호로 시작하는 답: ‘(−1, −2). …’ 처럼 괄호가 답이면 괄호 안을, ‘(왜냐하면) …’ 처럼 말머리면 그 뒤의 첫 문장을 견준다.
                rest = lead.group(2)
                main = lead.group(1) if not rest or rest[0] in ".,;" else re.split(r"\(|(?<=[^0-9])\.\s", rest)[0]
            target = [ws_items[k]] if paired else ws_items
            ws_raw = unthousand(" ".join(str(it.get("answer", "")) for it in target))
            # 답에 든 수는 모두 활동지 답에 온전한 수로 있어야 한다(12가 112·1.2의 일부로 맞지 않게).
            nums = re.findall(r"\d+(?:\.\d+)?", unthousand(main))
            hit = all(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d]|\.\d)", ws_raw) for n in nums)
            if not re.fullmatch(r"[\d\s,.…/:+−×÷=-]+", main.strip()):  # 글이 든 답: 글도 그대로 있어야 한다
                hit = hit and flat(main) in flat(ws_raw)
            if main.strip() and not hit:
                msg = f"{summ[-1]['id']}: 복습 {k + 1}번 답 ‘{main.strip()[:30]}’이 활동지 ‘다음 수업을 시작할 때’ {f'{k + 1}번 문항 ' if paired else ''}답에 없다(한 벌이 아님)"
                errors.append(msg)

    # 중·고: 화면 이름을 옮긴 부모용 글이 화면과 맞는지(말투 변환 뒤 해요체 이름이 남지 않게)
    if lesson["grade"] >= "G07":
        noun_yo = r"(개요|동요|필요|중요|주요|수요|강요|소요|요요)\??\)?$"
        polite = lambda t: re.search(r"요\??\)?$", t) and not re.search(noun_yo, t)
        squash = lambda t: re.sub(r"[\s·,.?!…~\-–—()\[\]“”‘’\"□○:;⟦⟧/「」『』]", "", t)

        def screen(o):
            if isinstance(o, str):
                return o
            if isinstance(o, list):
                return "".join(screen(x) for x in o)
            if isinstance(o, dict):
                return "".join(screen(v) for k, v in o.items() if k not in ("notes", "purpose", "id", "kind", "section", "role", "objectives"))
            return ""
        on_screen = {s["id"]: squash(screen(s)) for s in slides}
        labels = [(f"목표 {o['id']} 증거", o.get("evidence", "")) for o in lesson["objectives"]]
        labels += [("기록표", r) for r in (lesson.get("worksheet") or {}).get("record", []) if isinstance(r, str)]
        for where, text in labels:
            found = [(m.group(1), m.group(2)) for m in re.finditer(r"([^(),]{2,40}?)\((S\d\d)[^)]*\)", text)]
            m = re.match(r"^(S\d\d)(?:[·,]\s*S\d\d)*\s+([^:]+):", text)
            if m:
                found.append((m.group(2), m.group(1)))
            for name, sid in found:
                name = name.strip(" ,·")
                if polite(name) and squash(name) not in on_screen.get(sid, ""):
                    errors.append(f"{where}: ‘{name}’({sid})이 화면 글에 없다(해요체 옛 이름?)")
        for s in slides:
            if polite(s.get("purpose", "")):
                errors.append(f"{s['id']}: purpose ‘{s['purpose']}’가 해요체다(노트·안내서에 찍힌다)")

    return errors, notes


def main(paths):
    failed = False
    for p in paths:
        errors, notes = check(p)
        status = "통과" if not errors else f"실패 {len(errors)}건"
        print(f"[{status}] {p}")
        for e in errors:
            print(f"  ✗ {e}")
        for n in notes:
            print(f"  · {n}")
        failed |= bool(errors)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
