"""The example chain forwards a BLAST hit to UniProt only when it has an accession's shape."""

from examples import _run_chain


def test_an_accession_with_a_trailing_newline_is_not_forwarded() -> None:
    # Positive control: each alternative of the pattern, and a versioned id, pass.
    assert _run_chain._looks_like_uniprot("Q9LIV2")
    assert _run_chain._looks_like_uniprot("A0A022")
    assert _run_chain._looks_like_uniprot("Q9LIV2.1")
    # `$` would also match before a trailing newline, in either alternative.
    assert not _run_chain._looks_like_uniprot("Q9LIV2\n")
    assert not _run_chain._looks_like_uniprot("A0A022\n")
