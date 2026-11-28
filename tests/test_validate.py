from trybedesk.validate import parse_csv_lenient, parse_ts, sums_match, validate_transactions


def row(**kw):
    base = dict(id="T1", reference="R1", customer_ref="C1", direction="debit", amount=10, currency="USD",
                created_at="2026-11-20T10:00:00Z")
    base.update(kw)
    return base


def kinds(issues):
    return {i.kind for i in issues}


def test_impossible_dates_are_not_dates():
    for bad in ("2026-13-07", "2026-11-31", "2026-02-30", "not a date", ""):
        assert parse_ts(bad) is None
    assert parse_ts("2026-11-28T09:00:00Z") is not None


def test_invalid_and_future_dates_quarantined():
    valid, issues = validate_transactions([row(created_at="2026-13-07"), row(id="T2", created_at="2031-01-01T00:00:00Z")])
    assert valid == [] and kinds(issues) == {"invalid_date", "future_date"}


def test_duplicate_ids_trusted_neither():
    valid, issues = validate_transactions([row(), row(amount=99)])
    assert valid == [] and kinds(issues) == {"duplicate_id"}


def test_impossible_and_missing_values():
    valid, issues = validate_transactions([row(amount=9999999999), row(id="T2", amount=-5), row(id="T3", reference=None)])
    assert valid == [] and kinds(issues) == {"impossible_value", "missing_field"}


def test_good_row_passes():
    valid, issues = validate_transactions([row()])
    assert len(valid) == 1 and not issues


def test_csv_lenient_skips_bad_lines():
    text = 'id,date,amount\nA1,2026-11-01,10.00\nA2,"2026-11-02,5.00\nA3;2026-11-03;7.00\nA4,2026-11-04,3.00\n'
    rows, issues = parse_csv_lenient(text)
    assert [r["id"] for r in rows] == ["A1", "A4"]
    assert len(issues) == 2 and kinds(issues) == {"malformed_row"}


def test_totals():
    assert sums_match([10.0, 20.0], 30.0)
    assert not sums_match([80.70], 94.20)
