"""건물개황도(평면 현황도) — 사용자가 손으로 그린 현황 스케치를 견본 양식으로 옮긴다(11-19 예시1동 ○○).

견본: 견본/건물개황도/03_건물개황도_제시외.jpg — 실선 = 건물(공부), 점선 = 제시외 물건, 아래 '< 제시외 물건 >' 목록.
치수를 모를 때 쓰는 '개략도'다. 좌표는 스케치를 옮긴 임의 단위(왼쪽 위 0,0, 아래로 +y)이고 축척 없음(No Scale).
치수를 잰 건(건축물현황도 + 항공사진)은 building_overview.py를 쓴다.

입력 JSON(jobs/<건명>/plan.json):
  subject     물건지
  buildings   [{"label": "가", "outline": [[x,y],...], "lines": [[[x,y],[x,y]],...](칸막이),
                "doors": [{"at": [x,y], "r": 8, "from": 0, "to": 90}](문 열림 호, 각도는 화면 기준 시계방향),
                "rooms": [{"at": [x,y], "name": "거실"}], "info": "단독주택 / 〔구조〕 / 공부 〔 〕㎡"}]
  extras      [{"label": "ㄱ", "poly": [[x,y],...], "use": "〔 〕", "area": 20 | null, "note": ""}]
  north_deg   (선택) 북쪽 방향. 없으면 방위표를 그리지 않는다(손그림 방위는 믿지 않음).
  remarks     기록용(도면에는 안 씀). 본건 건물은 도면에 [기호]만, 설명 줄 없음(11-19)

사용:
  python building_plan.py --job "jobs/예시1동 ○○/plan.json" --out-dir .
  → 루트 `<동> <지번> 건물개황도.docx`, outputs/ 에 JPG. case_files.py 합본에 자동으로 붙는다.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from building_overview import build_docx, compass, text_c  # noqa: E402
from land_sketch import BUILDING_LINE, INK, PAGE, dashed  # noqa: E402
from map_photo_prototype import expand_address_inputs, load_font, subject_word_file_base_name  # noqa: E402

WALL = (40, 40, 40)
FILL = (250, 240, 238)
CIRCLED = dict(zip("ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ", "㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭"))  # 견본처럼 동그라미 기호


def circ(label: str) -> str:
    return CIRCLED.get(label, label)


def area_text(v) -> str:
    return f"약 {v:g}㎡" if isinstance(v, (int, float)) else "약 〔  〕㎡"


def draw_page(job: dict, out_jpg: Path) -> None:
    img = Image.new("RGB", PAGE, (255, 255, 255))
    d = ImageDraw.Draw(img)
    frame = (40, 60, PAGE[0] - 40, PAGE[1] - 60)
    d.rectangle(frame, outline=INK, width=3)
    if job.get("north_deg") is not None:
        compass(img, 160, 210, float(job["north_deg"]))
    fs = load_font(36, True)
    t = "No Scale"
    tw = d.textlength(t, font=fs)
    d.text((frame[2] - 70 - tw, 180), t, font=fs, fill=INK)
    d.line([(frame[2] - 70 - tw, 226), (frame[2] - 70, 226)], fill=INK, width=2)

    pts_all = [p for b in job["buildings"] for p in b["outline"]] + [p for e in job.get("extras", []) for p in e["poly"]]
    X0, X1 = min(p[0] for p in pts_all), max(p[0] for p in pts_all)
    Y0, Y1 = min(p[1] for p in pts_all), max(p[1] for p in pts_all)
    area = (150, 330, PAGE[0] - 150, 1180)
    k = min((area[2] - area[0]) / (X1 - X0), (area[3] - area[1]) / (Y1 - Y0))
    ox = (area[0] + area[2]) / 2 - (X0 + X1) / 2 * k
    oy = (area[1] + area[3]) / 2 - (Y0 + Y1) / 2 * k
    P = lambda p: (ox + p[0] * k, oy + p[1] * k)  # noqa: E731

    flab = load_font(34, True)
    froom = load_font(30, True)
    fsub = load_font(26)
    fexl = load_font(30, True)

    for e in job.get("extras", []):  # 제시외 먼저(건물 선이 위로 오게)
        pts = [P(p) for p in e["poly"]]
        dashed(d, pts, BUILDING_LINE, width=3, dash=14, gap=9)
        at = P(e["label_at"]) if e.get("label_at") else (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))
        # 이름 옆에 면적(11-19 사용자 요청): "㉠ 창고(제시외) 약 18㎡" 한 줄. 칸보다 길면 칸 아래에 쓴다.
        lab = f"{circ(e['label'])} {e.get('use') or ''} {area_text(e.get('area'))}".replace("  ", " ")
        box_w = max(x for x, _ in pts) - min(x for x, _ in pts)
        if d.textlength(lab, font=fexl) > box_w - 16:
            at = ((max(x for x, _ in pts) + min(x for x, _ in pts)) / 2, max(y for _, y in pts) + 28)
        text_c(d, at, lab, fexl, BUILDING_LINE)

    for b in job["buildings"]:
        pts = [P(p) for p in b["outline"]]
        d.polygon(pts, fill=FILL)
        for seg in b.get("lines", []):
            d.line([P(seg[0]), P(seg[1])], fill=WALL, width=4)
        for dr in b.get("doors", []):
            cx, cy = P(dr["at"])
            r = dr.get("r", 8) * k
            d.arc([cx - r, cy - r, cx + r, cy + r], dr["from"], dr["to"], fill=WALL, width=3)
            a = math.radians(dr["to"])
            d.line([(cx, cy), (cx + r * math.cos(a), cy + r * math.sin(a))], fill=WALL, width=4)
        d.line(pts + [pts[0]], fill=BUILDING_LINE, width=6)
        for rm in b.get("rooms", []):
            text_c(d, P(rm["at"]), rm["name"], froom)
        if b.get("label_at"):
            text_c(d, P(b["label_at"]), f"[{b['label']}]", flab, BUILDING_LINE)

    # 아래 목록
    y = 1250
    fl = load_font(27)
    flb = load_font(28, True)
    # 본건(제시외가 아닌 건물)은 도면에 기호만 — 설명 줄은 쓰지 않는다(11-19 사용자 결정)
    ex = job.get("extras", [])
    if ex:
        d.text((110, y), "< 제시외 물건 >", font=flb, fill=BUILDING_LINE); y += 44
        for e in ex:
            note = f" ({e['note']})" if e.get("note") else ""
            d.text((130, y), f"{circ(e['label'])} {e.get('use') or '〔용도·구조〕'} : {area_text(e.get('area'))}{note}", font=fl, fill=BUILDING_LINE); y += 40
    # '※ …' 비고 줄은 쓰지 않는다(11-19 사용자 결정). remarks는 기록용으로만 남긴다.
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_jpg, quality=94)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--out-dir", default=".")
    a = ap.parse_args()
    job = json.loads(Path(a.job).read_text(encoding="utf-8"))
    name = subject_word_file_base_name(expand_address_inputs(job["subject"]))
    parts = name.split()
    if len(parts) > 2 and parts[0].endswith(("시", "군")):
        name = " ".join(parts[1:])
    out_dir = Path(a.out_dir)
    jpg = out_dir / "outputs" / f"{name} 건물개황도.jpg"
    draw_page(job, jpg)
    docx = build_docx([("건 물 개 황 도", jpg)], out_dir / f"{name} 건물개황도.docx")
    print(json.dumps({"jpg": str(jpg), "docx": str(docx)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
