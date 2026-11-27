"""사례집 — 사용자가 준 견본·최종본을 데이터로 쌓는다(11-23 사용자 요청).

구조(사례집/ 는 실제 건이라 .gitignore):
  사례집/색인.jsonl                     한 줄 = 한 자료(날짜·구분·건명·분야·파일·배운 점)
  사례집/최종본/<YYMMDD> <건명>/         사용자 최종본(장표 사진 등) + 우리 초안 사본 + 차이.md
  사례집/견본/<종류>/                     다른 기관·양식 견본(토지개황도·건물개황도·문구 등)

사용:
  python case_library.py add --kind 최종본 --case "예시1동 ○○" --files a.jpg b.jpg [--field B]
                             [--draft "작업물/예시1동 ○○ 문구.txt" ...] [--note "배운 점"] [--date 2026-11-23]
  python case_library.py add --kind 견본 --type 토지개황도 --files x.jpg --note "정일감정 양식: 범례…"
  python case_library.py note --case "예시1동 ○○" --note "배운 점 하나 더"   (파일 없이 차이.md·색인에 배운 점만 덧붙임)
  python case_library.py list [--type 토지개황도] [--case 덕계동]

규칙: 채무자·소유자 이름·주민번호가 찍힌 자료(탁감·등기 사진 등 입력자료)는 넣지 않는다.
      파일은 복사만 한다(원본은 그대로). 같은 이름이 있으면 _2, _3을 붙인다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "사례집"
INDEX = ROOT / "색인.jsonl"


def _copy(src: Path, dst_dir: Path, prefix: str = "") -> str:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{prefix}{src.name}"
    n = 2
    while dst.exists():
        dst = dst_dir / f"{prefix}{src.stem}_{n}{src.suffix}"
        n += 1
    shutil.copy2(src, dst)
    return str(dst.relative_to(ROOT))


def add(a) -> dict:
    date = a.date or dt.date.today().isoformat()
    if a.kind == "최종본":
        if not a.case:
            raise SystemExit("--case 가 필요합니다")
        d = ROOT / "최종본" / f"{date[2:].replace('-', '')} {a.case}"
    else:
        if not a.type:
            raise SystemExit("--type 이 필요합니다(토지개황도·건물개황도·문구 등)")
        d = ROOT / "견본" / a.type
    files = [_copy(Path(f), d) for f in a.files]
    drafts = [_copy(Path(f), d, "초안_") for f in (a.draft or [])]
    if a.note and a.kind == "최종본":
        md = d / "차이.md"
        head = "" if md.exists() else f"# {a.case} — 사용자 최종본과 우리 초안의 차이\n\n"
        md.write_text((md.read_text(encoding="utf-8") if md.exists() else head) + f"- ({date}) {a.note}\n", encoding="utf-8")
    rec = {"date": date, "kind": a.kind, "case": a.case, "type": a.type, "field": a.field,
           "files": files, "drafts": drafts, "note": a.note}
    ROOT.mkdir(parents=True, exist_ok=True)
    with INDEX.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def note(a) -> dict:
    rows = load()
    hit = [r for r in rows if r["kind"] == "최종본" and r.get("case") == a.case]
    if not hit:
        raise SystemExit(f"사례집에 '{a.case}' 최종본이 없습니다 — 먼저 add")
    r = hit[-1]
    d = ROOT / Path(r["files"][0]).parent
    with (d / "차이.md").open("a", encoding="utf-8") as f:
        f.write(f"- ({a.date or dt.date.today().isoformat()}) {a.note}\n")
    r["note"] = (r.get("note") + " / " if r.get("note") else "") + a.note
    INDEX.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
    return r


def load() -> list[dict]:
    if not INDEX.exists():
        return []
    return [json.loads(x) for x in INDEX.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--kind", choices=["최종본", "견본"], required=True)
    p.add_argument("--case")
    p.add_argument("--type")
    p.add_argument("--field", help="문구 분야 A~H")
    p.add_argument("--files", nargs="+", required=True)
    p.add_argument("--draft", nargs="*")
    p.add_argument("--note")
    p.add_argument("--date")
    n = sub.add_parser("note")
    n.add_argument("--case", required=True)
    n.add_argument("--note", required=True)
    n.add_argument("--date")
    q = sub.add_parser("list")
    q.add_argument("--type")
    q.add_argument("--case")
    a = ap.parse_args()
    if a.cmd == "add":
        print(json.dumps(add(a), ensure_ascii=False))
    elif a.cmd == "note":
        print(json.dumps(note(a), ensure_ascii=False))
    else:
        for r in load():
            if a.type and r.get("type") != a.type:
                continue
            if a.case and a.case not in (r.get("case") or ""):
                continue
            print(f"{r['date']} [{r['kind']}] {r.get('case') or r.get('type')} — {len(r['files'])}개 · {r.get('note') or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
