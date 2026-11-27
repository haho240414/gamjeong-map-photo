"""항공사진 + 지적선 + 1m 격자 — 건물 지붕 모서리를 좌표로 읽기 위한 확인용 그림(11-19 예시1동 ○○).

경기부동산포털 항공사진(bdsMap_Raster_<연도>/MapServer/export, EPSG:2097)을 대상 필지 주변으로 받아
지적선(노랑, 대상은 빨강)과 격자(1m 옅게, 5m 진하게 + 좌표 라벨, 원점 = 대상 bbox 왼쪽 아래)를 겹친다.
읽은 지붕 모서리는 원점 기준 m(동 +x, 북 +y) → EPSG:2097 = 원점 + 값. 지붕은 처마만큼 벽보다 0.5m쯤 크다.

사용:
  python aerial_view.py --subject-address "예시1동 ○○" [--margin 15] [--year 2025] --out "outputs/<동> <지번> 항공확인.png"
  → PNG + 같은 이름 .json(origin, bbox, mpp)
"""
from __future__ import annotations

import argparse
import io
import json
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from shapely.geometry import box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from land_sketch import fetch_subject, fetch_window, iter_polygons  # noqa: E402
from map_photo_prototype import expand_address_inputs, load_font, parse_address  # noqa: E402

RASTER = "https://gris.gg.go.kr:8888/grisgis/rest/services/bdsMap_Raster_{year}/MapServer/export"


def fetch_raster(bbox, year: int, mpp: float) -> Image.Image:
    x0, y0, x1, y1 = bbox
    w, h = int(round((x1 - x0) / mpp)), int(round((y1 - y0) / mpp))
    q = urllib.parse.urlencode({"bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": 2097, "imageSR": 2097, "size": f"{w},{h}",
                                "format": "png", "transparent": "false", "f": "image"})
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(RASTER.format(year=year) + "?" + q, timeout=60, context=ctx) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject-address", required=True)
    ap.add_argument("--margin", type=float, default=15.0)
    ap.add_argument("--year", type=int, default=2025)
    ap.add_argument("--mpp", type=float, default=0.05)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    pnus = [parse_address(x).pnu for x in expand_address_inputs(a.subject_address)]
    subj = unary_union([fetch_subject(p)[1] for p in pnus])
    sx0, sy0, sx1, sy1 = subj.bounds
    origin = (float(int(sx0)), float(int(sy0)))
    bbox = (origin[0] - a.margin, origin[1] - a.margin, sx1 + a.margin, sy1 + a.margin)
    img = fetch_raster(bbox, a.year, a.mpp)
    d = ImageDraw.Draw(img)
    P = lambda x, y: ((x - bbox[0]) / a.mpp, (bbox[3] - y) / a.mpp)  # noqa: E731
    f = load_font(18, True)
    # 격자
    gx = origin[0] - a.margin
    i = int(-a.margin)
    while origin[0] + i <= bbox[2]:
        x = P(origin[0] + i, 0)[0]
        d.line([(x, 0), (x, img.height)], fill=(255, 255, 255) if i % 5 == 0 else (200, 200, 200), width=2 if i % 5 == 0 else 1)
        if i % 5 == 0:
            d.text((x + 3, 3), f"{i}", font=f, fill=(255, 255, 0))
        i += 1
    j = int(-a.margin)
    while origin[1] + j <= bbox[3]:
        y = P(0, origin[1] + j)[1]
        d.line([(0, y), (img.width, y)], fill=(255, 255, 255) if j % 5 == 0 else (200, 200, 200), width=2 if j % 5 == 0 else 1)
        if j % 5 == 0:
            d.text((3, y + 2), f"{j}", font=f, fill=(255, 255, 0))
        j += 1
    # 지적선
    for _, g in fetch_window(box(*bbox)):
        for poly in iter_polygons(g):
            d.line([P(*c) for c in poly.exterior.coords], fill=(255, 220, 0), width=2)
    for poly in iter_polygons(subj):
        d.line([P(*c) for c in poly.exterior.coords], fill=(255, 0, 0), width=3)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    meta = {"origin": origin, "bbox": bbox, "mpp": a.mpp, "year": a.year, "size": img.size,
            "note": "격자 라벨 = origin 기준 m(동 +x, 북 +y). EPSG:2097 = origin + 값"}
    out.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
