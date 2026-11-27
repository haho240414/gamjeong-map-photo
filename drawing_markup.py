"""건축물현황도(배치도·평면도) 사진 위에 빨간선으로 본건·부속(화장실 등)·제시외를 표시한 '도면편집' 버전(11-24 예시3리 ○○-○).

기존 지적및건물개황도(building_overview.py, 지적 기준 개략 도형)와 나란히 쓰는 두 번째 버전이다.
좌표는 원본 사진의 픽셀(rotate 적용 후 기준)로 jobs/<건명>/markup.json 에 적는다.

markup.json
  {"name": "예시3리 ○○-○", "pages": [
     {"heading": "건 축 물 현 황 도 (배 치 도)", "image": "건축물현황도_배치도.jpg", "rotate": 0,
      "crop": [x0, y0, x1, y1] | null, "compass_deg": null | 각도(건물개황도처럼 북쪽 표시),
      "shapes": [{"kind": "building"|"annex"|"extra", "poly": [[x, y], ...], "label": "[가]",
                  "label_at": [x, y] | null, "leader": true|false}]}]}
  building = 빨간 실선 + 옅은 빨강 / annex(화장실 등 부속) = 빨간 실선 + 빗금 / extra(제시외) = 빨간 점선
사용: .venv/Scripts/python.exe -X utf8 drawing_markup.py --job "jobs/예시3리 ○○-○/markup.json" --out-dir .
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from building_overview import build_docx, compass, text_c  # noqa: E402
from land_sketch import BUILDING_LINE, INK, PAGE, dashed  # noqa: E402
from map_photo_prototype import load_font  # noqa: E402

RED = BUILDING_LINE


def hatch_poly(size, poly, step=9, width=2, alpha=255):
    """poly 안쪽에만 45° 빗금(마스크로 자름)."""
    lay = Image.new("RGBA", size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    x0, x1, y0, y1 = int(min(xs)), int(max(xs)), int(min(ys)), int(max(ys))
    for t in range(x0 - (y1 - y0), x1 + 1, step):
        dl.line([(t, y1), (t + (y1 - y0), y0)], fill=RED + (alpha,), width=width)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon([tuple(p) for p in poly], fill=255)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.paste(lay, (0, 0), mask)
    return out


def mark_image(src: Path, page: dict) -> Image.Image:
    im = Image.open(src).convert("RGB")
    if page.get("rotate"):
        im = im.rotate(page["rotate"], expand=True)
    shapes = page["shapes"]
    # 반투명 채움 → 빗금 → 선 → 글자 순
    fill = Image.new("RGBA", im.size, (0, 0, 0, 0))
    df = ImageDraw.Draw(fill)
    for s in shapes:
        if s["kind"] == "building":
            df.polygon([tuple(p) for p in s["poly"]], fill=RED + (45,))
    im = Image.alpha_composite(im.convert("RGBA"), fill)
    for s in shapes:
        if s["kind"] == "annex":
            # 원본 도면의 변기·세면대 그림이 보이게 덮지 않고 옅은 빗금만(11-24)
            im = Image.alpha_composite(im, hatch_poly(im.size, s["poly"], step=8, width=1, alpha=150))
    im = im.convert("RGB")
    d = ImageDraw.Draw(im)
    lw = max(3, round(min(im.size) / 260))
    for s in shapes:
        pts = [tuple(p) for p in s["poly"]]
        if s["kind"] == "extra":
            dashed(d, pts, RED, width=lw)
        else:
            d.line(pts + [pts[0]], fill=RED, width=lw if s["kind"] == "building" else max(2, lw - 1), joint="curve")
    fsize = max(20, round(min(im.size) / 26))
    for s in shapes:
        if not s.get("label"):
            continue
        xs, ys = [p[0] for p in s["poly"]], [p[1] for p in s["poly"]]
        c = (sum(xs) / len(xs), sum(ys) / len(ys))
        at = s.get("label_at") or c
        f = load_font(fsize if s["kind"] != "annex" else round(fsize * 0.8), True)
        if s.get("leader"):  # 지시선은 칸 안 그림을 가리지 않게 이름표에 가장 가까운 모서리에서 뺀다
            c = min(s["poly"], key=lambda p: (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2)
            d.line([tuple(c), at], fill=RED, width=max(2, lw - 1))
            d.ellipse([c[0] - lw, c[1] - lw, c[0] + lw, c[1] + lw], fill=RED)
        bb = d.textbbox((0, 0), s["label"], font=f)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        d.rectangle([at[0] - w / 2 - 6, at[1] - h / 2 - 6, at[0] + w / 2 + 6, at[1] + h / 2 + 6], fill=(255, 255, 255), outline=RED, width=2)
        text_c(d, at, s["label"], f, RED)
    if page.get("crop"):
        im = im.crop(tuple(page["crop"]))
    return im


def legend(d: ImageDraw.ImageDraw, box, kinds: list[str]):
    x0, y0, x1, y1 = box
    d.rectangle(box, outline=INK, width=3)
    hw = 220
    d.rectangle([x0, y0, x0 + hw, y1], fill=(200, 200, 200), outline=INK, width=3)
    text_c(d, (x0 + hw / 2, (y0 + y1) / 2), "범    례", load_font(38, True))
    items = [("building", "본건 건물"), ("annex", "화장실(부속)"), ("extra", "제시외건물")]
    items = [it for it in items if it[0] in kinds]
    f = load_font(28)
    cw = (x1 - x0 - hw) / max(1, len(items))
    for i, (k, t) in enumerate(items):
        bx = x0 + hw + 25 + i * cw
        r = [bx, (y0 + y1) / 2 - 22, bx + 62, (y0 + y1) / 2 + 22]
        if k == "building":
            d.rectangle(r, fill=(246, 214, 214), outline=RED, width=3)
        elif k == "annex":
            d.rectangle(r, fill=(255, 255, 255), outline=RED, width=3)
            for t_ in range(int(r[0]) - 44, int(r[2]), 9):
                seg = [(max(r[0], t_), r[3] - (max(r[0], t_) - t_)), (min(r[2], t_ + 44), r[3] - (min(r[2], t_ + 44) - t_))]
                if seg[0][0] < seg[1][0]:
                    d.line(seg, fill=RED, width=2)
        else:
            dashed(d, [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])], RED, width=3)
        d.text((r[2] + 14, (y0 + y1) / 2 - 18), t, font=f, fill=INK)


def page_jpg(job_dir: Path, page: dict, out_jpg: Path) -> Path:
    img = Image.new("RGB", PAGE, (255, 255, 255))
    d = ImageDraw.Draw(img)
    frame = (40, 60, PAGE[0] - 40, PAGE[1] - 60)
    d.rectangle(frame, outline=INK, width=3)
    top = 120
    if page.get("compass_deg") is not None:
        compass(img, 160, 210, page["compass_deg"])
        top = 330
    fs = load_font(36, True)
    t = "No Scale"
    tw = d.textlength(t, font=fs)
    d.text((frame[2] - 70 - tw, 180), t, font=fs, fill=INK)
    d.line([(frame[2] - 70 - tw, 226), (frame[2] - 70, 226)], fill=INK, width=2)
    top = max(top, 260)
    marked = mark_image(job_dir / page["image"], page)
    area = (frame[0] + 30, top, frame[2] - 30, PAGE[1] - 330)
    k = min((area[2] - area[0]) / marked.width, (area[3] - area[1]) / marked.height)
    m2 = marked.resize((round(marked.width * k), round(marked.height * k)), Image.LANCZOS)
    ox = (area[0] + area[2] - m2.width) // 2
    oy = area[1] + (area[3] - area[1] - m2.height) // 2
    img.paste(m2, (ox, oy))
    d.rectangle([ox, oy, ox + m2.width, oy + m2.height], outline=(150, 150, 150), width=1)
    legend(d, (60, PAGE[1] - 260, PAGE[0] - 60, PAGE[1] - 130), sorted({s["kind"] for s in page["shapes"]}, key=["building", "annex", "extra"].index))
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_jpg, quality=94)
    return out_jpg


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    jp = Path(a.job)
    job = json.loads(jp.read_text(encoding="utf-8"))
    out = Path(a.out_dir)
    pages = []
    for i, pg in enumerate(job["pages"], 1):
        jpg = page_jpg(jp.parent, pg, out / "outputs" / f"{job['name']} 건축물현황도(도면편집)_{i}.jpg")
        pages.append((pg["heading"], jpg))
    docx = build_docx(pages, out / f"{job['name']} 건축물현황도(도면편집).docx")
    print(json.dumps({"jpg": [str(p) for _, p in pages], "docx": str(docx)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
