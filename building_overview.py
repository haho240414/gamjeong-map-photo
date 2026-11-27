"""지적 및 건물개황도 (토지개황도 + 건물 배치) + 건물개황도(치수) 2쪽 Word.

건물 포함 건에서 쓴다(11-17 예시2동 ○○-○ 건으로 정함). 견본: 견본/건물개황도/ (타 감정평가법인 양식).
입력 JSON(jobs/<건명>/buildings.json):
  subject      물건지(쉼표로 여러 필지)
  frame        {"origin": [x, y] (EPSG:2097), "angle_deg": 건물 장변 방향(동쪽 기준, 반시계 +)}
  items        [{"label": "가", "kind": "building"|"extra", "rect": [a0, b0, a1, b1] (frame 기준 m),
                 "floor", "use", "structure", "area_given"(제시외 면적, 받은 값)}]
  lease        건물개황도 아래 '< 임대사항 >' 줄들(예: "[가]동 : 보증금 1,000만원 / 월 100만원 임대중"). ※ 비고 줄은 쓰지 않음(11-19)
  register_area  건축물대장 면적 합계(㎡, 있으면 대조), measure_note 치수 출처
치수(rect)는 건축물현황도를 필지 면적으로 축척 보정해 재고, 위치·방향은 항공사진에 맞춘다.

사용:
  python building_overview.py --job "jobs/예시2동 ○○-○/buildings.json" --out-dir .
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from land_sketch import BUILDING_FILL, BUILDING_LINE, INK, PAGE, build, dashed, hatch  # noqa: E402
from map_photo_prototype import expand_address_inputs, load_font, parse_address, subject_word_file_base_name  # noqa: E402

DIM = (60, 60, 60)


def to_world(frame: dict, a: float, b: float) -> tuple[float, float]:
    t = math.radians(frame["angle_deg"])
    ox, oy = frame["origin"]
    return ox + a * math.cos(t) - b * math.sin(t), oy + a * math.sin(t) + b * math.cos(t)


def rect_poly(frame: dict, r: list[float]) -> list[tuple[float, float]]:
    a0, b0, a1, b1 = r
    return [to_world(frame, a, b) for a, b in ((a0, b0), (a1, b0), (a1, b1), (a0, b1))]


def item_ab(it: dict) -> list[tuple[float, float]]:
    """본체 rect + 돌출부 annex(화장실 등, 11-24 예시3리 ○○-○)를 합친 외곽선(frame a·b 좌표)."""
    if not it.get("annex"):
        a0, b0, a1, b1 = it["rect"]
        return [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]
    from shapely.geometry import box
    from shapely.ops import unary_union
    u = unary_union([box(*it["rect"])] + [box(*x["rect"]) for x in it["annex"]]).simplify(0.01)
    return [tuple(p) for p in list(u.exterior.coords)[:-1]]


def item_poly(frame: dict, it: dict) -> list[tuple[float, float]]:
    return [to_world(frame, a, b) for a, b in item_ab(it)]


def dims(r: list[float]) -> tuple[float, float, float]:
    w, h = round(abs(r[2] - r[0]), 1), round(abs(r[3] - r[1]), 1)
    return w, h, round(w * h, 1)


def m(v: float) -> str:
    return f"{v:.1f}"


def text_c(d: ImageDraw.ImageDraw, xy, text, font, fill=INK):
    bb = d.textbbox((0, 0), text, font=font)
    d.text((xy[0] - (bb[2] - bb[0]) / 2 - bb[0], xy[1] - (bb[3] - bb[1]) / 2 - bb[1]), text, font=font, fill=fill)


def compass(img: Image.Image, cx: int, cy: int, angle_deg: float) -> None:
    """견본처럼 원 + 마름모 바늘. angle_deg만큼 반시계로 돌린 북쪽."""
    d = ImageDraw.Draw(img)
    R = 62
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=INK, width=3)
    t = math.radians(angle_deg)
    def rot(dx, dy):  # 화면 좌표(아래 +y)
        return cx + dx * math.cos(t) + dy * math.sin(t), cy - dx * math.sin(t) + dy * math.cos(t)
    n, s, w, e = rot(0, -R + 6), rot(0, R - 6), rot(-14, 0), rot(14, 0)
    d.polygon([n, e, (cx, cy)], fill=INK)
    d.polygon([s, w, (cx, cy)], fill=INK)
    d.line([n, w, s, e, n], fill=INK, width=2)
    f = load_font(26, True)
    nx, ny = rot(0, -R - 22)
    sx, sy = rot(0, R + 22)
    text_c(d, (nx, ny), "N", f)
    text_c(d, (sx, sy), "S", f)


def dim_line(d: ImageDraw.ImageDraw, p0, p1, off, text, font, vertical=False):
    """p0-p1 치수선. off: 바깥으로 띄울 픽셀(가로는 +아래/-위, 세로는 +오른쪽/-왼쪽)."""
    (x0, y0), (x1, y1) = p0, p1
    if not vertical:
        ly = y0 + off
        d.line([(x0, y0), (x0, ly + (8 if off > 0 else -8))], fill=DIM, width=1)
        d.line([(x1, y1), (x1, ly + (8 if off > 0 else -8))], fill=DIM, width=1)
        d.line([(x0, ly), (x1, ly)], fill=DIM, width=2)
        for x in (x0, x1):
            d.line([(x - 6, ly + 6), (x + 6, ly - 6)], fill=DIM, width=2)
        text_c(d, ((x0 + x1) / 2, ly + (18 if off > 0 else -18)), text, font, DIM)
    else:
        lx = x0 + off
        d.line([(x0, y0), (lx + (8 if off > 0 else -8), y0)], fill=DIM, width=1)
        d.line([(x1, y1), (lx + (8 if off > 0 else -8), y1)], fill=DIM, width=1)
        d.line([(lx, y0), (lx, y1)], fill=DIM, width=2)
        for y in (y0, y1):
            d.line([(lx - 6, y + 6), (lx + 6, y - 6)], fill=DIM, width=2)
        tw = d.textbbox((0, 0), text, font=font)
        lab = Image.new("RGBA", (tw[2] - tw[0] + 10, tw[3] - tw[1] + 10), (255, 255, 255, 0))
        ImageDraw.Draw(lab).text((5 - tw[0], 5 - tw[1]), text, font=font, fill=DIM)
        lab = lab.rotate(90, expand=True)
        cx = lx + (18 if off > 0 else -18)
        d._image.paste(lab, (int(cx - lab.width / 2), int((y0 + y1) / 2 - lab.height / 2)), lab)


def plan_page(job: dict, out_jpg: Path) -> list[dict]:
    """2쪽: 건물을 장변 방향으로 바로 세워 치수선과 산출면적을 쓴다(No Scale)."""
    img = Image.new("RGB", PAGE, (255, 255, 255))
    d = ImageDraw.Draw(img)
    frame = (40, 60, PAGE[0] - 40, PAGE[1] - 60)
    d.rectangle(frame, outline=INK, width=3)
    compass(img, 160, 210, -job["frame"]["angle_deg"])  # 건물 장변을 세웠으니 북쪽은 반대로 돈다
    fs = load_font(36, True)
    t = "No Scale"
    tw = d.textlength(t, font=fs)
    d.text((frame[2] - 70 - tw, 180), t, font=fs, fill=INK)
    d.line([(frame[2] - 70 - tw, 226), (frame[2] - 70, 226)], fill=INK, width=2)

    items = job["items"]
    allab = [p for i in items for p in item_ab(i)]
    A0 = min(p[0] for p in allab); A1 = max(p[0] for p in allab)
    B0 = min(p[1] for p in allab); B1 = max(p[1] for p in allab)
    area = (230, 380, PAGE[0] - 230, 1180)  # 치수선 자리를 남긴 그림 칸
    k = min((area[2] - area[0]) / (A1 - A0), (area[3] - area[1]) / (B1 - B0))
    ox = (area[0] + area[2]) / 2 - (A0 + A1) / 2 * k
    oy = (area[1] + area[3]) / 2 + (B0 + B1) / 2 * k
    P = lambda a, b: (ox + a * k, oy - b * k)  # noqa: E731

    fdim = load_font(24)
    flab = load_font(34, True)
    fex = load_font(28, True)
    rows = []
    CIRC = dict(zip("ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊ", "㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩"))
    extras = [it for it in items if it["kind"] == "extra"]
    pending = []  # 제시외 라벨은 도형을 다 그린 뒤에 쓴다(옆 칸에 가려지지 않게)
    for it in [i for i in items if i["kind"] != "extra"] + extras:  # 제시외 라벨이 건물 위에 오게
        a0, b0, a1, b1 = it["rect"]
        pts = [P(a0, b1), P(a1, b1), P(a1, b0), P(a0, b0)]
        w, h, ar = dims(it["rect"])
        c = P((a0 + a1) / 2, (b0 + b1) / 2)
        if it["kind"] == "extra":
            # 제시외: 점선 + '㉠ 용도 약 ○㎡' 한 줄(11-19). 칸보다 길면 칸 위쪽 바깥에 쓴다.
            d.polygon(pts, fill=(255, 255, 255))
            dashed(d, pts, BUILDING_LINE, width=3)
            given = it.get("area_given")
            lab = f"{CIRC.get(it['label'], it['label'])} {it.get('use', '')} 약 {given:g}㎡" if given else f"{CIRC.get(it['label'], it['label'])} {it.get('use', '')}"
            pending.append((pts, c, lab))
        else:
            # 본건: 기호만(11-19 사용자 결정) + 치수선. 돌출부(annex)는 외곽선에 합치고 치수선을 따로 단다.
            opts = [P(a, b) for a, b in item_ab(it)]
            d.polygon(opts, fill=(250, 240, 238))
            d.line(opts + [opts[0]], fill=BUILDING_LINE, width=4)
            text_c(d, c, f"[{it['label']}]", flab, BUILDING_LINE)
            dim_line(d, P(a0, b0), P(a1, b0), 44, m(w), fdim)
            side_left = (a0 + a1) / 2 < (A0 + A1) / 2
            ext_l = max([a0 - x["rect"][0] for x in it.get("annex", [])] + [0]) * k  # 그 쪽으로 튀어나온 만큼 치수선을 더 띄운다
            ext_r = max([x["rect"][2] - a1 for x in it.get("annex", [])] + [0]) * k
            if side_left:
                dim_line(d, P(a0, b1), P(a0, b0), -50 - (ext_l + 40 if ext_l else 0), m(h), fdim, vertical=True)
            else:
                dim_line(d, P(a1, b1), P(a1, b0), 50 + (ext_r + 40 if ext_r else 0), m(h), fdim, vertical=True)
            for x in it.get("annex", []):
                xa0, xb0, xa1, xb1 = x["rect"]
                xw, xh, _ = dims(x["rect"])
                if x.get("label"):  # 돌출부 구분(11-24): 빗금 + 본체와 맞닿은 벽은 가는 점선 + 이름표(지시선)
                    apts = [P(xa0, xb1), P(xa1, xb1), P(xa1, xb0), P(xa0, xb0)]
                    d.polygon(apts, fill=(255, 255, 255))
                    xs_, ys_ = [p[0] for p in apts], [p[1] for p in apts]
                    lo, hi = min(xs_), max(xs_)
                    for t_ in range(int(min(ys_)) - 60, int(max(ys_)) + 60, 7):  # 45° 빗금을 칸 안만
                        seg = [(xx, t_ + (xx - lo)) for xx in (lo, hi)]
                        y_a, y_b = seg[0][1], seg[1][1]
                        ya_c, yb_c = max(min(ys_), min(max(ys_), y_a)), max(min(ys_), min(max(ys_), y_b))
                        xa_c, xb_c = lo + (ya_c - t_), lo + (yb_c - t_)
                        if xb_c > xa_c:
                            d.line([(xa_c, ya_c), (xb_c, yb_c)], fill=BUILDING_LINE, width=1)
                    d.line(apts + [apts[0]], fill=BUILDING_LINE, width=4)
                    wall = (P(xa0, xb1), P(xa0, xb0)) if xa0 >= a1 - 0.01 else (P(xa1, xb1), P(xa1, xb0))
                    d.line(wall, fill=(250, 240, 238), width=5)
                    dashed(d, list(wall), BUILDING_LINE, width=2)
                    acx, acy = sum(xs_) / 4, sum(ys_) / 4
                    fl_ = load_font(26, True)
                    tx_, ty_ = max(xs_) + 34, P(0, b0)[1] + 50  # 이 동의 아랫변 기준
                    d.line([(acx, acy), (tx_ - 8, ty_ - 4)], fill=BUILDING_LINE, width=2)
                    d.ellipse([acx - 4, acy - 4, acx + 4, acy + 4], fill=BUILDING_LINE)
                    d.text((tx_ - 4, ty_ - 18), x["label"], font=fl_, fill=BUILDING_LINE)
                # 돌출 깊이(위) — 칸이 좁아 글자는 치수선 바깥 옆에 쓴다(벽선과 겹치지 않게)
                right = xa0 >= a1 - 0.01
                (qx0, qy), (qx1, _) = P(xa0, xb1), P(xa1, xb1)
                ly = qy - 26
                for qx in (qx0, qx1):
                    d.line([(qx, qy), (qx, ly - 8)], fill=DIM, width=1)
                    d.line([(qx - 6, ly + 6), (qx + 6, ly - 6)], fill=DIM, width=2)
                d.line([(qx0, ly), (qx1, ly)], fill=DIM, width=2)
                tw_ = d.textlength(m(xw), font=fdim)
                tx = qx1 + 12 + tw_ / 2 if right else qx0 - 12 - tw_ / 2
                text_c(d, (tx, ly - 14), m(xw), fdim, DIM)
                if right:
                    dim_line(d, P(xa1, xb1), P(xa1, xb0), 30, m(xh), fdim, vertical=True)
                else:
                    dim_line(d, P(xa0, xb1), P(xa0, xb0), -30, m(xh), fdim, vertical=True)
                ar = round(ar + xw * xh, 1)
        rows.append({"label": it["label"], "kind": it["kind"], "use": it.get("use", ""), "w": w, "h": h, "area": ar,
                     "annex": [dict(zip(("w", "h"), dims(x["rect"])[:2]), note=x.get("note", "")) for x in it.get("annex", [])],
                     "area_given": it.get("area_given")})

    for pts, c, lab in pending:
        bw = abs(pts[1][0] - pts[0][0])
        tw = d.textlength(lab, font=fex)
        bh = abs(pts[2][1] - pts[1][1])
        # 11-24 예시3리 ○○-○: 좁고 긴 칸이 그림 왼쪽 끝이면 바깥 라벨이 쪽 밖으로 잘림 → 칸 안 여러 줄 → 왼쪽 → 오른쪽 순
        parts = lab.split(" ", 1)
        stack = [parts[0]] + (parts[1].replace(" 약 ", "\n약 ").replace("(", "\n(").split("\n") if len(parts) > 1 else [])
        fits = None
        for fnt in (fex, load_font(24, True), load_font(21, True)):
            lh = fnt.size + 10
            if max(d.textlength(s, font=fnt) for s in stack) <= bw - 12 and lh * len(stack) <= bh - 12:
                fits = (fnt, lh)
                break
        if tw <= bw - 12:
            text_c(d, c, lab, fex, BUILDING_LINE)
        elif fits:
            fnt, lh = fits
            y0 = c[1] - lh * (len(stack) - 1) / 2
            for i, s in enumerate(stack):
                text_c(d, (c[0], y0 + i * lh), s, fnt, BUILDING_LINE)
        elif min(p[0] for p in pts) - 10 - tw >= frame[0] + 15:  # 칸 왼쪽 바깥
            x_right = min(p[0] for p in pts) - 10
            text_c(d, (x_right - tw / 2, c[1]), lab, fex, BUILDING_LINE)
        else:  # 칸 오른쪽 바깥
            x_left = max(p[0] for p in pts) + 10
            text_c(d, (x_left + tw / 2, c[1]), lab, fex, BUILDING_LINE)

    # 아래: 제시외 목록 + 임대사항만(설명·※ 비고 줄 없음, 11-19·11-23)
    fl = load_font(27)
    flb = load_font(28, True)
    y = 1290
    if extras:
        d.text((110, y), "< 제시외 물건 >", font=flb, fill=BUILDING_LINE); y += 44
        for it in extras:
            g = it.get("area_given")
            d.text((130, y), f"{CIRC.get(it['label'], it['label'])} {it.get('use', '')} : 약 {g:g}㎡" if g else f"{CIRC.get(it['label'], it['label'])} {it.get('use', '')} : 약 〔  〕㎡",
                   font=fl, fill=BUILDING_LINE); y += 40
        y += 10
    if job.get("lease"):
        d.text((110, y), "< 임대사항 >", font=flb, fill=INK); y += 44
        for line in job["lease"]:
            d.text((130, y), line, font=fl, fill=INK); y += 40
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_jpg, quality=94)
    return rows


def build_docx(pages: list[tuple[str, Path]], out_docx: Path) -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.5)
    sec.top_margin = sec.bottom_margin = Cm(1.2)
    for i, (heading, jpg) in enumerate(pages):
        p = doc.paragraphs[0] if i == 0 and doc.paragraphs else doc.add_paragraph()
        if i:
            p.add_run().add_break(WD_BREAK.PAGE)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(heading)
        r.font.size, r.font.bold, r.font.name = Pt(20), True, "맑은 고딕"
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
        doc.add_picture(str(jpg), width=Cm(17.5))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.save(out_docx)
    return out_docx


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True, help="buildings.json")
    ap.add_argument("--margin", type=float, default=30.0)
    ap.add_argument("--crop-neighbours", action="store_true")
    ap.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    job = json.loads(Path(a.job).read_text(encoding="utf-8"))
    addresses = expand_address_inputs(job["subject"])
    pnus = [parse_address(x).pnu for x in addresses]
    name = subject_word_file_base_name(addresses)
    parts = name.split()
    if len(parts) > 2 and parts[0].endswith(("시", "군")):
        name = " ".join(parts[1:])
    out_dir = Path(a.out_dir)
    blds = [{"label": it["label"], "kind": it["kind"], "poly": item_poly(job["frame"], it)} for it in job["items"]]
    jpg1 = out_dir / "outputs" / f"{name} 지적및건물개황도.jpg"
    jpg2 = out_dir / "outputs" / f"{name} 건물개황도.jpg"
    info = build(pnus, jpg1, margin=a.margin, crop_all=a.crop_neighbours, buildings=blds, remark="")  # ※ 비고 줄 없음(11-19)
    rows = plan_page(job, jpg2)
    # 검증: 건물이 대상 필지 안에 드는지(지적·항공사진 오차 1~2m 감안)
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from land_sketch import fetch_subject
    land = unary_union([fetch_subject(p)[1] for p in pnus])
    for b, r in zip(blds, rows):
        poly = Polygon(b["poly"])
        r["outsideSubjectM2"] = round(poly.difference(land).area, 1)
    docx = build_docx([("지 적  및  건 물 개 황 도", jpg1), ("건 물 개 황 도", jpg2)], out_dir / f"{name} 지적및건물개황도.docx")
    print(json.dumps({**info, "buildings": rows, "jpg": [str(jpg1), str(jpg2)], "docx": str(docx)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
