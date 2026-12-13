#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Core cleaning engine for csvfix-mcp (stdlib + pandas + openpyxl only).

Extracted from the `csvfix` CLI so the MCP server can ship as a single
self-contained package (uvx --from git+... installable).
"""
import csv as _csv
import os
import re

import pandas as pd

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "big5", "latin-1")
CURRENCY = "￥$€£¥\u00a0\u3000　" + " \t"
MOJIBAKE = ("锟斤拷", "Ã¤", "Ã©", "ï¿½", "______")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def repair_mojibake(s):
    """Reverse CJK text once decoded with latin-1/cp1252 (姓名 -> ÐÕÃû)."""
    if not isinstance(s, str) or not s:
        return s
    if CJK_RE.search(s):
        return s  # already contains CJK
    if not any("\u0080" <= c <= "\u00ff" for c in s):
        return s  # pure ASCII
    for src in ("latin-1", "cp1252"):
        try:
            b = s.encode(src)
        except (UnicodeEncodeError, UnicodeError):
            continue
        for dst in ("gb18030", "big5", "utf-8"):
            try:
                t = b.decode(dst)
            except (UnicodeDecodeError, UnicodeError):
                continue
            cjk = len(CJK_RE.findall(t))
            alpha = sum(1 for c in t if c.isalpha() or c.isdigit())
            if cjk >= 1 and cjk / max(1, alpha) >= 0.6:
                return t
    return s

KEEP_TEXT = re.compile(
    r"电话|手机|phone|mobile|tel|邮编|zip|postal|身份证|id|编号|code|账号|卡号|card",
    re.I,
)
DATE_LIKE = re.compile(r"^(\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2})|(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})$")


# ---------------------------------------------------------------- reading
def read_csv_any(path):
    """Decode a CSV with the first encoding that works, one row per line."""
    last, text, used = None, None, None
    for enc in ENCODINGS:
        try:
            with open(path, encoding=enc) as f:
                text = f.read()
            used = enc
            break
        except (UnicodeDecodeError, UnicodeError) as e:  # pragma: no cover
            last = e
    if text is None:
        raise RuntimeError(f"cannot decode {path}: {last}")
    rows, blank = [], 0
    for r in _csv.reader(text.splitlines()):
        if any(c.strip() for c in r):
            rows.append(r)
        else:
            blank += 1
    width = max((len(r) for r in rows), default=0)
    # a row with fewer/more fields than the modal width means unquoted commas
    from collections import Counter

    modal = Counter(len(r) for r in rows).most_common(1)[0][0] if rows else 0
    ragged = sum(1 for r in rows if len(r) != modal)
    padded = [r + [None] * (width - len(r)) for r in rows]
    return pd.DataFrame(padded, dtype=object), used, blank, ragged


def read_any(path):
    """Read CSV or Excel into (raw DataFrame with header=None, meta dict)."""
    low = path.lower()
    if low.endswith((".xlsx", ".xlsm", ".xls")):
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True)
        xl = pd.ExcelFile(path)
        raw = pd.read_excel(xl, sheet_name=xl.sheet_names[0], header=None, dtype=object)
        raw = unmerge(raw, list(wb[xl.sheet_names[0]].merged_cells.ranges))
        return raw, {"encoding": None, "delimiter": "excel:" + xl.sheet_names[0],
                     "blank_rows": int(raw.isna().all(axis=1).sum()), "ragged_rows": 0}
    raw, enc, blank, ragged = read_csv_any(path)
    return raw, {"encoding": enc, "delimiter": guess_delimiter(path, enc),
                 "blank_rows": blank, "ragged_rows": ragged}


def guess_delimiter(path, enc):
    sample = ""
    try:
        with open(path, encoding=enc) as f:
            sample = f.read(8192)
    except Exception:
        return ","
    line = next((ln for ln in sample.splitlines() if ln.strip()), "")
    counts = {d: line.count(d) for d in [",", ";", "\t", "|"]}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


# ---------------------------------------------------------------- shaping
def unmerge(df, merged_ranges):
    """Propagate merged-cell values (value lives in the top-left cell)."""
    for rng in merged_ranges:
        r0, c0 = rng.min_row - 1, rng.min_col - 1
        if r0 >= len(df) or c0 >= df.shape[1]:
            continue
        val = df.iat[r0, c0]
        for r in range(r0, min(rng.max_row, len(df))):
            for c in range(c0, min(rng.max_col, df.shape[1])):
                df.iat[r, c] = val
    return df


def find_header(df, max_scan=25):
    """Score candidate header rows: many non-empty text cells, no duplicates."""
    best_i, best_score = 0, -1.0
    limit = min(max_scan, len(df))
    for i in range(limit):
        row = df.iloc[i]
        vals = [str(v).strip() for v in row if str(v).strip() not in ("", "nan", "None")]
        if len(vals) < 2:
            continue
        head_like = sum(1 for v in vals if not re.fullmatch(r"[-+]?[\d,\.%]+", v))
        uniq = len(set(vals)) / len(vals)
        short = sum(1 for v in vals if len(v) <= 40) / len(vals)
        score = len(vals) * 0.5 + head_like + uniq * 2 + short
        if score > best_score:
            best_i, best_score = i, score
    return best_i


def norm_cols(cols):
    out, seen = [], {}
    for c in cols:
        name = re.sub(r"\s+", " ", str(c)).strip()
        if not name or name.lower() == "nan":
            name = "col"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def to_number(v):
    if not isinstance(v, str):
        return v
    s = v.strip().strip(CURRENCY).replace(",", "").replace("，", "")
    s = s.replace("％", "%")
    if re.fullmatch(r"[-+]?\d+(\.\d+)?%", s):
        try:
            return float(s.rstrip("%")) / 100.0
        except ValueError:
            return v
    if re.fullmatch(r"[-+]?\d+(\.\d+)?", s):
        try:
            f = float(s)
            return int(f) if f.is_integer() and abs(f) < 1e15 else f
        except ValueError:
            return v
    return v.strip()


def coerce(df):
    """Convert numeric-looking text columns to numbers when it is safe (>80%)."""
    for col in df.columns:
        if KEEP_TEXT.search(str(col)):
            df[col] = df[col].map(lambda x: None if x is None else str(x).strip())
            continue
        s = df[col]
        non_empty = s.map(lambda x: str(x).strip() not in ("", "nan", "None", "-"))
        n = int(non_empty.sum())
        if n < 2:
            continue
        cand = s.where(non_empty).map(to_number)
        # never turn IDs like 001 / 000123 into numbers: the zeros are data
        if any(isinstance(x, str) and re.fullmatch(r"0\d+", x.strip())
               for x in s.where(non_empty).tolist()):
            df[col] = s.where(non_empty, None).map(
                lambda x: x.strip() if isinstance(x, str) else x)
            continue
        ok = cand.map(lambda x: isinstance(x, (int, float))).sum()
        if ok / max(n, 1) >= 0.8:
            df[col] = cand.where(non_empty, None)
    return df


def clean_frame(raw, dedupe=True):
    """raw: DataFrame read with header=None -> (clean_df, stats dict)."""
    stats = {"rows_in": 0, "rows_out": 0, "blank_rows": 0, "dup_rows": 0, "cols": 0}
    df = raw.copy().dropna(axis=1, how="all")
    stats["blank_rows"] = int(df.isna().all(axis=1).sum())
    df = df.dropna(how="all")
    stats["rows_in"] = len(df)
    if df.empty:
        return df, stats

    h = find_header(df)
    header = [repair_mojibake(str(v).strip()) for v in df.iloc[h]]
    body = df.iloc[h + 1:].reset_index(drop=True)

    keep = [c for c in body.columns if str(header[c]) not in ("", "nan", "None")
            or body[c].astype(str).str.strip().replace({"nan": ""}).ne("").any()]
    body = body[keep]
    header = [header[c] for c in keep]
    body.columns = norm_cols(header)

    hdr_norm = [str(c).strip() for c in body.columns]
    need = max(2, len(hdr_norm) - 1)

    def _is_repeat(row):
        vals = [str(v).strip() for v in row.tolist()]
        return sum(1 for a, b in zip(vals, hdr_norm) if a == b) >= need

    if len(body):
        body = body[~body.apply(_is_repeat, axis=1)]

    fixed = [0]

    def _fix(x):
        if isinstance(x, str):
            x0 = x.strip()
            y = repair_mojibake(x0)
            if y != x0:
                fixed[0] += 1
            return y
        return x

    body = body.map(_fix)
    stats["moji_fixed"] = fixed[0]
    body = body.replace({"": None, "nan": None, "None": None, "-": None})
    body = body.dropna(how="all")

    stats["dup_rows"] = int(body.duplicated().sum())
    if dedupe:
        body = body.drop_duplicates()

    body = coerce(body)
    stats["rows_out"] = len(body)
    stats["cols"] = body.shape[1]
    return body.reset_index(drop=True), stats


# ---------------------------------------------------------------- profiling
def _col_issues(name, s):
    """Return human-readable data-quality warnings for one column."""
    out = []
    vals = [v for v in s.tolist() if str(v).strip() not in ("", "None", "nan")]
    if not vals:
        return ["all empty"], "empty"
    kinds = set()
    for v in vals:
        if isinstance(v, bool):
            kinds.add("bool")
        elif isinstance(v, (int, float)):
            kinds.add("number")
        elif DATE_LIKE.match(str(v).strip()):
            kinds.add("date")
        else:
            kinds.add("text")
    if len(kinds) > 1:
        out.append("mixed types: " + "+".join(sorted(kinds)))
    longdigits = [v for v in vals if isinstance(v, str) and re.fullmatch(r"\d{16,}", v.strip())]
    if longdigits:
        out.append(f"{len(longdigits)} value(s) with 16+ digits (Excel may round them)")
    lead0 = [v for v in vals if isinstance(v, str) and re.fullmatch(r"0\d+", v.strip())
             and not KEEP_TEXT.search(name)]
    if lead0:
        out.append(f"{len(lead0)} value(s) with leading zeros lost as numbers")
    fw = [v for v in vals if isinstance(v, str) and re.search(r"[０-９]", v)]
    if fw:
        out.append(f"{len(fw)} value(s) use full-width digits")
    mb = [v for v in vals if isinstance(v, str) and any(m in v for m in MOJIBAKE)]
    if mb:
        out.append(f"{len(mb)} value(s) look like mojibake (wrong encoding round-trip)")
    if kinds == {"number"}:
        kind = "number"
    elif kinds == {"bool"}:
        kind = "bool"
    elif kinds == {"date"}:
        kind = "date"
    elif "number" in kinds:
        kind = "mixed"
    else:
        kind = "text"
    return out, kind


def profile_file(path):
    """Profile a CSV/Excel file without modifying it."""
    raw, meta = read_any(path)
    df, stats = clean_frame(raw, dedupe=False)
    cols = []
    for c in df.columns:
        issues, kind = _col_issues(str(c), df[c])
        sample = [str(v) for v in df[c].dropna().head(3).tolist()]
        cols.append({
            "name": str(c),
            "detected_type": kind,
            "nulls": int(df[c].isna().sum()),
            "sample": sample,
            "issues": issues,
        })
    file_issues = []
    if meta.get("blank_rows"):
        file_issues.append(f"{meta['blank_rows']} fully blank line(s) skipped")
    if meta.get("ragged_rows"):
        file_issues.append(
            f"{meta['ragged_rows']} row(s) have a different field count than the rest — "
            "usually unquoted commas or delimiters inside values (columns will be misaligned)")
    if stats["dup_rows"]:
        file_issues.append(f"{stats['dup_rows']} duplicate row(s)")
    dropped = stats["rows_in"] - stats["rows_out"]
    if dropped > 1 and dropped - stats["dup_rows"] > 1:
        file_issues.append("rows above the real header were dropped (title/notes rows)")
    return {
        "path": os.path.abspath(path),
        "encoding": meta.get("encoding"),
        "delimiter": meta.get("delimiter"),
        "rows": stats["rows_out"],
        "columns": stats["cols"],
        "file_issues": file_issues,
        "column_details": cols,
    }


# ---------------------------------------------------------------- outputs
def write_out(df, out_path, fmt):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    if fmt == "xlsx" or out_path.lower().endswith(".xlsx"):
        df.to_excel(out_path, index=False, engine="openpyxl")
    else:
        df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return out_path


def clean_file(path, out_path=None, dedupe=True, fmt="csv", report=True):
    raw, meta = read_any(path)
    df, stats = clean_frame(raw, dedupe=dedupe)
    base, _ = os.path.splitext(path)
    out_path = out_path or f"{base}_clean.{fmt}"
    write_out(df, out_path, fmt)
    result = {
        "input": os.path.abspath(path),
        "output": os.path.abspath(out_path),
        "encoding_in": meta.get("encoding"),
        "rows_in": stats["rows_in"],
        "rows_out": stats["rows_out"],
        "columns": stats["cols"],
        "duplicates_removed": stats["dup_rows"] if dedupe else 0,
        "duplicates_kept": 0 if dedupe else stats["dup_rows"],
        "column_names": [str(c) for c in df.columns][:40],
    }
    if report:
        rep = os.path.splitext(out_path)[0] + ".report.json"
        import json

        with open(rep, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        result["report"] = os.path.abspath(rep)
    return result


def merge_files(paths, out_path, key=None, fmt="csv"):
    """Align columns by name across files and concatenate."""
    frames, per_file = [], []
    for p in paths:
        raw, meta = read_any(p)
        df, stats = clean_frame(raw, dedupe=False)
        per_file.append({"file": os.path.basename(p), "rows": len(df), "columns": df.shape[1]})
        frames.append(df)
    if not frames:
        raise RuntimeError("no input files")
    merged = pd.concat(frames, ignore_index=True, sort=False)
    if key and key in merged.columns:
        merged = merged.drop_duplicates(subset=[key])
    else:
        merged = merged.drop_duplicates()
    write_out(merged, out_path, fmt)
    return {
        "output": os.path.abspath(out_path),
        "files": per_file,
        "rows_out": int(len(merged)),
        "columns": [str(c) for c in merged.columns],
        "dedupe_key": key or "(all columns)",
    }
