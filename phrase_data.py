"""'문구' 요청용 자료 수집 — 경기부동산포털 GIS(키 불필요)에서 본건 필지의 공부·공시지가·용도지역과
인근 표준지 후보를 모아 JSON으로 출력한다. 문구 작성 자체는 기타의견_문구양식.md를 보고 사람이/Claude가 한다.

사용: .venv/Scripts/python.exe -X utf8 phrase_data.py --subject-address "예시6동 ○○-○" [--out outputs/x.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from map_photo_prototype import (  # noqa: E402
    GG_PUBLIC_PRICE_LAYER_URL,
    expand_address_inputs,
    feature_attrs,
    feature_center_2097,
    parse_address,
)
import ssl  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402


def url_json(url: str, params: dict, timeout: int = 30) -> dict:
    """경기부동산포털 GIS는 인증서 체인이 불완전해 검증이 가끔 실패한다(land_sketch.py와 같은 처리, 공개 조회 전용)."""
    ctx = ssl._create_unverified_context()
    raw = urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params), context=ctx, timeout=timeout).read()
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("cp949"))


def query_gg_public_price(params: dict, timeout: int = 30) -> dict:
    return url_json(f"{GG_PUBLIC_PRICE_LAYER_URL}/query", {"f": "json", **params}, timeout=timeout)

GRIS = "https://gris.gg.go.kr:8888/grisgis/rest/services"
CBND = f"{GRIS}/bdsMap_Cbnd/MapServer/5/query"
LANDUSE = f"{GRIS}/bdsMap_Lsmd_Landuse/MapServer"  # 0 교통시설 1 공간시설 2 용도구역 3 용도지구 4 용도지역


def rings_of(feature: dict) -> list:
    return (feature.get("geometry") or {}).get("rings") or []


def subject_parcel(pnu: str) -> dict | None:
    d = url_json(CBND, {"where": f"PNU='{pnu}'", "outFields": "*", "returnGeometry": "true", "f": "json"}, timeout=30)
    feats = d.get("features") or []
    return feats[0] if feats else None


def public_price(pnu: str) -> dict:
    d = query_gg_public_price({"where": f"LAND_CD='{pnu}'", "outFields": "*", "returnGeometry": "false"}, timeout=30)
    feats = d.get("features") or []
    return feature_attrs(feats[0]) if feats else {}


def landuse_hits(rings: list) -> dict[str, list[str]]:
    """본건 필지 폴리곤과 겹치는 용도지역·지구·구역·도시계획시설 이름."""
    geom = json.dumps({"rings": rings, "spatialReference": {"wkid": 2097}})
    out: dict[str, list[str]] = {}
    for lid, label in ((4, "용도지역"), (3, "용도지구"), (2, "용도구역"), (0, "교통시설"), (1, "공간시설")):
        try:
            d = url_json(
                f"{LANDUSE}/{lid}/query",
                {"geometry": geom, "geometryType": "esriGeometryPolygon", "inSR": "2097",
                 "spatialRel": "esriSpatialRelIntersects", "outFields": "*", "returnGeometry": "false", "f": "json"},
                timeout=30,
            )
        except Exception as e:  # noqa: BLE001
            out[label] = [f"(조회실패: {e})"]
            continue
        names = []
        for f in d.get("features") or []:
            a = feature_attrs(f)
            # 레이어마다 필드명이 달라 이름처럼 보이는 문자열 필드를 고른다
            for k in ("UQ_NM", "PRPOS_AREA_DSTRC_NM", "DGM_NM", "NAME", "ATRB_SE_NM", "UNAME"):
                if a.get(k):
                    names.append(str(a[k]).strip())
                    break
            else:
                vals = [str(v).strip() for k, v in a.items() if isinstance(v, str) and v.strip() and not k.upper().startswith(("PNU", "MNUM", "SHAPE"))]
                korean = [v for v in vals if any("가" <= ch <= "힣" for ch in v)]
                if korean or vals:
                    names.append((korean or vals)[-1])
        out[label] = sorted(set(names))
    return out


class Portal:
    """경기부동산포털 일필지 조회(토지이용계획·토지특성·공시지가 연혁). 지도 화면에서 쓰는 공개 조회와 같다."""

    BASE = "https://gris.gg.go.kr"

    def __init__(self) -> None:
        import http.cookiejar
        import re
        ctx = ssl._create_unverified_context()
        self.op = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("User-Agent", "Mozilla/5.0")]
        html = self.op.open(self.BASE + "/map/main/grisMapView.do?mapCd=05", timeout=30).read().decode("utf-8", "replace")
        tok = re.search(r'name="_csrf"\s+content="([^"]+)"', html)
        hdr = re.search(r'name="_csrf_header"\s+content="([^"]+)"', html)
        self.headers = {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "X-Requested-With": "XMLHttpRequest"}
        if tok and hdr:
            self.headers[hdr.group(1)] = tok.group(1)

    def post(self, path: str, pnu: str) -> dict:
        req = urllib.request.Request(self.BASE + path, data=f"pnu={pnu}".encode(), method="POST", headers=self.headers)
        return json.loads(self.op.open(req, timeout=30).read().decode("utf-8", "replace"))

    def land_use_plan(self, pnu: str) -> list[dict]:
        rows = self.post("/lot/lad/selectLotUseLandInfo.do", pnu).get("resultList") or []
        return [{"이름": (r.get("unm") or r.get("uname") or "").strip(), "법령": r.get("lawNm")} for r in rows]

    def characteristics(self, pnu: str) -> dict:
        d = self.post("/lot/lad/selectLadPriceInfoList.do", pnu)
        c = d.get("ladCharact") or {}
        hist = [{"기준년": r.get("BASE_YEAR"), "공시지가": r.get("PANN_JIGA"), "변동률%": r.get("JIGA_RATE")}
                for r in (d.get("ladPriceList") or {}).get("resultList", [])[:3]]
        return {"지목": c.get("jimk"), "면적": c.get("area"), "공시지가": c.get("jiga"), "용도지역": c.get("useRegn"),
                "이용상황": c.get("landUse"), "지세": c.get("geoHl"), "형상": c.get("geoShap"), "도로접면": c.get("roadSide"),
                "소유구분": c.get("ownGbn"), "공시지가연혁": hist}


# ── 토지가격비준표 항목 매칭 (도로접면·형상·지세) — 이름만 쓴다(코드는 쓰지 않음, 사용자 결정 11-16) ──
ROAD_SIDE = ["광대한면", "광대소각", "광대세각", "중로한면", "중로각지", "소로한면", "소로각지",
             "세로(가)", "세각(가)", "세로(불)", "세각(불)", "맹지"]
ROAD_ALIAS = {"세로한면(가)": "세로(가)", "세로각지(가)": "세각(가)", "세로한면(불)": "세로(불)", "세로각지(불)": "세각(불)",
              "광대로한면": "광대한면"}
SHAPE = ["정방형", "가로장방", "세로장방", "사다리형", "삼각형", "역삼각형", "부정형", "자루형"]
SHAPE_ALIAS = {"가로장방형": "가로장방", "세로장방형": "세로장방", "사다리꼴": "사다리형"}
HEIGHT = ["저지", "평지", "완경사", "급경사", "고지"]


def match_bijun(kind: str, value: str | None) -> dict:
    """포털 토지특성 값을 비준표 항목 이름으로 맞춘다."""
    v = (value or "").strip()
    if not v or v == "지정되지않음":
        return {"공부값": v or None, "비준표": None, "메모": "공부에 값 없음 — 현장 확인"}
    name = {"도로접면": ROAD_ALIAS, "형상": SHAPE_ALIAS}.get(kind, {}).get(v, v)
    allowed = {"도로접면": ROAD_SIDE, "형상": SHAPE, "지세": HEIGHT}[kind]
    out = {"공부값": v, "비준표": name if name in allowed else None}
    if name not in allowed:
        out["메모"] = "비준표 항목명과 다름 — 확인"
    return out


def road_side_from_current(width_m: float, car_ok: bool = True, corner: bool = False) -> str:
    """현황도로로 도로접면을 정할 때(지적상 맹지 등): 폭 25m↑ 광대, 12~25 중로, 8~12 소로, 8m 미만 세로(차량통행 가/불)."""
    if width_m >= 25:
        return "광대소각" if corner else "광대한면"
    if width_m >= 12:
        return "중로각지" if corner else "중로한면"
    if width_m >= 8:
        return "소로각지" if corner else "소로한면"
    return ("세각" if corner else "세로") + ("(가)" if car_ok else "(불)")


def shape_from_geometry(rings: list) -> dict:
    """지적도 폴리곤으로 형상을 따로 판정(참고). 포털 형상값이 주변 대부분 '삼각형'으로 나와 교차확인용.
    가로/세로장방은 도로 방향으로 갈리므로 '장방형'까지만, 삼각형/역삼각형도 도로 방향 확인 필요."""
    from shapely.geometry import Polygon
    if not rings:
        return {}
    poly = Polygon(rings[0]).buffer(0)
    simp = poly.simplify(max(1.0, poly.length * 0.01))
    mrr = poly.minimum_rotated_rectangle
    xs, ys = mrr.exterior.coords.xy
    sides = sorted({round(((xs[i + 1] - xs[i]) ** 2 + (ys[i + 1] - ys[i]) ** 2) ** 0.5, 2) for i in range(4)})
    ratio = sides[-1] / sides[0] if sides[0] else 99
    fill = poly.area / mrr.area if mrr.area else 0
    n = len(simp.exterior.coords) - 1
    if n == 3 or 0.4 <= fill <= 0.6 and n <= 4:
        name = "삼각형(역삼각형 여부는 도로 방향 확인)"
    elif n == 4 and fill >= 0.93:
        name = "정방형" if ratio <= 1.1 else "장방형(가로/세로는 도로 방향 확인)"
    elif n <= 5 and fill >= 0.75:
        name = "사다리형"
    else:
        name = "부정형(자루형 여부 확인)"
    return {"판정": name, "꼭짓점수": n, "외접사각형대비면적": round(fill, 2), "장단변비": round(ratio, 2)}


def standard_candidates(pnu: str, center: tuple[float, float], jimk: str, limit: int = 5) -> list[dict]:
    cx, cy = center
    rows: list[dict] = []
    for radius in (700, 1500, 3000):
        d = query_gg_public_price(
            {"where": "STD_SE='1'", "geometry": f"{cx - radius},{cy - radius},{cx + radius},{cy + radius}",
             "geometryType": "esriGeometryEnvelope", "inSR": "2097", "spatialRel": "esriSpatialRelIntersects",
             "outFields": "JIBUN,JIBUN_NM,JIMK,LAND_CD,JIGA,JIGA_AREA", "returnGeometry": "true"},
            timeout=45,
        )
        for f in d.get("features") or []:
            a = feature_attrs(f)
            c = feature_center_2097(f)
            if not c or a.get("LAND_CD") == pnu or not str(a.get("LAND_CD", "")).startswith(pnu[:5]):
                continue
            rows.append({
                "지번": (a.get("JIBUN_NM") or "").strip(), "PNU": a.get("LAND_CD"), "지목": a.get("JIMK"), "공시지가": a.get("JIGA"),
                "거리m": round(math.hypot(c[0] - cx, c[1] - cy)), "같은지목": (a.get("JIMK") or "").strip() == jimk,
                "같은동": str(a.get("LAND_CD", "")).startswith(pnu[:10]),
            })
        if len(rows) >= limit:
            break
    rows.sort(key=lambda r: (not r["같은동"], not r["같은지목"], r["거리m"]))
    seen, uniq = set(), []
    for r in rows:
        if r["지번"] not in seen:
            seen.add(r["지번"])
            uniq.append(r)
    return uniq[:limit]


def collect(address: str, road_width: float | None = None, road_car: bool = True, road_corner: bool = False) -> dict:
    parsed = parse_address(address)
    pnu = parsed.pnu
    parcel = subject_parcel(pnu)
    price = public_price(pnu)
    info: dict = {"주소": address, "PNU": pnu}
    if parcel:
        a = feature_attrs(parcel)
        info["지번지목"] = a.get("JIBUN")
        info["지적도면적_㎡(참고)"] = round(float(a.get("SHAPE.AREA") or 0), 1)
    if price:
        info["지목"] = price.get("JIMK")
        info["공부면적_㎡"] = price.get("JIGA_AREA")
        info["개별공시지가_원/㎡"] = price.get("JIGA")
        info["표준지여부"] = price.get("STD_SE") == "1"
    if parcel:
        rings = rings_of(parcel)
        info["용도지역등(지도 중첩, 토지이용계획확인원으로 확인 필요)"] = landuse_hits(rings)
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        info["인근표준지후보"] = standard_candidates(pnu, center, str(info.get("지목") or ""))
    try:
        portal = Portal()
        plan = portal.land_use_plan(pnu)
        info["토지이용계획"] = plan
        info["공법상제한_문구"] = ", ".join(r["이름"] for r in plan if r["이름"]) + " 임. (토지이용계획확인서 참조)"
        info["토지특성"] = ch = portal.characteristics(pnu)
        info["비준표매칭"] = {k: match_bijun(k, ch.get(k)) for k in ("도로접면", "형상", "지세")}
        if parcel:
            info["비준표매칭"]["형상"]["지적도판정(참고)"] = shape_from_geometry(rings_of(parcel))
        # 도로접면은 현황 기준(실제 이용 도로). 현황도로 폭을 받으면 그 값을 노란칸에 쓰고 공부값은 참고로 둔다.
        rd = info["비준표매칭"]["도로접면"]
        if road_width:
            rd["현황"] = road_side_from_current(road_width, road_car, road_corner)
            rd["근거"] = f"현황도로 폭 약 {road_width:g}m, 차량통행 {'가능' if road_car else '불가'}"
        else:
            rd["현황"] = rd["비준표"]
            rd["근거"] = "현황도로 정보 없음 — 공부값을 그대로 둠(현장·위성으로 확인)"
        for cand in info.get("인근표준지후보", [])[:3]:  # 표준지도 이용상황·도로접면·형상 비교
            if cand.get("PNU"):
                c = portal.characteristics(cand["PNU"])
                cand.update({k: c.get(k) for k in ("용도지역", "이용상황", "도로접면", "지세", "형상")})
                cand["비준표"] = {k: match_bijun(k, c.get(k)).get("비준표") for k in ("도로접면", "형상", "지세")}
                # 본건과 비준표 항목이 같은지(같으면 개별요인 비교 시 100)
                mine = info["비준표매칭"]
                mine_v = {k: (mine[k].get("현황") if k == "도로접면" else mine[k]["비준표"]) for k in mine}
                cand["본건과같음"] = [k for k in ("도로접면", "형상", "지세") if cand["비준표"][k] and cand["비준표"][k] == mine_v[k]]
    except Exception as e:  # noqa: BLE001 — 포털 조회 실패 시 지도 중첩 결과만 남긴다
        info["토지이용계획"] = f"(포털 조회 실패: {e}) — 토지이음에서 확인"
    info["출처"] = "경기부동산포털(gris.gg.go.kr) — 일필지 토지이용계획·토지특성·공시지가, 연속지적도·용도지역 레이어"
    return info


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--subject-address", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--road-width", type=float, default=None, help="현황도로 폭(m) — 도로접면을 현황 기준으로")
    ap.add_argument("--road-no-car", action="store_true", help="현황도로 차량통행 불가")
    ap.add_argument("--road-corner", action="store_true", help="각지(두 면 이상 도로)")
    a = ap.parse_args()
    result = [collect(x, a.road_width, not a.road_no_car, a.road_corner) for x in expand_address_inputs(a.subject_address)]
    text = json.dumps(result if len(result) > 1 else result[0], ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
