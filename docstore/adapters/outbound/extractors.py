"""ADP-03 to ADP-05: text from PDF, Word and e-mail."""

from __future__ import annotations

import email
import email.policy
import email.utils
import html
import re
import subprocess
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from docstore.domain.model import Extracted, TextBlock
from docstore.ports.errors import PermanentError, TransientError

PDF_TIMEOUT_S = 120


def _iso(dt: Any) -> str | None:
    try:
        return dt.date().isoformat() if dt else None
    except AttributeError:
        return None


class PdfTextExtractor:
    """`pdftotext -layout` page by page; metadata from `pdfinfo` (poppler-utils)."""

    def __init__(self, min_chars_per_page: int = 50) -> None:
        self.min_chars_per_page = min_chars_per_page

    def _run(self, args: list[str]) -> str:
        try:
            res = subprocess.run(args, capture_output=True, timeout=PDF_TIMEOUT_S, check=False)  # noqa: S603
        except subprocess.TimeoutExpired as exc:
            raise PermanentError("timeout", f"{args[0]} over {PDF_TIMEOUT_S}s") from exc
        except FileNotFoundError as exc:
            raise TransientError(f"{args[0]} is not installed") from exc
        err = res.stderr.decode("utf-8", "replace")
        if res.returncode != 0:
            if "password" in err.lower() or "encrypt" in err.lower():
                raise PermanentError("encrypted", err.strip()[:300])
            raise PermanentError("corrupt", err.strip()[:300])
        return res.stdout.decode("utf-8", "replace")

    def extract(self, path: Path, kind: str) -> Extracted:
        info = self._info(path)
        text = self._run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"])
        pages = text.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        n_pages = max(len(pages), 1)
        chars = sum(len(re.sub(r"\s", "", p)) for p in pages)
        if chars / n_pages < self.min_chars_per_page:
            raise PermanentError("no_text_layer", f"{chars} characters on {n_pages} pages")
        blocks = [
            TextBlock(text=_clean_layout(p), page=i) for i, p in enumerate(pages, 1) if p.strip()
        ]
        fields: dict[str, str] = {}
        if info.get("Author"):
            fields["owner"] = info["Author"]
        if info.get("CreationDate"):
            parsed = _pdf_date(info["CreationDate"])
            if parsed:
                fields["doc_date"] = parsed
        title = info.get("Title") or None
        return Extracted(blocks=blocks, title=title, file_fields=fields, extra={"pages": n_pages})

    def _info(self, path: Path) -> dict[str, str]:
        out = self._run(["pdfinfo", "-isodates", str(path)])
        info: dict[str, str] = {}
        for line in out.splitlines():
            key, _, value = line.partition(":")
            if value:
                info[key.strip()] = value.strip()
        return info


def _pdf_date(value: str) -> str | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    return "-".join(m.groups()) if m else None


def _clean_layout(page: str) -> str:
    # -layout pads columns with runs of spaces; keep line breaks, squeeze the padding.
    lines = [re.sub(r"[ \t]{2,}", "  ", ln).rstrip() for ln in page.splitlines()]
    return "\n".join(lines).strip()


class DocxExtractor:
    """`python-docx` paragraphs and tables in body order; core properties as metadata."""

    def extract(self, path: Path, kind: str) -> Extracted:
        import docx  # noqa: PLC0415
        from docx.opc.exceptions import PackageNotFoundError  # noqa: PLC0415
        from docx.table import Table  # noqa: PLC0415
        from docx.text.paragraph import Paragraph  # noqa: PLC0415

        try:
            doc = docx.Document(str(path))
        except PackageNotFoundError as exc:
            raise PermanentError("encrypted_or_corrupt", str(exc)[:300]) from exc
        except (KeyError, ValueError, OSError) as exc:
            raise PermanentError("corrupt", str(exc)[:300]) from exc

        parts: list[str] = []
        for item in doc.iter_inner_content():
            if isinstance(item, Paragraph):
                if item.text.strip():
                    parts.append(item.text.strip())
            elif isinstance(item, Table):
                for row in item.rows:
                    cells = [c.text.strip() for c in row.cells]
                    line = " | ".join(dict.fromkeys(c for c in cells if c))
                    if line:
                        parts.append(line)
        props = doc.core_properties
        fields: dict[str, str] = {}
        if props.author:
            fields["owner"] = props.author
        created = _iso(props.created)
        if created:
            fields["doc_date"] = created
        return Extracted(
            blocks=[TextBlock("\n\n".join(parts))] if parts else [],
            title=props.title or None,
            file_fields=fields,
        )


_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)


def html_to_text(markup: str) -> str:
    text = re.sub(r"<br\s*/?>|</p>|</div>|</tr>", "\n", markup, flags=re.I)
    text = html.unescape(_TAGS.sub(" ", text))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


class EmailExtractor:
    """Standard-library `email` for .eml, `extract-msg` for .msg (ADP-05)."""

    def extract(self, path: Path, kind: str) -> Extracted:
        if kind == "msg":
            return self._msg(path)
        return self._eml(path)

    def _eml(self, path: Path) -> Extracted:
        with path.open("rb") as fh:
            msg = email.message_from_binary_file(fh, policy=email.policy.default)
        assert isinstance(msg, EmailMessage)  # noqa: S101  (policy.default guarantees it)
        body_part = msg.get_body(preferencelist=("plain", "html"))
        body = ""
        if body_part is not None:
            try:
                content = body_part.get_content()
            except (LookupError, ValueError):
                payload = body_part.get_payload(decode=True)
                content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""
            body = html_to_text(content) if body_part.get_content_type() == "text/html" else content
        attachments = [name for a in msg.iter_attachments() if (name := a.get_filename())]
        date = None
        if msg["Date"]:
            try:
                date = email.utils.parsedate_to_datetime(str(msg["Date"]))
            except (TypeError, ValueError):
                date = None
        return _email_result(
            str(msg["From"] or ""),
            str(msg["To"] or ""),
            str(msg["Cc"] or ""),
            date,
            str(msg["Subject"] or ""),
            body,
            attachments,
        )

    def _msg(self, path: Path) -> Extracted:
        import extract_msg  # noqa: PLC0415

        try:
            m: Any = extract_msg.openMsg(str(path))  # Message subclass; its stubs are incomplete
        except Exception as exc:
            raise PermanentError("corrupt", str(exc)[:300]) from exc
        try:
            body = m.body or ""
            if not body.strip() and getattr(m, "htmlBody", None):
                raw = m.htmlBody
                body = html_to_text(
                    raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                )
            attachments = [
                getattr(a, "longFilename", None) or getattr(a, "shortFilename", None)
                for a in getattr(m, "attachments", [])
            ]
            return _email_result(
                m.sender or "",
                m.to or "",
                m.cc or "",
                m.date,
                m.subject or "",
                body,
                [a for a in attachments if a],
            )
        finally:
            m.close()


def _email_result(
    sender: str, to: str, cc: str, date: Any, subject: str, body: str, attachments: list[str]
) -> Extracted:
    fields = {"doc_type": "email"}  # LAY-02.3: every e-mail is an `email`
    if subject:
        fields["title"] = subject
    if sender:
        fields["owner"] = sender
    iso = _iso(date)
    if iso:
        fields["doc_date"] = iso
    header = " | ".join(
        x
        for x in (
            f"From: {sender}" if sender else "",
            f"To: {to}" if to else "",
            f"Cc: {cc}" if cc else "",
            f"Date: {iso}" if iso else "",
            f"Subject: {subject}" if subject else "",
        )
        if x
    )
    extra: dict[str, Any] = {"to": to} if to else {}
    if attachments:
        extra["attachments"] = attachments
    blocks = [TextBlock(body.strip())] if body.strip() else []
    if not blocks and subject:
        blocks = [TextBlock(subject)]
    return Extracted(
        blocks=blocks,
        title=subject or None,
        file_fields=fields,
        extra=extra,
        header_line=header or None,
    )
