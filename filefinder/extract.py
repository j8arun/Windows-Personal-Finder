"""Read the text inside office files. Every reader returns '' on any problem."""
import logging
import os

log = logging.getLogger("extract")

TEXT_EXTS = {".txt", ".md", ".csv", ".log", ".json", ".ini", ".cfg", ".sql", ".py"}


def _read_text_file(path, limit):
    with open(path, "rb") as f:
        raw = f.read(limit * 4)
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)[:limit]
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")[:limit]


def _pptx(path, limit):
    from pptx import Presentation
    out, n = [], 0
    prs = Presentation(path)
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text
                out.append(t); n += len(t)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        out.append(cell.text); n += len(cell.text)
        if slide.has_notes_slide:
            t = slide.notes_slide.notes_text_frame.text
            out.append(t); n += len(t)
        if n > limit:
            break
    return "\n".join(out)


def _xlsx(path, limit):
    from openpyxl import load_workbook
    out, n = [], 0
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            out.append(ws.title); n += len(ws.title)
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                for v in row:
                    if isinstance(v, str) and v.strip():
                        out.append(v); n += len(v)
                if n > limit or i > 5000:
                    break
            if n > limit:
                break
    finally:
        wb.close()
    return "\n".join(out)


def _docx(path, limit):
    import docx
    d = docx.Document(path)
    out = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                out.append(c.text)
    return "\n".join(out)


def _pdf(path, limit):
    from pypdf import PdfReader
    r = PdfReader(path)
    out, n = [], 0
    for page in r.pages[:40]:
        t = page.extract_text() or ""
        out.append(t); n += len(t)
        if n > limit:
            break
    return "\n".join(out)


READERS = {".pptx": _pptx, ".xlsx": _xlsx, ".xlsm": _xlsx, ".docx": _docx, ".pdf": _pdf}


def extract_text(path: str, ext: str, size: int, max_mb: int, max_chars: int) -> str:
    try:
        if size > max_mb * 1024 * 1024:
            return ""
        if ext in TEXT_EXTS:
            return _read_text_file(path, max_chars)
        reader = READERS.get(ext)
        if not reader:
            return ""
        return reader(path, max_chars)[:max_chars]
    except Exception as e:  # damaged, password protected, locked by another program
        log.info("no text from %s: %s", path, e.__class__.__name__)
        return ""
