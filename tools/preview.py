"""수업용 PPTX를 렌더링해 한눈에 보는 미리보기(3×3 격자 JPG)를 만든다.

  python3 -I tools/preview.py <lesson.json> <출력 폴더>

  python3 -I tools/preview.py --lo-copy <원본.pptx> <사본.pptx>   # LibreOffice로 그릴 사본만 만든다(build_one.sh가 씀)

출력: <출력 폴더>/<수업 ID>-sheet-1.jpg … (장 번호가 왼쪽 위에 적힘), slide-NN.jpg(장별 원본)
LibreOffice 명령은 환경 변수 SOFFICE(기본 soffice)로 바꿀 수 있다. 미리보기는 맑은 고딕 대신 나눔고딕으로 그려진다.

LibreOffice는 숫자와 한글 사이의 줄바꿈 없는 공백(U+00A0)을 지키지 않고 그 자리에서 줄을 바꾼다
(LibreOffice 버그 136851: "3,100 / 원이에요"). PowerPoint는 지키므로 PPTX는 그대로 두고, LibreOffice로 그릴 사본에서만
그 공백을 LibreOffice가 지키는 숫자 폭 공백(U+2007)으로 바꾼다. 그래서 미리보기의 "3,100 원"은 공백이 조금 넓게 보인다.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw


NUM_NBSP_HANGUL = re.compile("(?<=[0-9])\u00a0(?=[\uac00-\ud7a3])")


def lo_copy(src, dst):
    """LibreOffice로 그릴 PPTX 사본: 숫자 뒤 줄바꿈 없는 공백 + 한글 단위(3,100 원, 5 명)를 U+2007로 바꾼다."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", item.filename):
                data = NUM_NBSP_HANGUL.sub("\u2007", data.decode("utf-8")).encode("utf-8")
            zout.writestr(item, data)


def main(lesson_path, out_dir):
    L = json.loads(Path(lesson_path).read_text(encoding="utf-8"))
    pptx = Path("dist") / L["grade_label"] / L["strand_label"] / L["unit_folder"] / f"{L['file_stem']}.pptx"
    if not pptx.exists():
        sys.exit(f"{pptx} 가 없다. 먼저 tools/build_one.sh 로 빌드한다(빌드가 실패했다면 그 오류를 고친다).")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob(f"{L['id']}-*.jpg"):
        old.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        soffice = shlex.split(os.environ.get("SOFFICE", "soffice"))
        copy = Path(tmp) / pptx.name
        lo_copy(pptx, copy)
        subprocess.run(soffice + ["--headless", "--convert-to", "pdf", "--outdir", tmp, str(copy)], check=True, capture_output=True)
        pdf = Path(tmp) / f"{L['file_stem']}.pdf"
        subprocess.run(["pdftoppm", "-jpeg", "-r", "60", str(pdf), str(out / f"{L['id']}-slide")], check=True)
    slides = sorted(out.glob(f"{L['id']}-slide-*.jpg"))
    per = 9
    for k in range(0, len(slides), per):
        ims = [Image.open(f) for f in slides[k:k + per]]
        w, h = ims[0].size
        sheet = Image.new("RGB", (w * 3 + 20, h * ((len(ims) + 2) // 3) + 10 * ((len(ims) + 2) // 3)), "white")
        for i, im in enumerate(ims):
            x, y = (i % 3) * (w + 10), (i // 3) * (h + 10)
            sheet.paste(im, (x, y))
            d = ImageDraw.Draw(sheet)
            d.rectangle([x, y, x + 34, y + 20], fill="black")
            d.text((x + 4, y + 4), f"S{k + i + 1:02d}", fill="white")
        name = out / f"{L['id']}-sheet-{k // per + 1}.jpg"
        sheet.save(name, quality=82)
        print(name)


if __name__ == "__main__":
    if sys.argv[1] == "--lo-copy":
        lo_copy(sys.argv[2], sys.argv[3])
    else:
        main(sys.argv[1], sys.argv[2])
