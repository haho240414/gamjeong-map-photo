"""감정평가툴 결과물을 Gmail로 발송. 설정은 .env (GMAIL_USER / GMAIL_APP_PASSWORD / MAIL_TO).

건 단위(권장, 11-17):
  python send_mail.py --case "예시2동 ○○-○" [--to a@b.com] [--dry-run] [--yes]
  → 첨부 = ① Word 1개(지도사진+개황도 합본 '<…> 감정사진.docx', 한쪽만 있으면 그것만) ② 문구 .txt
    있는 것만 붙인다(둘 다 없으면 중단). 합본은 case_files.py가 그때 만들거나 갱신한다.
파일 직접 지정(예전 방식):
  python send_mail.py "예시4동 ○○-○.docx" ["… 문구.txt" …] [--images outputs/photo_material_xxx] [--to …] [--yes]
기본은 발송 전 확인을 묻는다(--yes 로 생략 — 채팅에서 사용자 확인을 받은 뒤에만). 받는 사람이 없으면 본인에게."""
import argparse
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def attach(msg: EmailMessage, f: Path) -> None:
    data = f.read_bytes()
    suf = f.suffix.lower()
    if suf == ".docx":
        msg.add_attachment(data, maintype="application", subtype="vnd.openxmlformats-officedocument.wordprocessingml.document", filename=f.name)
    elif suf in (".jpg", ".jpeg"):
        msg.add_attachment(data, maintype="image", subtype="jpeg", filename=f.name)
    elif suf == ".txt":
        msg.add_attachment(data, maintype="text", subtype="plain", filename=f.name, params={"charset": "utf-8"})
    else:
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=f.name)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*", help="보낼 파일(직접 지정할 때)")
    ap.add_argument("--case", default="", help="첫 필지 '<동> <지번>' — 합본 Word + 문구 txt를 찾아 보냄")
    ap.add_argument("--root", default="", help="Word·문구가 있는 폴더(기본: 이 저장소 루트)")
    ap.add_argument("--images", default="", help="JPG가 들어 있는 폴더(직접 지정 방식에서만)")
    ap.add_argument("--to", default="")
    ap.add_argument("--dry-run", action="store_true", help="보낼 목록만 보여 주고 끝")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()

    if a.case:
        from case_files import ensure_merged, word_for_mail
        found = ensure_merged(a.case, Path(a.root).expanduser() if a.root else ROOT)
        files = [p for p in (word_for_mail(found), found.get("phrase")) if p]
        if not files:
            print(f"'{a.case}' 건의 Word·문구 파일이 없습니다.")
            return 1
        subject = a.case
        lacks = [] if found.get("phrase") else ["문구 txt 없음 → Word만"]
        if not word_for_mail(found):
            lacks.append("Word 없음 → 문구만")
        elif not found.get("merged"):
            lacks.append("지도사진·개황도 중 한쪽만 있음 → 있는 Word만")
    else:
        files = [Path(f) for f in a.files]
        if a.images:
            files += sorted(Path(a.images).glob("*.jpg"))
        if not files:
            print("보낼 파일을 지정하세요(--case 또는 파일 경로).")
            return 1
        subject, lacks = files[0].stem, []

    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        print("첨부 파일이 없습니다:", missing)
        return 1

    user = os.getenv("GMAIL_USER", "").strip()
    to = a.to or os.getenv("MAIL_TO", "").strip() or user
    print(f"보내는 사람: {user}\n받는 사람: {to}\n제목: {subject}")
    for f in files:
        print(f" - {f.name} ({max(1, f.stat().st_size // 1024)} KB)")
    for t in lacks:
        print(f" ※ {t}")
    if a.dry_run:
        return 0

    pw = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not user or not pw:
        print(".env에 GMAIL_USER, GMAIL_APP_PASSWORD를 입력하세요.")
        return 1
    if not a.yes and input("발송할까요? (y/N) ").strip().lower() != "y":
        print("취소했습니다.")
        return 0

    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    kinds = []
    if any(f.suffix.lower() == ".docx" for f in files):
        kinds.append("사진·개황도(Word)")
    if any(f.suffix.lower() == ".txt" for f in files):
        kinds.append("문구(txt)")
    msg.set_content(f"{subject} 감정 자료를 첨부합니다: {', '.join(kinds) or '첨부 참조'}.")
    for f in files:
        attach(msg, f)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(user, pw)
        s.send_message(msg)
    print("발송 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
