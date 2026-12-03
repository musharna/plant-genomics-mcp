"""Tests for the shared locus-identifier validator (Wave B6).

The regex lives in ``validators.py`` so every backend boundary that
splices a locus into a URL path, query parameter, or string-formatted
body (Ensembl, KEGG, Gramene, Phytozome) can reject malformed input
identically. ``assert_valid_locus`` raises ``NotFoundError`` so the
existing MCP error contract is preserved.
"""

from __future__ import annotations

import pytest

from plant_genomics_mcp import validators
from plant_genomics_mcp.errors import NotFoundError


@pytest.mark.parametrize(
    "locus",
    [
        "AT1G01010",  # Arabidopsis
        "Os01g0100100",  # rice
        "Glyma.01G000100",  # soybean
        "Sobic.001G000100",  # sorghum
        "Zm00001d027231",  # maize
        "GRMZM2G083841",  # maize legacy
        "AC149818.2",  # accession with version dot
        "id_with_underscore",
        "id-with-hyphen",
    ],
)
def test_locus_re_accepts_real_world_identifiers(locus: str) -> None:
    assert validators.LOCUS_RE.match(locus) is not None, locus


@pytest.mark.parametrize(
    "locus",
    [
        "",  # empty string — must not silently pass
        "AT1G01010<x>",  # XML / HTML injection
        "AT1G01010;DROP",  # statement-injection shape
        "AT1G01010 OR 1=1",  # whitespace inside
        "AT1G01010\n",  # trailing newline
        "AT1G01010/extra",  # path-traversal flavor
        "AT1G01010%2F",  # url-encoded slash
        "AT1G 01010",  # internal space
        "../etc/passwd",  # classic path traversal
    ],
)
def test_locus_re_rejects_malformed_identifiers(locus: str) -> None:
    assert validators.LOCUS_RE.match(locus) is None, locus


@pytest.mark.parametrize("locus", [".", "..", "...", "-", "_", ".-_"])
def test_assert_valid_locus_rejects_punctuation_only(locus: str) -> None:
    """``LOCUS_RE`` alone accepts dot/punctuation-only values, but
    ``assert_valid_locus`` must reject them: a bare ``".."`` templated into a URL
    path collapses via RFC-3986 dot-segment removal to a different endpoint than
    intended (bug audit L1). A real locus always carries an identifier char."""
    with pytest.raises(NotFoundError, match="alphanumeric"):
        validators.assert_valid_locus(locus, backend="ensembl")


def test_assert_valid_locus_passes_through_for_clean_input() -> None:
    # No exception; the locus comes back in canonical case.
    assert validators.assert_valid_locus("AT1G01010", backend="ensembl") == "AT1G01010"


@pytest.mark.parametrize(
    "given,canonical",
    [
        # Audit 2026-09-22 M6/L7: AGI_RE is case-insensitive, so a lowercase
        # AGI passed validation and reached KEGG (case-sensitive: an ok answer
        # with no pathways) and AraGWAS (HTTP 500) as typed.
        ("at1g01010", "AT1G01010"),
        ("At3g52930.1", "AT3G52930.1"),
        # Positive control: non-AGI loci keep their conventional mixed case.
        ("Os01g0100100", "Os01g0100100"),
        ("Zm00001d027231", "Zm00001d027231"),
        ("Glyma.04G220900", "Glyma.04G220900"),
    ],
)
def test_validation_returns_the_canonical_spelling(given: str, canonical: str) -> None:
    assert validators.assert_valid_locus(given, backend="ensembl") == canonical


def test_assert_valid_locus_raises_notfound_with_backend_label() -> None:
    """Error message must name the backend so the caller learns which
    boundary rejected the input — same shape as phytozome's existing
    ``invalid locus`` raise so log greps stay consistent.
    """
    with pytest.raises(NotFoundError, match="invalid locus"):
        validators.assert_valid_locus("AT1G01010<x>", backend="ensembl")


def test_assert_valid_locus_includes_pattern_in_message() -> None:
    """Surfacing the regex helps the caller fix the input without
    digging into the source."""
    with pytest.raises(NotFoundError) as exc_info:
        validators.assert_valid_locus("bad value", backend="kegg")
    assert "kegg" in str(exc_info.value).lower()
    assert validators.LOCUS_RE.pattern in str(exc_info.value)


# ---- assert_valid_agi (Arabidopsis-only backends: AraGWAS, 1001 Genomes) ----


@pytest.mark.parametrize(
    "agi",
    ["AT1G01060", "AT5G67640", "ATCG00010", "ATMG00010", "AT1G01060.1", "at1g01060"],
)
def test_assert_valid_agi_accepts_real_agis(agi: str) -> None:
    assert validators.assert_valid_agi(agi, backend="AraGWAS") == agi.upper()


@pytest.mark.parametrize(
    "bad",
    [
        "AT1G0106",  # 4 digits — the typo that used to hit the upstream 500
        "AT6G01060",  # chromosome 6 doesn't exist
        "Os01g0100100",  # rice locus, not an AGI
        "AT1G01060/x",  # path metachar
        "",  # empty
        "AT1G01060\n",  # trailing newline (the \Z guard)
    ],
)
def test_assert_valid_agi_rejects_non_agis(bad: str) -> None:
    with pytest.raises(NotFoundError, match="AGI"):
        validators.assert_valid_agi(bad, backend="AraGWAS")


# ---- assert_no_path_metachars (VEP region / allele) ----


@pytest.mark.parametrize("value", ["1:10000-10000:1", "C", "A", "MT:100-200:-1", "AT"])
def test_assert_no_path_metachars_accepts_clean(value: str) -> None:
    assert validators.assert_no_path_metachars(value, field="region", backend="VEP") is None


@pytest.mark.parametrize("bad", ["1/2", "A C", "x?y", "a#b", "p&q", "%2F", ""])
def test_assert_no_path_metachars_rejects_metachars(bad: str) -> None:
    with pytest.raises(NotFoundError, match="region"):
        validators.assert_no_path_metachars(bad, field="region", backend="VEP")


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (".", r"'\.' or '\.\.' path segment"),
        ("..", r"'\.' or '\.\.' path segment"),
        ("\x00", "control character"),  # NUL
        ("1:5-5:1\x00", "control character"),
        ("A\x1b", "control character"),  # ESC: C0 but not \s
        ("A\x7f", "control character"),  # DEL
        ("A\x80", "control character"),  # C1
        ("A\x9f", "control character"),  # last C1
    ],
)
def test_assert_no_path_metachars_rejects_dot_segments_and_controls(bad: str, reason: str) -> None:
    """``.``/``..`` collapse under URL normalisation, so a VEP segment of
    ``..`` reached a different Ensembl endpoint; NUL, ESC, DEL and C1 are not
    ``\\s`` and passed into the path. Positive control, same test: values that
    only contain dots, and the characters either side of the control ranges,
    still pass."""
    for good in ("1:10000-10000:1", "...", "A.B", "A~", "A\xa1"):
        assert validators.assert_no_path_metachars(good, field="region", backend="VEP") is None
    with pytest.raises(NotFoundError, match=f"VEP: invalid region .*{reason}"):
        validators.assert_no_path_metachars(bad, field="region", backend="VEP")


# ---- ASCII digits only (``\d`` is every Unicode decimal digit on a str pattern) ----

_ARABIC_INDIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


@pytest.mark.parametrize(
    ("good", "bad"),
    [
        ("AT1G01060", "AT1G" + "01060".translate(_ARABIC_INDIC)),  # locus digits
        ("AT1G01060.1", "AT1G01060." + "1".translate(_ARABIC_INDIC)),  # transcript suffix
    ],
)
def test_agi_digits_are_ascii(good: str, bad: str) -> None:
    """``AT1G٠١٠٦٠`` passed ``AGI_RE`` and reached AraGWAS / 1001 Genomes."""
    assert validators.assert_valid_agi(good, backend="AraGWAS") == good  # positive control
    with pytest.raises(NotFoundError, match="AGI"):
        validators.assert_valid_agi(bad, backend="AraGWAS")


@pytest.mark.parametrize(
    ("good", "bad"),
    [
        ("MA0570.1", "MA" + "0570".translate(_ARABIC_INDIC) + ".1"),  # matrix digits
        ("MA0570.1", "MA0570." + "1".translate(_ARABIC_INDIC)),  # version
    ],
)
def test_jaspar_matrix_digits_are_ascii(good: str, bad: str) -> None:
    validators.assert_valid_jaspar_matrix_id(good, backend="JASPAR")  # positive control
    with pytest.raises(NotFoundError, match="invalid matrix id"):
        validators.assert_valid_jaspar_matrix_id(bad, backend="JASPAR")
