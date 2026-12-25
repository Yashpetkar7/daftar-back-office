"""Rule 4 (GTIN check digits) and the one money rule."""
from decimal import Decimal

from hypothesis import given, settings, strategies as st

from daftar.common import gtin_valid, make_gtin, money, normalise_digits, parse_date_text, to_arabic_digits

bodies = st.text(alphabet="0123456789", min_size=12, max_size=12)


@settings(max_examples=500)
@given(bodies)
def test_made_gtins_are_valid(b):
    assert gtin_valid(make_gtin(b))


@settings(max_examples=500)
@given(bodies, st.integers(0, 12), st.integers(1, 9))
def test_one_wrong_digit_is_caught(b, pos, delta):
    g = make_gtin(b)
    bad = g[:pos] + str((int(g[pos]) + delta) % 10) + g[pos + 1:]
    assert not gtin_valid(bad)


@given(st.text(max_size=20))
def test_gtin_never_crashes(s):
    assert gtin_valid(s) in (True, False)


@settings(max_examples=300)
@given(st.decimals(min_value=-10**9, max_value=10**9, allow_nan=False, allow_infinity=False))
def test_money_is_two_places_and_close(d):
    m = money(d)
    assert m.as_tuple().exponent == -2
    assert abs(m - d) <= Decimal("0.005")


def test_money_rejects_nan():
    import pytest
    for bad in ("NaN", "inf", "abc", None):
        with pytest.raises(ValueError):
            money(bad)


@given(st.integers(0, 10**9))
def test_arabic_digits_round_trip(n):
    assert normalise_digits(to_arabic_digits(str(n))) == str(n)


def test_dates_in_many_forms():
    assert parse_date_text("12 نوفمبر 2026")[0].isoformat() == "2026-11-12"
    assert parse_date_text("٠٣/١١/٢٠٢٦")[0].isoformat() == "2026-11-03"
    assert parse_date_text("29-Nov-2026")[0].isoformat() == "2026-11-29"
    assert parse_date_text("2026-01-05")[0].isoformat() == "2026-01-05"
