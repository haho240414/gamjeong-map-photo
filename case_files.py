"""건(case) 단위 파일 찾기·합치기 — 지도사진 Word + 개황도 Word → `<동> <지번> 감정사진.docx` 한 파일.

건 키 = 첫 필지의 '<동> <지번>' (예: "예시2동 ○○-○"). 루트에서 이 키로 시작하는 파일을 찾는다
("예시2동 ○○-○, ○○-○ ….docx", "예시2동 ○○-○ 외 4필지 문구.txt" 모두 해당, "예시2동 ○○-○ …"은 제외).

  지도사진   : <키…>.docx (개황도·감정사진이 아닌 것)
  개황도     : <키…> 토지개황도.docx / 지적및건물개황도.docx / 건물개황도.docx — 있는 것 전부(이 순서)
  합본       : <지도사진 이름> 감정사진.docx  (지도사진 3쪽 + 개황도 쪽, 개황도는 자기 여백 그대로 새 구역)
  문구       : <키…> 문구.txt

납품은 합본 하나(11-19 사용자 결정): 합본을 만든 뒤 지도사진·개황도 원본 Word는 `outputs/원본Word/`로 옮겨
`… 감정사진.docx`와 `… 문구.txt`는 `작업물/`로 옮긴다(건별 최신만). 수정 요청이 오면 각 스크립트가 루트에 새 원본을 만들고
(또는 원본Word 폴더의 것을 그대로 쓰고) 이 스크립트를 다시 돌리면 가장 새 원본끼리 다시 합친다.

사용:
  python case_files.py --case "예시2동 ○○-○"          # 합본 만들기(있는 것만) + 찾은 파일 출력
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# 합본에 붙이는 순서(11-19): 토지개황도 → 지적및건물개황도 → 건물개황도(평면 현황도). 있는 것만 전부 붙인다.
MARKUP_SUFFIX = " 건축물현황도(도면편집)"  # drawing_markup.py(11-24): 있으면 지적및건물개황도 뒤에 같이 합친다
SKETCH_SUFFIXES = (" 토지개황도", " 지적및건물개황도", MARKUP_SUFFIX, " 건물개황도")
MERGED_SUFFIX = " 감정사진"
PARTS_DIRNAME = Path("outputs") / "원본Word"
DELIVER_DIRNAME = "작업물"  # 납품 폴더(11-19): 건별 최신 합본·문구만


def _matches(stem: str, key: str) -> bool:
    return stem == key or (stem.startswith(key) and stem[len(key)] in ", ")


def find_case(key: str, root: Path = ROOT) -> dict:
    parts_dir = root / PARTS_DIRNAME
    deliver = root / DELIVER_DIRNAME
    pool = list(root.glob("*.docx")) + [q for d_ in (parts_dir, deliver) if d_.is_dir() for q in d_.glob("*.docx")]
    docs = [p for p in pool if not p.name.startswith("~$") and _matches(p.stem, key)]
    out: dict = {"map": None, "sketch": None, "sketches": [], "merged": None, "phrase": None}
    for suf in SKETCH_SUFFIXES:
        # " 건물개황도"는 " 지적및건물개황도"와 끝이 겹치므로 앞 글자까지 본다
        hit = [p for p in docs if p.stem.endswith(suf) and not (suf == " 건물개황도" and p.stem.endswith("지적및건물개황도"))]
        if hit:
            out["sketches"].append(max(hit, key=lambda p: p.stat().st_mtime))
    out["sketch"] = out["sketches"][0] if out["sketches"] else None
    merged = [p for p in docs if p.stem.endswith(MERGED_SUFFIX)]
    out["merged"] = max(merged, key=lambda p: p.stat().st_mtime) if merged else None
    plain = [p for p in docs if not p.stem.endswith(SKETCH_SUFFIXES + (MERGED_SUFFIX, MARKUP_SUFFIX))]
    out["map"] = max(plain, key=lambda p: p.stat().st_mtime) if plain else None
    tpool = list(root.glob("*.txt")) + (list(deliver.glob("*.txt")) if deliver.is_dir() else [])
    phrase = [p for p in tpool if _matches(p.stem, key) and p.stem.endswith(" 문구")]
    out["phrase"] = max(phrase, key=lambda p: p.stat().st_mtime) if phrase else None
    return out


def merge_docx(base: Path, extras: list[Path], out: Path) -> Path:
    """base 뒤에 extras를 새 구역(자기 쪽 설정 그대로)으로 붙인다. 그림은 다시 넣어 관계(rId)를 새로 맺는다."""
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.oxml.ns import qn

    doc = Document(str(base))
    body = doc.element.body
    for path in extras:
        src = Document(str(path))
        s0 = src.sections[0]
        sec = doc.add_section(WD_SECTION.NEW_PAGE)
        for attr in ("orientation", "page_width", "page_height", "left_margin", "right_margin", "top_margin", "bottom_margin",
                     "header_distance", "footer_distance"):
            setattr(sec, attr, getattr(s0, attr))
        for el in src.element.body:
            if el.tag == qn("w:sectPr"):
                continue
            el = copy.deepcopy(el)
            for blip in el.iter(qn("a:blip")):
                rid = blip.get(qn("r:embed"))
                if rid:
                    blob = src.part.related_parts[rid].blob
                    new_rid, _ = doc.part.get_or_add_image(io.BytesIO(blob))
                    blip.set(qn("r:embed"), new_rid)
            body.sectPr.addprevious(el)
    # 그림 id(docPr) 중복 정리 — Word가 손상 경고를 띄우지 않게
    for i, pr in enumerate(body.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr"), start=1):
        pr.set("id", str(i))
    doc.save(str(out))
    return out


def ensure_merged(key: str, root: Path = ROOT) -> dict:
    """지도사진·개황도가 둘 다 있으면 합본을 만든다(원본이 합본보다 새로우면 다시). 하나뿐이면 그대로 둔다."""
    f = find_case(key, root)
    if f["map"] and f["sketches"]:
        deliver = root / DELIVER_DIRNAME
        deliver.mkdir(exist_ok=True)
        target = deliver / (f["map"].stem + MERGED_SUFFIX + ".docx")
        newest_src = max(p.stat().st_mtime for p in [f["map"], *f["sketches"]])
        if not target.exists() or target.stat().st_mtime < newest_src:
            merge_docx(f["map"], f["sketches"], target)
        f["merged"] = target
        # 원본은 outputs/원본Word/로 옮겨 루트에는 합본만 남긴다(같은 이름이 있으면 새것으로 덮음)
        parts_dir = root / PARTS_DIRNAME
        parts_dir.mkdir(parents=True, exist_ok=True)
        for key_ in ("map", "sketches"):
            vals = f[key_] if isinstance(f[key_], list) else [f[key_]]
            moved = []
            for src in vals:
                if src.parent.resolve() == root.resolve():
                    dst = parts_dir / src.name
                    try:
                        src.replace(dst)
                        src = dst
                    except PermissionError:  # Word로 열려 있으면 그대로 둔다
                        pass
                moved.append(src)
            f[key_] = moved if isinstance(f[key_], list) else moved[0]
        f["sketch"] = f["sketches"][0]
    # 문구 txt도 납품 폴더로(루트에 새로 쓴 것이 있으면 그것이 최신)
    if f.get("phrase") and f["phrase"].parent.resolve() == root.resolve():
        deliver = root / DELIVER_DIRNAME
        deliver.mkdir(exist_ok=True)
        dst = deliver / f["phrase"].name
        try:
            f["phrase"].replace(dst)
            f["phrase"] = dst
        except PermissionError:
            pass
    return f


def word_for_mail(f: dict) -> Path | None:
    """보낼 Word 1개: 합본 > 지도사진만 > 개황도만."""
    return f.get("merged") or f.get("map") or f.get("sketch")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True, help="첫 필지 '<동> <지번>' (예: 예시2동 ○○-○)")
    ap.add_argument("--root", default="", help="Word·문구가 있는 폴더(기본: 이 저장소 루트). 이 맥은 ~/Documents/Codex/지적도 자료")
    a = ap.parse_args()
    f = ensure_merged(a.case, Path(a.root).expanduser() if a.root else ROOT)
    print(json.dumps({k: ([x.name for x in v] if isinstance(v, list) else (v.name if v else None)) for k, v in f.items()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
