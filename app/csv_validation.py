"""Strict preflight checks used by both CSV upload routes."""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal

MAX_BYTES = 10 * 1024 * 1024
EMPTY = {"", "-", "\u2014", "--", "\u6682\u65e0", "N/A"}


def decode_csv(data):
    if isinstance(data, str):
        return data.lstrip("\ufeff")
    for encoding in ("utf-8-sig", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("\u65e0\u6cd5\u8bc6\u522b\u7f16\u7801\uff0c\u8bf7\u4f7f\u7528 UTF-8\u3001UTF-8-SIG \u6216 GBK")


def parse_date(value):
    value = value.strip().replace("/", "-").replace("\u5e74", "-").replace("\u6708", "-").replace("\u65e5", "")
    return datetime.fromisoformat(value)


def parse_count(value):
    value = value.strip().replace(",", "").replace("\uff0c", "")
    if value in EMPTY:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(\u4e07|\u4ebf)?", value)
    if not match:
        raise ValueError("\u4e0d\u662f\u6570\u5b57")
    number = Decimal(match[1]) * {None: 1, "\u4e07": 10000, "\u4ebf": 100000000}[match[2]]
    if number > 9223372036854775807 or number != number.to_integral_value():
        raise ValueError("\u5fc5\u987b\u4e3a\u6709\u6548\u8303\u56f4\u5185\u7684\u975e\u8d1f\u6574\u6570")
    return int(number)


def match_columns(headers, aliases):
    mapping = {}
    for field, names in aliases.items():
        for name in names:
            found = next((h for h in headers if h.strip() == name), None)
            if found is None:
                found = next((h for h in headers if name in h and "\u7387" not in h), None)
            if found is not None:
                mapping[field] = found
                break
    return mapping


def validate_csv(data, aliases):
    text = decode_csv(data)
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect=dialect, strict=True)
    errors, accepted = [], []
    total = 0
    headers = []
    try:
        headers = next(reader, [])
        mapping = match_columns(headers, aliases)
        required = ("title", "published_at", "view_count")
        for field in required:
            if field not in mapping:
                errors.append({"row": 1, "column": aliases[field][0], "reason": "\u7f3a\u5c11\u5fc5\u586b\u5217"})
        if len(set(headers)) != len(headers):
            errors.append({"row": 1, "column": "\u8868\u5934", "reason": "\u5217\u540d\u91cd\u590d"})
        header_invalid = bool(errors)
        for cells in reader:
            if not any(v.strip() for v in cells):
                continue
            total += 1
            line = reader.line_num
            start = len(errors)
            if len(cells) != len(headers):
                errors.append({"row": line, "column": "\u6574\u884c", "reason": "\u5217\u6570\u4e0e\u8868\u5934\u4e0d\u4e00\u81f4"})
                continue
            row = dict(zip(headers, cells))
            for field, column in mapping.items():
                value = row[column].strip()
                if field in required and value in EMPTY:
                    errors.append({"row": line, "column": column, "reason": "\u5fc5\u586b\u503c\u4e3a\u7a7a"})
                elif field == "published_at" and value:
                    try:
                        parse_date(value)
                    except ValueError:
                        errors.append({"row": line, "column": column, "reason": "\u65e0\u6cd5\u89e3\u6790\u65f6\u95f4"})
                elif field.endswith("_count") or field == "interaction_total":
                    try:
                        parse_count(value)
                    except ValueError as exc:
                        errors.append({"row": line, "column": column, "reason": str(exc)})
            if len(errors) == start and not header_invalid:
                accepted.append(cells)
    except csv.Error:
        errors.append({"row": reader.line_num, "column": "\u6574\u884c", "reason": "CSV \u683c\u5f0f\u4e0d\u6b63\u786e"})
        accepted = []
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(accepted)
    return {"total": total, "valid": len(accepted), "errors": errors}, output.getvalue()


def csv_download(rows):
    # Never export user-controlled cells as spreadsheet formulas.
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    for row in rows:
        writer.writerow(["'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else str(v) for v in row])
    return out.getvalue().encode("utf-8-sig")

