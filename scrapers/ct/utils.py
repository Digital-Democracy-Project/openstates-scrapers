import re
import datetime
import collections
import csv
from io import StringIO


class CSVColumnsError(ValueError):
    """An expected column is missing from one of CT's CSV files."""


def _normalise_header(name):
    return (name or "").strip().lower()


def _describe_columns(text, found, missing, source):
    # `found` is the header with the BOM removed but padding and case as the file wrote them.
    # Built only on failure, so a file that parses costs nothing extra.
    rows = sum(1 for row in csv.reader(StringIO(text)) if row)
    rows = max(rows - 1, 0)  # the header line is not a data row
    shown = [repr(name[:60]) for name in found[:20]]
    more = " ..." if len(found) > 20 else ""
    return (
        f"{source}: missing column(s) {sorted(missing)}; header columns found "
        f"({len(found)}): [{', '.join(shown)}{more}]; data rows read: {rows}"
    )


def open_csv(data, required=(), source="CT CSV"):
    # Don't rely on chardet here: it only samples the first 200KB by default,
    # and CT's bulk CSVs are mostly ASCII with occasional Windows-1252 bytes
    # (e.g. 0x96 en dash) deep in the file, so it misdetects them as ASCII.
    try:
        text = data.content.decode("utf-8")
    except UnicodeDecodeError:
        text = data.content.decode("cp1252", errors="replace")
    # A UTF-8 byte-order mark would glue itself to the first header name (and
    # shows as "ï»¿" if the file fell back to cp1252).
    for bom in ("\ufeff", "\u00ef\u00bb\u00bf"):
        if text.startswith(bom):
            text = text[len(bom) :]
    reader = csv.DictReader(StringIO(text))
    raw = list(reader.fieldnames or [])
    found = [_normalise_header(name) for name in raw]
    if len(set(found)) < len(set(raw)):
        # Two different spellings (e.g. "comm_code" and " COMM_CODE") would collapse into one
        # key and DictReader would keep only the later value: fail rather than pick silently.
        # (A header that was already repeated verbatim parses as before.)
        raise CSVColumnsError(f"{source}: headers collide after normalising: {raw!r}")
    reader.fieldnames = found
    missing = [name for name in required if name not in found]
    if missing:
        raise CSVColumnsError(_describe_columns(text, raw, missing, source))
    return reader


Listing = collections.namedtuple("Listing", "mtime size filename")


def parse_directory_listing(text):
    files = []

    dir_re = r"^(\d\d-\d\d-\d\d\s+\d\d:\d\d(AM|PM))\s+(\d+)\s+(.*\.htm)\s+$"
    for match in re.finditer(dir_re, text, re.MULTILINE):
        mtime = datetime.datetime.strptime(match.group(1), "%m-%d-%y %I:%M%p")
        files.append(
            Listing(mtime=mtime, size=int(match.group(3)), filename=match.group(4))
        )

    return files
