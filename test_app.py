from decimal import Decimal

import app


def check_csv(text: str):
    df, delimiter = app.read_billing_csv(text.encode("utf-8"))
    return app.check_invoices(df, "," if delimiter == ";" else "."), delimiter


def test_required_example_overcharge():
    """€1,000 base + 600 units × €0.50 = €1,300 expected; €1,800 invoiced = €500 overcharge."""
    row = {"invoice_id": "INV-1", "base_fee": "1000", "extra_units": "600",
           "unit_price": "0.50", "invoiced_amount": "1800"}
    result = app.check_row(row)
    assert result["expected_amount"] == Decimal("1300.00")
    assert result["difference"] == Decimal("500.00")
    assert result["status"] == app.STATUS_OVER


def test_comma_csv():
    results, delim = check_csv(
        "invoice_id,base_fee,extra_units,unit_price,invoiced_amount\n"
        "INV-1,1000,600,0.50,1800\n"
        "INV-2,1000,600,0.50,1300\n"
        "INV-3,1000,600,0.50,1200\n"
    )
    assert delim == ","
    assert list(results["status"]) == [app.STATUS_OVER, app.STATUS_OK, app.STATUS_UNDER]
    assert list(results["difference"]) == [Decimal("500.00"), Decimal("0.00"), Decimal("-100.00")]


def test_semicolon_csv_with_decimal_comma_and_bom():
    text = ("﻿invoice_id;base_fee;extra_units;unit_price;invoiced_amount\n"
            "INV-1;1.000,00;600;0,50;1.800,00\n")
    results, delim = check_csv(text)
    assert delim == ";"
    assert results.loc[0, "expected_amount"] == Decimal("1300.00")
    assert results.loc[0, "difference"] == Decimal("500.00")
    assert results.loc[0, "status"] == app.STATUS_OVER


SEMI_HEADER = "invoice_id;base_fee;extra_units;unit_price;invoiced_amount\n"


def test_semicolon_csv_with_decimal_point_price():
    """The reported bug: 0.50 in a semicolon file must be fifty cents, not 50."""
    results, delim = check_csv(SEMI_HEADER + "INV-001;1000;600;0.50;1800\n")
    assert delim == ";"
    row = results.iloc[0]
    assert row["expected_amount"] == Decimal("1300.00")
    assert row["difference"] == Decimal("500.00")
    assert row["status"] == app.STATUS_OVER


def test_semicolon_csv_with_decimal_comma_price():
    results, _ = check_csv(SEMI_HEADER + "INV-001;1000;600;0,50;1800\n")
    row = results.iloc[0]
    assert row["expected_amount"] == Decimal("1300.00")
    assert row["difference"] == Decimal("500.00")
    assert row["status"] == app.STATUS_OVER


def test_semicolon_csv_blank_and_zero_usage():
    results, _ = check_csv(
        SEMI_HEADER
        + "INV-001;1000;;0.50;1800\n"
        + "INV-002;1000;0;0,50;1000\n"
    )
    missing, zero = results.iloc[0], results.iloc[1]
    assert missing["status"] == app.STATUS_MISSING_USAGE
    assert missing["expected_amount"] is None and missing["difference"] is None
    assert zero["status"] == app.STATUS_OK
    assert zero["expected_amount"] == Decimal("1000.00")


def test_parse_number_formats():
    p = app.parse_number
    for sep in (",", "."):
        assert p("0.50", sep) == Decimal("0.50")
        assert p("0,50", sep) == Decimal("0.50")
        assert p("0.125", sep) == Decimal("0.125")
        assert p("1.000,50", sep) == Decimal("1000.50")
        assert p("1,000.50", sep) == Decimal("1000.50")
        assert p("1.000.000", sep) == Decimal("1000000")
        assert p("€ 1 300,00", sep) == Decimal("1300.00")
        assert p("1800", sep) == Decimal("1800")
        assert p("", sep) is None
    # Ambiguous three-digit group follows the file convention.
    assert p("1.800", ",") == Decimal("1800")   # semicolon file: '.' is thousands
    assert p("1,800", ".") == Decimal("1800")   # comma file: ',' is thousands


def test_blank_usage_is_missing_and_zero_usage_is_valid():
    results, _ = check_csv(
        "invoice_id,base_fee,extra_units,unit_price,invoiced_amount\n"
        "INV-1,1000,,0.50,1800\n"
        "INV-2,1000,0,0.50,1000\n"
    )
    missing, zero = results.iloc[0], results.iloc[1]
    assert missing["status"] == app.STATUS_MISSING_USAGE
    assert missing["expected_amount"] is None and missing["difference"] is None
    assert missing["invoiced_amount"] == Decimal("1800")
    assert zero["status"] == app.STATUS_OK
    assert zero["expected_amount"] == Decimal("1000.00")


def test_flagged_csv_contains_only_review_rows():
    results, delim = check_csv(
        "invoice_id,base_fee,extra_units,unit_price,invoiced_amount\n"
        "INV-1,1000,600,0.50,1800\n"
        "INV-2,1000,600,0.50,1300\n"
        "INV-3,1000,,0.50,1300\n"
    )
    out = app.flagged_csv(results, delim).decode("utf-8-sig")
    assert "INV-1" in out and "INV-3" in out and "INV-2" not in out
    assert "1300.00,1800.00,500.00,Overcharge" in out


def test_missing_column_is_reported():
    try:
        app.read_billing_csv(b"invoice_id,base_fee\nINV-1,1000\n")
    except ValueError as exc:
        assert "extra_units" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_non_numeric_value_is_invalid():
    results, _ = check_csv(
        "invoice_id,base_fee,extra_units,unit_price,invoiced_amount\n"
        "INV-1,abc,600,0.50,1800\n"
    )
    assert results.loc[0, "status"] == app.STATUS_INVALID
