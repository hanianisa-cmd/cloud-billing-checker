"""Cloud Billing Checker — compare invoiced amounts against expected charges.

Expected invoice = base_fee + extra_units x unit_price

Run with:  streamlit run app.py
"""

from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import pandas as pd

REQUIRED_COLUMNS = ["invoice_id", "base_fee", "extra_units", "unit_price", "invoiced_amount"]

STATUS_OK = "OK"
STATUS_OVER = "Overcharge"
STATUS_UNDER = "Undercharge"
STATUS_MISSING_USAGE = "Missing usage"
STATUS_INVALID = "Invalid data"

CENT = Decimal("0.01")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def decode_bytes(raw: bytes) -> str:
    """Decode an uploaded file. Excel exports are often UTF-8 with BOM or cp1252/cp1250."""
    for encoding in ("utf-8-sig", "cp1252", "cp1250"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def detect_delimiter(text: str) -> str:
    """Pick ',' or ';' by counting them in the header line."""
    header = next((line for line in text.splitlines() if line.strip()), "")
    return ";" if header.count(";") > header.count(",") else ","


def _normalise_separators(text: str, decimal_sep: str) -> str:
    """Rewrite a number so '.' is the decimal mark and there are no thousands separators.

    Works out each value's decimal mark from the value itself, so both "0.50" and
    "0,50" mean fifty cents whatever the file's separator is:
      * both '.' and ',' present  -> the last one is the decimal mark ("1.000,50", "1,000.50")
      * one mark used repeatedly  -> thousands separators ("1.000.000")
      * one mark used once        -> decimal mark ("0.50", "0,50", "1300.5"), except when
        it is followed by exactly three digits after a non-zero integer part ("1.000",
        "1,000"). That case is genuinely ambiguous, so the file's convention decides:
        `decimal_sep` is the mark treated as decimal (',' for semicolon files).
    """
    has_dot, has_comma = "." in text, "," in text
    if has_dot and has_comma:
        decimal = "." if text.rfind(".") > text.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        return text.replace(thousands, "").replace(decimal, ".")
    if not (has_dot or has_comma):
        return text

    mark = "." if has_dot else ","
    parts = text.split(mark)
    if len(parts) > 2:  # repeated mark -> thousands grouping
        if not all(len(p) == 3 and p.isdigit() for p in parts[1:]):
            raise ValueError(f"unclear number format: {text!r}")
        return "".join(parts)

    integer, fraction = parts
    integer_digits = integer.lstrip("+-")
    looks_like_thousands = (
        len(fraction) == 3 and fraction.isdigit()
        and integer_digits.isdigit() and 1 <= len(integer_digits) <= 3
        and integer_digits != "0"
    )
    if looks_like_thousands and mark != decimal_sep:
        return integer + fraction
    return integer + "." + fraction


def parse_number(value, decimal_sep: str = ".") -> Decimal | None:
    """Turn a cell into a Decimal. Returns None for blanks; raises ValueError if unparseable.

    Both "0.50" and "0,50" parse as 0.50 in any file. `decimal_sep` only settles the
    ambiguous "1.000" / "1,000" case (see _normalise_separators).
    """
    if value is None:
        return None
    text = str(value).strip()
    if text == "" or text.lower() == "nan":
        return None
    for token in ("€", "EUR", "eur", " ", " ", " ", "'"):
        text = text.replace(token, "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    text = _normalise_separators(text, decimal_sep)
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    if not number.is_finite():
        raise ValueError(f"not a number: {value!r}")
    return -number if negative else number


def read_billing_csv(raw: bytes) -> tuple[pd.DataFrame, str]:
    """Read the uploaded CSV as text columns. Returns (dataframe, delimiter)."""
    text = decode_bytes(raw)
    delimiter = detect_delimiter(text)
    df = pd.read_csv(
        io.StringIO(text),
        sep=delimiter,
        dtype=str,
        keep_default_na=False,
        skip_blank_lines=True,
    )
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            "Missing required column(s): " + ", ".join(missing)
            + f". Found: {', '.join(df.columns) or 'none'}."
        )
    # Drop rows that are completely empty (Excel sometimes exports trailing ;;;; lines).
    df = df[~(df[REQUIRED_COLUMNS].apply(lambda col: col.str.strip()) == "").all(axis=1)]
    return df.reset_index(drop=True), delimiter


# --------------------------------------------------------------------------- #
# Checking
# --------------------------------------------------------------------------- #
def expected_amount(base_fee: Decimal, extra_units: Decimal, unit_price: Decimal) -> Decimal:
    """base_fee + extra_units x unit_price, rounded to the cent."""
    return (base_fee + extra_units * unit_price).quantize(CENT, rounding=ROUND_HALF_UP)


def check_row(row: dict, decimal_sep: str = ".") -> dict:
    """Check one invoice. Difference = invoiced - expected (positive means overcharge)."""
    result = {
        "invoice_id": str(row.get("invoice_id", "")).strip(),
        "expected_amount": None,
        "invoiced_amount": None,
        "difference": None,
        "status": STATUS_OK,
        "note": "",
    }

    problems = []
    values = {}
    for field in ("base_fee", "extra_units", "unit_price", "invoiced_amount"):
        try:
            values[field] = parse_number(row.get(field), decimal_sep)
        except ValueError:
            values[field] = None
            problems.append(f"{field} is not a number")

    result["invoiced_amount"] = values["invoiced_amount"]

    raw_usage = row.get("extra_units")
    usage_blank = raw_usage is None or str(raw_usage).strip() in ("", "nan")
    if usage_blank:
        result["status"] = STATUS_MISSING_USAGE
        result["note"] = "extra_units is blank"
        return result

    for field in ("base_fee", "unit_price", "invoiced_amount"):
        if values[field] is None and not any(p.startswith(field) for p in problems):
            problems.append(f"{field} is blank")
    if not result["invoice_id"]:
        problems.append("invoice_id is blank")
    if values["extra_units"] is not None and values["extra_units"] < 0:
        problems.append("extra_units is negative")

    if any(values[f] is None for f in ("base_fee", "extra_units", "unit_price")):
        result["status"] = STATUS_INVALID
        result["note"] = "; ".join(problems)
        return result

    expected = expected_amount(values["base_fee"], values["extra_units"], values["unit_price"])
    result["expected_amount"] = expected

    if values["invoiced_amount"] is None:
        result["status"] = STATUS_INVALID
        result["note"] = "; ".join(problems)
        return result

    difference = (values["invoiced_amount"] - expected).quantize(CENT, rounding=ROUND_HALF_UP)
    result["difference"] = difference
    if difference > 0:
        result["status"] = STATUS_OVER
    elif difference < 0:
        result["status"] = STATUS_UNDER
    if problems:
        result["status"] = STATUS_INVALID if result["status"] == STATUS_OK else result["status"]
    result["note"] = "; ".join(problems)
    return result


def check_invoices(df: pd.DataFrame, decimal_sep: str = ".") -> pd.DataFrame:
    rows = [check_row(r, decimal_sep) for r in df.to_dict(orient="records")]
    out = pd.DataFrame(
        rows,
        columns=["invoice_id", "expected_amount", "invoiced_amount", "difference", "status", "note"],
    )
    out["needs_review"] = out["status"] != STATUS_OK
    return out


def flagged_csv(results: pd.DataFrame, delimiter: str = ",") -> bytes:
    """CSV of rows needing review, in the same delimiter / decimal style as the upload."""
    flagged = results[results["needs_review"]].drop(columns=["needs_review"])
    decimal_sep = "," if delimiter == ";" else "."

    def fmt(value):
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return ""
        text = f"{Decimal(value):.2f}"
        return text.replace(".", ",") if decimal_sep == "," else text

    flagged = flagged.copy()
    for col in ("expected_amount", "invoiced_amount", "difference"):
        flagged[col] = flagged[col].map(fmt)
    # utf-8-sig so Excel opens it with the right encoding.
    return flagged.to_csv(index=False, sep=delimiter).encode("utf-8-sig")


# --------------------------------------------------------------------------- #
# Streamlit UI
# --------------------------------------------------------------------------- #
def _to_float(value):
    return None if value is None else float(value)


def main() -> None:
    import streamlit as st

    st.set_page_config(page_title="Cloud Billing Checker", page_icon="🧾", layout="wide")
    st.title("Cloud Billing Checker")
    st.caption(
        "Expected invoice = base_fee + extra_units × unit_price. "
        "Upload a comma- or semicolon-separated CSV with columns: "
        + ", ".join(f"`{c}`" for c in REQUIRED_COLUMNS)
    )

    upload = st.file_uploader("Upload billing CSV", type=["csv", "txt"])
    if upload is None:
        st.info("Upload a CSV exported from Excel to get started.")
        return

    try:
        raw_df, delimiter = read_billing_csv(upload.getvalue())
    except Exception as exc:  # show any parse problem to the user
        st.error(f"Couldn't read that file: {exc}")
        return

    decimal_sep = "," if delimiter == ";" else "."
    results = check_invoices(raw_df, decimal_sep)
    st.caption(
        f"Detected separator: `{delimiter}` · decimal mark: `{decimal_sep}` · {len(results)} invoices"
    )

    counts = results["status"].value_counts()
    over_total = results.loc[results["status"] == STATUS_OVER, "difference"].sum()
    under_total = results.loc[results["status"] == STATUS_UNDER, "difference"].sum()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("OK", int(counts.get(STATUS_OK, 0)))
    c2.metric("Overcharges", int(counts.get(STATUS_OVER, 0)), f"€{float(over_total or 0):,.2f}",
              delta_color="inverse")
    c3.metric("Undercharges", int(counts.get(STATUS_UNDER, 0)), f"€{float(under_total or 0):,.2f}",
              delta_color="inverse")
    c4.metric("Missing usage / invalid",
              int(counts.get(STATUS_MISSING_USAGE, 0) + counts.get(STATUS_INVALID, 0)))

    needs_review_only = st.toggle("Needs review only", value=False,
                                  help="Show only overcharges, undercharges, missing usage and invalid rows.")
    view = results[results["needs_review"]] if needs_review_only else results

    display = view.drop(columns=["needs_review"]).copy()
    for col in ("expected_amount", "invoiced_amount", "difference"):
        display[col] = display[col].map(_to_float)

    def highlight(row):
        colors = {
            STATUS_OVER: "background-color: rgba(220, 38, 38, 0.15)",
            STATUS_UNDER: "background-color: rgba(234, 179, 8, 0.18)",
            STATUS_MISSING_USAGE: "background-color: rgba(59, 130, 246, 0.15)",
            STATUS_INVALID: "background-color: rgba(107, 114, 128, 0.18)",
        }
        style = colors.get(row["status"], "")
        return [style] * len(row)

    st.dataframe(
        display.style.apply(highlight, axis=1),
        hide_index=True,
        use_container_width=True,
        column_config={
            "invoice_id": "Invoice ID",
            "expected_amount": st.column_config.NumberColumn("Expected", format="€%.2f"),
            "invoiced_amount": st.column_config.NumberColumn("Invoiced", format="€%.2f"),
            "difference": st.column_config.NumberColumn(
                "Difference", format="€%.2f", help="Invoiced − expected. Positive = overcharge."),
            "status": "Status",
            "note": "Note",
        },
    )

    flagged_count = int(results["needs_review"].sum())
    st.download_button(
        f"Download flagged rows ({flagged_count})",
        data=flagged_csv(results, delimiter),
        file_name="flagged_invoices.csv",
        mime="text/csv",
        disabled=flagged_count == 0,
    )


if __name__ == "__main__":
    main()
