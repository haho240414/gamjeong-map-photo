"""토지개황도(지적 개황도) 생성.

경기부동산포털 연속지적도(EPSG:2097) 필지 경계를 받아, 평가대상토지를 분홍으로 칠하고
주변 필지는 흰 바탕 + '지번 지목' 라벨, 도로는 노랑, 하천·구거는 하늘색으로 그린다.
나침반, 'Scale : none', 하단 범례를 넣은 A4 세로 JPG와 1페이지 Word를 만든다.

사용:
  python land_sketch.py --subject-address "예시4동 ○○-○" [--note "건축허가득"] [--margin 30] --out-dir .
"""
from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from map_photo_prototype import expand_address_inputs, load_font, parse_address, subject_word_file_base_name  # noqa: E402

LAYER = "https://gris.gg.go.kr:8888/grisgis/rest/services/bdsMap_Cbnd/MapServer/5/query"
PAGE = (1240, 1754)  # A4 세로 150dpi
SUBJECT_FILL = (232, 186, 180)
SUBJECT_TEXT = (196, 30, 30)
ROAD_FILL = (246, 240, 120)
WATER_FILL = (190, 222, 240)
LINE = (40, 40, 40)
INK = (30, 30, 30)
ROAD_JIMOK = {"도"}
WATER_JIMOK = {"천", "구"}
ENCROACH_FILL = (246, 240, 120)
ENCROACH_HATCH = (150, 110, 30)
BUILDING_FILL = (244, 214, 208)
BUILDING_LINE = (190, 40, 40)


def dashed(draw: ImageDraw.ImageDraw, pts, fill, width: int = 3, dash: int = 12, gap: int = 8) -> None:
    """점선 다각형(닫힌 선)."""
    pts = list(pts) + [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        t = 0.0
        while t < L:
            t1 = min(t + dash, L)
            draw.line([(x0 + (x1 - x0) * t / L, y0 + (y1 - y0) * t / L), (x0 + (x1 - x0) * t1 / L, y0 + (y1 - y0) * t1 / L)], fill=fill, width=width)
            t = t1 + gap


def hatch(img: Image.Image, pts: list[tuple[float, float]], fill, line, step: int = 12, width: int = 2) -> None:
    """다각형을 fill로 칠하고 45° 빗금을 넣는다."""
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    layer = Image.new("RGB", img.size, fill)
    d = ImageDraw.Draw(layer)
    for k in range(-img.size[1], img.size[0], step):
        d.line([(k, img.size[1]), (k + img.size[1], 0)], fill=line, width=width)
    img.paste(layer, (0, 0), mask)


def encroach_strip(subject, roads, target_m2: float):
    """대상 필지 안, 접한 도로 쪽에서 안으로 띠 모양으로 target_m2만큼 들어온 부분(현황도로 저촉 개략)."""
    lo, hi = 0.0, 40.0
    strip = None
    for _ in range(40):
        mid = (lo + hi) / 2
        strip = subject.intersection(roads.buffer(mid, join_style=2))
        if strip.area < target_m2:
            lo = mid
        else:
            hi = mid
    return strip, hi


def query(params: dict) -> dict:
    ctx = ssl._create_unverified_context()
    url = LAYER + "?" + urllib.parse.urlencode({"f": "json", **params})
    raw = urllib.request.urlopen(url, context=ctx, timeout=40).read()
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("cp949"))


def to_polygon(geometry: dict) -> Polygon | None:
    rings = (geometry or {}).get("rings") or []
    if not rings:
        return None
    polys = [Polygon(r) for r in rings if len(r) >= 4]
    shape = unary_union([p.buffer(0) for p in polys])
    return shape if not shape.is_empty else None


def fetch_subject(pnu: str) -> tuple[dict, object]:
    data = query({"where": f"PNU='{pnu}'", "outFields": "PNU,JIBUN,JIMOK", "returnGeometry": "true"})
    feats = data.get("features") or []
    if not feats:
        raise SystemExit(f"지적도에 없는 필지입니다: {pnu}")
    return feats[0]["attributes"], to_polygon(feats[0]["geometry"])


def fetch_window(window) -> list[tuple[dict, object]]:
    xmin, ymin, xmax, ymax = window.bounds
    data = query({
        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "2097",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "PNU,JIBUN,JIMOK",
        "returnGeometry": "true",
    })
    out = []
    for f in data.get("features") or []:
        poly = to_polygon(f.get("geometry"))
        if poly is not None:
            out.append((f["attributes"], poly))
    return out


def iter_polygons(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == "Polygon":
        return [shape]
    return [g for g in getattr(shape, "geoms", []) if g.geom_type == "Polygon"]


def draw_compass(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    f = load_font(22, True)
    r = 46
    draw.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=(110, 140, 185), outline=INK, width=2)
    draw.polygon([(cx, cy - r), (cx - 10, cy), (cx, cy + r), (cx + 10, cy)], fill=INK)
    draw.polygon([(cx - r, cy), (cx, cy - 10), (cx + r, cy), (cx, cy + 10)], fill=INK)
    for (dx, dy, t) in ((0, -r - 30, "N"), (0, r + 14, "S"), (-r - 30, -12, "W"), (r + 14, -12, "E")):
        draw.text((cx + dx - 7, cy + dy), t, font=f, fill=INK)


def draw_legend(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, has_water: bool, img: Image.Image | None = None, has_encroach: bool = False,
                has_building: bool = False, has_extra: bool = False) -> None:
    draw.rectangle([x0, y0, x1, y1], outline=INK, width=3)
    head_w = 230
    draw.rectangle([x0, y0, x0 + head_w, y1], fill=(200, 200, 200), outline=INK, width=3)
    fb = load_font(34, True)
    draw.text((x0 + 50, (y0 + y1) // 2 - 20), "범    례", font=fb, fill=INK)
    f = load_font(26)
    items = [(SUBJECT_FILL, "평가대상토지"), (ROAD_FILL, "도  로")]
    if has_water:
        items.append((WATER_FILL, "하천·구거"))
    if has_encroach:
        items.append(("hatch", "현황도로 저촉"))
    if has_building:
        items.append(("bhatch", "1층"))
    if has_extra:
        items.append(("dash", "제시외건물"))
    sw, sh, gap = 90, 50, 34
    total = sum(sw + 16 + draw.textlength(t, font=f) + gap for _, t in items)
    if total > (x1 - x0 - head_w - 40):  # 항목이 많으면 견본 크기를 줄인다
        sw, gap = 64, 22
    x = x0 + head_w + 30
    cy = (y0 + y1) // 2
    for fill, label in items:
        if fill == "bhatch" and img is not None:
            hatch(img, [(x, cy - sh // 2), (x + sw, cy - sh // 2), (x + sw, cy + sh // 2), (x, cy + sh // 2)], BUILDING_FILL, BUILDING_LINE, step=10)
            draw.rectangle([x, cy - sh // 2, x + sw, cy + sh // 2], outline=BUILDING_LINE, width=3)
        elif fill == "dash":
            dashed(draw, [(x, cy - sh // 2), (x + sw, cy - sh // 2), (x + sw, cy + sh // 2), (x, cy + sh // 2)], BUILDING_LINE, width=3, dash=9, gap=6)
        elif fill == "hatch" and img is not None:
            hatch(img, [(x, cy - sh // 2), (x + sw, cy - sh // 2), (x + sw, cy + sh // 2), (x, cy + sh // 2)], ENCROACH_FILL, ENCROACH_HATCH)
            draw.rectangle([x, cy - sh // 2, x + sw, cy + sh // 2], outline=(150, 60, 60), width=2)
        else:
            draw.rectangle([x, cy - sh // 2, x + sw, cy + sh // 2], fill=fill, outline=(150, 60, 60), width=2)
        draw.text((x + sw + 16, cy - 16), label, font=f, fill=INK)
        x += sw + 16 + int(draw.textlength(label, font=f)) + gap


def fit_label(draw, text_lines, poly_px: Polygon, max_size: int, min_size: int, bold: bool):
    """다각형 안에 들어가는 가장 큰 글꼴 크기와 위치(라벨 중심)."""
    try:
        from shapely import polylabel
        anchor = polylabel(poly_px, tolerance=1.0)
    except Exception:
        anchor = poly_px.representative_point()
    for size in range(max_size, min_size - 1, -2):
        font = load_font(size, bold)
        w = max(draw.textlength(t, font=font) for t in text_lines)
        h = size * 1.25 * len(text_lines)
        rect = box(anchor.x - w / 2 - 10, anchor.y - h / 2 - 4, anchor.x + w / 2 + 10, anchor.y + h / 2 + 4)
        if poly_px.contains(rect):
            return font, (anchor.x, anchor.y), True
    return load_font(min_size, bold), (anchor.x, anchor.y), False


def build(subject_pnus: list[str], out_jpg: Path, note: str = "", margin: float = 30.0, road_encroach_m2: float = 0.0,
          current_road: list[tuple[float, float]] | None = None, current_road_width: float = 3.0,
          crop_all: bool = False, buildings: list[dict] | None = None, remark: str = "") -> dict:
    """buildings: [{'label': '가', 'kind': 'building'|'extra', 'poly': [[x, y], ...] (EPSG:2097)}]
    building = 1층 빗금(빨강), extra = 제시외 점선. remark = 도면 아래 한 줄(예: 1동 임대중)."""
    subjects = [fetch_subject(p) for p in subject_pnus]
    subject_union = unary_union([g for _, g in subjects])
    sx0, sy0, sx1, sy1 = subject_union.bounds

    # 도면 영역(페이지 픽셀)
    area = (110, 330, PAGE[0] - 110, 1450)
    aw, ah = area[2] - area[0], area[3] - area[1]

    # 1차 조회: 대상 주변 넉넉히 → 맞닿은 필지(도로 제외)만 골라 통째로 그린다(견본처럼 주변 1겹)
    probe = subject_union.buffer(margin * 3).envelope
    candidates = fetch_window(probe)
    subject_set = set(subject_pnus)
    touch = subject_union.buffer(1.0)
    neighbours = [
        (a, g) for a, g in candidates
        if a.get("PNU") not in subject_set and (a.get("JIMOK") or "").strip() not in ROAD_JIMOK and g.intersects(touch)
    ]
    # 대상보다 훨씬 큰 이웃 필지는 대상 주변(margin m)까지만 잘라 그린다 — 대상이 작아지지 않게
    limit = subject_union.buffer(margin)
    big = subject_union.area * 12
    # 면적은 작아도 길게 뻗은 필지(구거·하천 등)도 같은 방식으로 자른다
    def _diag(geom) -> float:
        x0, y0, x1, y1 = geom.bounds
        return ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    long_ = _diag(subject_union) * 3
    # crop_all: 이웃 필지가 모두 대상 주변(margin m)까지만 — 큰 이웃 때문에 대상이 작아질 때(--crop-neighbours)
    neighbours = [(a, g.intersection(limit) if (crop_all or g.area > big or _diag(g) > long_) else g) for a, g in neighbours]
    core = unary_union([subject_union] + [g for _, g in neighbours])
    nx0, ny0, nx1, ny1 = core.bounds
    pad = 4.0
    w, h = nx1 - nx0 + pad * 2, ny1 - ny0 + pad * 2
    if w / h < aw / ah:
        w = h * aw / ah
    else:
        h = w * ah / aw
    cx, cy = (nx0 + nx1) / 2, (ny0 + ny1) / 2
    window = box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    scale = aw / w

    def to_px(x: float, y: float) -> tuple[float, float]:
        return area[0] + (x - window.bounds[0]) * scale, area[1] + (window.bounds[3] - y) * scale

    def poly_px(poly: Polygon) -> Polygon:
        return Polygon([to_px(x, y) for x, y in poly.exterior.coords], [[to_px(x, y) for x, y in r.coords] for r in poly.interiors])

    # 도로·하천은 주변 1겹 범위까지만 잘라서 보여준다
    road_clip = core.buffer(3.0).intersection(window)
    road_near = subject_union.buffer(10.0)
    keep = {a.get("PNU") for a, _ in neighbours} | subject_set
    parcels = []
    neighbour_geom = {a.get("PNU"): g for a, g in neighbours}
    for a, g in candidates:
        jm = (a.get("JIMOK") or "").strip()
        if a.get("PNU") in subject_set:
            parcels.append((a, g.intersection(window)))
        elif a.get("PNU") in neighbour_geom:
            parcels.append((a, neighbour_geom[a.get("PNU")].intersection(window)))
        elif jm in ROAD_JIMOK | WATER_JIMOK and g.intersects(road_near):
            parcels.append((a, g.intersection(road_clip)))

    img = Image.new("RGB", PAGE, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    has_water = False
    labels = []
    for attrs, clipped in parcels:
        jimok = (attrs.get("JIMOK") or "").strip()
        is_subject = attrs.get("PNU") in subject_set
        fill = SUBJECT_FILL if is_subject else ROAD_FILL if jimok in ROAD_JIMOK else WATER_FILL if jimok in WATER_JIMOK else (255, 255, 255)
        has_water |= jimok in WATER_JIMOK and not is_subject
        for part in iter_polygons(clipped):
            pts = [to_px(x, y) for x, y in part.exterior.coords]
            draw.polygon(pts, fill=fill)
            for ring in part.interiors:
                draw.polygon([to_px(x, y) for x, y in ring.coords], fill=(255, 255, 255))
        labels.append((attrs, clipped, is_subject, jimok))

    # 경계선은 칠한 뒤 한 번에 — 도로를 자른 가상의 변(잘림 경계)은 그리지 않는다
    cut_edge = unary_union([road_clip.boundary, limit.boundary]).buffer(0.05)
    for attrs, clipped in parcels:
        is_cut = attrs.get("PNU") not in subject_set
        for part in iter_polygons(clipped):
            for ring in [part.exterior, *part.interiors]:
                lines = ring.difference(cut_edge) if is_cut else ring
                for seg in getattr(lines, "geoms", [lines]):
                    if seg.is_empty or not hasattr(seg, "coords"):
                        continue
                    draw.line([to_px(x, y) for x, y in seg.coords], fill=LINE, width=2)
    # 현황도로(지적상 도로 아님): 위성사진에서 딴 중심선(EPSG:2097)을 폭만큼 띠로 — 대상 주변까지만
    cur_road = None
    cur_overlap = 0.0
    if current_road:
        from shapely.geometry import LineString
        band = LineString(current_road).simplify(1.0).buffer(current_road_width / 2, cap_style=2)
        cur_overlap = band.intersection(subject_union).area
        cur_road = band.intersection(limit).intersection(window).difference(subject_union)
        cut = unary_union([limit.boundary, window.boundary]).buffer(0.05)
        for part in iter_polygons(cur_road):
            draw.polygon([to_px(x, y) for x, y in part.exterior.coords], fill=ROAD_FILL)
            edge = part.exterior.difference(cut)
            for seg in getattr(edge, "geoms", [edge]):
                if not seg.is_empty and hasattr(seg, "coords"):
                    draw.line([to_px(x, y) for x, y in seg.coords], fill=LINE, width=2)
    # 현황도로 저촉(개략): 감정서 면적만큼 접한 도로 쪽 띠를 빗금으로
    strip = None
    strip_depth = 0.0
    if road_encroach_m2 > 0:
        roads = unary_union([g for a, g in candidates if (a.get("JIMOK") or "").strip() in ROAD_JIMOK and g.intersects(touch)])
        if not roads.is_empty:
            strip, strip_depth = encroach_strip(subject_union, roads, road_encroach_m2)
            for part in iter_polygons(strip):
                hatch(img, [to_px(x, y) for x, y in part.exterior.coords], ENCROACH_FILL, ENCROACH_HATCH)
                draw.line([to_px(x, y) for x, y in part.exterior.coords], fill=ENCROACH_HATCH, width=2)
    for _, geom in subjects:
        for part in iter_polygons(geom):
            draw.line([to_px(x, y) for x, y in part.exterior.coords], fill=SUBJECT_TEXT, width=4)
    # 건물(1층 빗금)·제시외(점선) — 라벨은 지번 라벨과 겹치지 않게 나중에 쓴다
    bld_polys = []
    for b in buildings or []:
        pts = [to_px(x, y) for x, y in b["poly"]]
        if b.get("kind") == "extra":
            draw.polygon(pts, fill=(255, 255, 255))
            dashed(draw, pts, BUILDING_LINE, width=3)
        else:
            hatch(img, pts, BUILDING_FILL, BUILDING_LINE, step=12, width=2)
            draw.line(pts + [pts[0]], fill=BUILDING_LINE, width=3)
        bld_polys.append(Polygon(b["poly"]))

    # 라벨: 대상 = 빨강 굵게 '(n)지번 지목' + 비고, 주변 = '지번 지목'(도로·작은 조각은 들어갈 때만)
    order = {p: i + 1 for i, p in enumerate(subject_pnus)}
    placed: list = []  # 지시선 라벨 상자(겹침 방지)
    union_px = poly_px(max(iter_polygons(subject_union), key=lambda g: g.area))
    for attrs, clipped, is_subject, jimok in labels:
        parts = iter_polygons(clipped)
        if not parts:
            continue
        main = max(parts, key=lambda p: p.area)
        if is_subject and strip is not None:
            rest = iter_polygons(main.difference(strip))
            main = max(rest, key=lambda p: p.area) if rest else main
        if is_subject and bld_polys:
            rest = iter_polygons(main.difference(unary_union(bld_polys).buffer(1.0)))
            main = max(rest, key=lambda p: p.area) if rest else main
        ppx = poly_px(main)
        jibun = (attrs.get("JIBUN") or "").strip()
        if is_subject:
            lines = [f"({order[attrs['PNU']]}){jibun}"] + ([note] if note else [])
            font, (lx, ly), ok = fit_label(draw, lines, ppx, 36, 18, True)
            color = SUBJECT_TEXT
            if not ok:
                # 작은 필지: 대상 묶음 바깥쪽으로 지시선을 빼서 쓴다
                font = load_font(24, True)
                c = ppx.representative_point()
                uc = union_px.centroid
                dx, dy = c.x - uc.x, c.y - uc.y
                n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
                dx, dy = dx / n, dy / n
                tw = max(draw.textlength(t, font=font) for t in lines)
                th = font.size * 1.25 * len(lines)
                from shapely.geometry import LineString
                import math as _m
                best = None
                for step in range(12):
                    for rot in (0, 20, -20, 40, -40):
                        r_ = _m.radians(rot)
                        ux, uy = dx * _m.cos(r_) - dy * _m.sin(r_), dx * _m.sin(r_) + dy * _m.cos(r_)
                        L = 70 + 38 * step
                        ex, ey = c.x + ux * L, c.y + uy * L
                        bx0 = ex + 6 if ux >= 0 else ex - tw - 6
                        bb = box(bx0 - 4, ey - th / 2 - 2, bx0 + tw + 4, ey + th / 2 + 2)
                        ln = LineString([(c.x, c.y), (ex, ey)])
                        # 다른 라벨·지시선과 겹치지 않고, 대상 묶음 밖에 놓이는 첫 자리
                        if not any(bb.intersects(o) or ln.intersects(o) for o in placed) and not bb.intersects(union_px):
                            best = (ex, ey, bx0, bb, ln)
                            break
                    if best:
                        break
                if best is None:
                    best = (ex, ey, bx0, bb, ln)
                ex, ey, bx0, bb, ln = best
                placed.extend([bb, ln.buffer(3)])
                draw.line([(c.x, c.y), (ex, ey)], fill=SUBJECT_TEXT, width=2)
                draw.ellipse([c.x - 4, c.y - 4, c.x + 4, c.y + 4], fill=SUBJECT_TEXT)
                draw.rectangle(bb.bounds, fill=(255, 255, 255))
                for i, t in enumerate(lines):
                    draw.text((bx0, ey - th / 2 + i * font.size * 1.25), t, font=font, fill=color)
                continue
        else:
            if main.area < 15:
                continue
            lines = [jibun]
            font, (lx, ly), ok = fit_label(draw, lines, ppx, 30, 16, False)
            if not ok:
                continue
            color = INK
        lh = font.size * 1.25
        top = ly - lh * len(lines) / 2
        for i, t in enumerate(lines):
            tw = draw.textlength(t, font=font)
            draw.text((lx - tw / 2, top + i * lh), t, font=font, fill=color)

    # 건물 라벨: [가] / 제시외는 원 안에 ㄱ
    for b in buildings or []:
        c = Polygon(b["poly"]).centroid
        cx_, cy_ = to_px(c.x, c.y)
        if b.get("kind") == "extra":
            r = 17
            draw.ellipse([cx_ - r, cy_ - r, cx_ + r, cy_ + r], outline=BUILDING_LINE, width=2, fill=(255, 255, 255))
            fe = load_font(22, True)
            tw = draw.textlength(b["label"], font=fe)
            draw.text((cx_ - tw / 2, cy_ - 15), b["label"], font=fe, fill=BUILDING_LINE)
        else:
            fb_ = load_font(30, True)
            t = f"[{b['label']}]"
            tw = draw.textlength(t, font=fb_)
            draw.rectangle([cx_ - tw / 2 - 6, cy_ - 22, cx_ + tw / 2 + 6, cy_ + 22], fill=(255, 255, 255))
            draw.text((cx_ - tw / 2, cy_ - 19), t, font=fb_, fill=BUILDING_LINE)

    # 저촉 라벨: 도로 쪽 바깥으로 지시선
    if strip is not None and not strip.is_empty:
        c = strip.representative_point()
        sc = subject_union.centroid
        dx, dy = c.x - sc.x, c.y - sc.y
        n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        px0 = to_px(c.x, c.y)
        px1 = (px0[0] + dx / n * 120, px0[1] - dy / n * 120)
        draw.line([px0, px1], fill=ENCROACH_HATCH, width=2)
        draw.ellipse([px0[0] - 5, px0[1] - 5, px0[0] + 5, px0[1] + 5], fill=ENCROACH_HATCH)
        fl = load_font(24, True)
        t1 = f"현황도로 저촉 {road_encroach_m2:g}㎡"
        tw = draw.textlength(t1, font=fl)
        bx = px1[0] - tw / 2
        by = px1[1] + (6 if px1[1] >= px0[1] else -36)
        draw.rectangle([bx - 8, by - 4, bx + tw + 8, by + 32], fill=(255, 255, 255), outline=ENCROACH_HATCH, width=2)
        draw.text((bx, by), t1, font=fl, fill=ENCROACH_HATCH)

    # 현황도로 라벨: 대상에서 먼 쪽으로 지시선
    if cur_road is not None and not cur_road.is_empty:
        sc = subject_union.centroid
        near = min(iter_polygons(cur_road), key=lambda p: p.distance(sc))
        c = near.exterior.interpolate(near.exterior.project(sc))
        c = near.representative_point() if c.distance(sc) > near.distance(sc) + 5 else c
        from shapely.ops import nearest_points
        c = nearest_points(near.buffer(-0.5) if not near.buffer(-0.5).is_empty else near, sc)[0]
        dx, dy = c.x - sc.x, c.y - sc.y
        n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        px0 = to_px(c.x, c.y)
        px1 = (px0[0] + dx / n * 140, px0[1] - dy / n * 140 + 180)
        draw.line([px0, px1], fill=INK, width=2)
        draw.ellipse([px0[0] - 5, px0[1] - 5, px0[0] + 5, px0[1] + 5], fill=INK)
        fl = load_font(26, True)
        t1 = "현황도로"
        tw = draw.textlength(t1, font=fl)
        bx, by = px1[0] - tw / 2, px1[1] + 4
        draw.rectangle([bx - 8, by - 4, bx + tw + 8, by + 34], fill=(255, 255, 255), outline=INK, width=2)
        draw.text((bx, by), t1, font=fl, fill=INK)

    # 틀·나침반·축척·범례
    frame = (40, 60, PAGE[0] - 40, PAGE[1] - 60)
    legend_top = frame[3] - 150
    draw.rectangle(frame, outline=INK, width=3)
    draw_compass(draw, 150, 200)
    fs = load_font(36, True)
    t = "Scale : none"
    tw = draw.textlength(t, font=fs)
    draw.text((frame[2] - 70 - tw, 175), t, font=fs, fill=INK)
    draw.line([(frame[2] - 70 - tw, 222), (frame[2] - 70, 222)], fill=INK, width=2)
    draw_legend(draw, frame[0] + 20, legend_top, frame[2] - 20, frame[3] - 20, has_water, img=img, has_encroach=strip is not None,
                has_building=any(b.get("kind") != "extra" for b in buildings or []),
                has_extra=any(b.get("kind") == "extra" for b in buildings or []))
    if remark:
        fr = load_font(28, True)
        tw = draw.textlength(remark, font=fr)
        draw.text(((PAGE[0] - tw) / 2, legend_top - 62), remark, font=fr, fill=INK)

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_jpg, quality=94)
    return {
        "subjects": [{"pnu": a["PNU"], "jibun": a["JIBUN"], "areaShape": round(g.area, 1)} for a, g in subjects],
        "parcelsDrawn": len(parcels),
        "neighbours": [a.get("JIBUN") for a, _ in neighbours],
        "windowMeters": [round(w, 1), round(h, 1)],
        "roadEncroach": {"m2": round(strip.area, 1), "depthM": round(strip_depth, 2)} if strip is not None else None,
        "currentRoad": {"widthM": current_road_width, "overlapSubjectM2": round(cur_overlap, 1)} if cur_road is not None else None,
    }


def _load_buildings(path: str) -> list[dict] | None:
    """building_overview 형식(frame + items[rect]) → build()의 buildings(poly, EPSG:2097)."""
    if not path:
        return None
    from building_overview import item_poly
    job = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{"label": it["label"], "kind": it["kind"], "poly": item_poly(job["frame"], it)} for it in job["items"]]


def build_docx(jpg: Path, out_docx: Path, heading: str = "토 지 개 황 도") -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.5)
    sec.top_margin = sec.bottom_margin = Cm(1.2)
    p = doc.add_paragraph()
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
    ap.add_argument("--subject-address", required=True, help="물건지(쉼표로 여러 필지)")
    ap.add_argument("--note", default="", help="대상 라벨 아래 비고(예: 건축허가득)")
    ap.add_argument("--road-encroach", type=float, default=0.0, help="현황도로 저촉 면적(㎡, 감정서 값). 접한 도로 쪽 띠로 개략 표시")
    ap.add_argument("--current-road", default="", help="현황도로 중심선 JSON([[x,y],...] EPSG:2097, 위성사진에서 딴 값) — 지적상 도로가 없을 때")
    ap.add_argument("--current-road-width", type=float, default=3.0, help="현황도로 폭(m, 개략)")
    ap.add_argument("--margin", type=float, default=30.0, help="대상 주변 여유(m)")
    ap.add_argument("--crop-neighbours", action="store_true", help="맞닿은 이웃 필지를 모두 대상 주변 --margin m까지만 잘라 그림(대상을 크게)")
    ap.add_argument("--buildings", default="", help="건물 테두리 JSON(frame + items[rect], building_overview 형식) — 항공사진(aerial_view.py)으로 읽은 개략 위치(11-19)")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--name", default="", help="파일 이름(기본: '<동> <지번> 토지개황도')")
    a = ap.parse_args()

    addresses = expand_address_inputs(a.subject_address)
    pnus = [parse_address(x).pnu for x in addresses]
    out_dir = Path(a.out_dir)
    if a.name:
        base = a.name
    else:
        # '<동> <지번>' (시·군 이름 제외) — AGENTS.md 8장 저장 규칙
        name = subject_word_file_base_name(addresses)
        parts = name.split()
        if len(parts) > 2 and parts[0].endswith(("시", "군")):
            name = " ".join(parts[1:])
        base = f"{name} 토지개황도"
    jpg = out_dir / "outputs" / f"{base}.jpg"
    cur = json.loads(Path(a.current_road).read_text(encoding="utf-8")) if a.current_road else None
    info = build(pnus, jpg, note=a.note, margin=a.margin, road_encroach_m2=a.road_encroach,
                 current_road=[tuple(p) for p in cur] if cur else None, current_road_width=a.current_road_width, crop_all=a.crop_neighbours,
                 buildings=_load_buildings(a.buildings))
    docx = build_docx(jpg, out_dir / f"{base}.docx")
    print(json.dumps({**info, "jpg": str(jpg), "docx": str(docx)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
