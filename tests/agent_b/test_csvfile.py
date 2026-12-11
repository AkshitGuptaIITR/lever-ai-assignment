from __future__ import annotations

import pytest

from agents.agent_b.csvfile import CsvError, parse_csv_text, read_csv


def test_real_inventory_csv_line_numbers_and_counts(csv_file):
    # findings.md: line 1 entity, 2 comment, 3 header, 4-37 data (34 rows), mixed LF and CRLF.
    assert csv_file.entity_path == "Root > Acme > India > Engineering"
    assert len(csv_file.rows) == 34
    assert csv_file.rows[0].line == 4 and csv_file.rows[-1].line == 37
    by_line = {r.line: r for r in csv_file.rows}
    assert by_line[24].serial == "SN10"
    assert by_line[25].state is None  # blank required State*
    assert by_line[29].asset_name is None and by_line[29].user == "kiran.naidu"
    assert by_line[27].location == "Berlin Office"


def test_mixed_line_endings_keep_physical_line_numbers():
    raw = b"# Entity: A > B\n# comment\nSerial*,Asset name,Location,User,State*,Notes\r\nS1,n1,,,Certified,\r\nS2,n2,,,In use,\r\n"
    f = parse_csv_text(raw)
    assert [(r.line, r.serial) for r in f.rows] == [(4, "S1"), (5, "S2")]


def test_lone_cr_and_unicode_separators_do_not_shift_lines():
    raw = "# Entity: A\nSerial*,State*\nS1,Certified\rS2,In use\nS3 x,In use\n".encode()
    f = parse_csv_text(raw)
    assert [r.line for r in f.rows] == [3, 4, 5]
    assert f.rows[2].serial == "S3 x"


def test_blank_cells_are_none_and_outer_whitespace_stripped():
    f = parse_csv_text(b"# Entity: A\nSerial*,Asset name,Location,User,State*,Notes\n  S1 ,   ,,\t,Certified,\n")
    r = f.rows[0]
    assert (r.serial, r.asset_name, r.location, r.user, r.state, r.notes) == ("S1", None, None, None, "Certified", None)


def test_blank_lines_are_skipped_but_counted():
    f = parse_csv_text(b"# Entity: A\nSerial*,State*\n\nS1,Certified\n,\nS2,In use\n")
    assert [r.line for r in f.rows] == [4, 6]


def test_short_row_pads_blank():
    f = parse_csv_text(b"# Entity: A\nSerial*,Asset name,Location,User,State*,Notes\nS1,n\n")
    assert f.rows[0].state is None and f.rows[0].asset_name == "n"


def test_bom_is_accepted_and_sha_is_of_the_bytes_with_the_bom_kept():
    raw = b"\xef\xbb\xbf# Entity: A\nSerial*,State*\nS1,Certified\n"
    f = parse_csv_text(raw)
    assert f.entity_path == "A"
    import hashlib

    assert f.sha256 == hashlib.sha256(raw).hexdigest()  # LF only, so identical to the raw-byte hash


def test_sha_does_not_depend_on_the_line_ending_style():
    # The same committed file is LF, CRLF or mixed depending on core.autocrlf; the run id must not change with it.
    lf = b"# Entity: A\nSerial*,State*\nS1,Certified\nS2,In use\n"
    crlf = lf.replace(b"\n", b"\r\n")
    mixed = b"# Entity: A\nSerial*,State*\r\nS1,Certified\r\nS2,In use\n"
    lone_cr = lf.replace(b"\n", b"\r")
    shas = {parse_csv_text(x).sha256 for x in (lf, crlf, mixed, lone_cr)}
    assert len(shas) == 1
    other = parse_csv_text(b"# Entity: A\nSerial*,State*\nS1,Certified\nS2,Missing\n").sha256
    assert other not in shas  # a real content change still changes the hash


@pytest.mark.parametrize(
    "raw,fragment",
    [
        (b"", "empty"),
        (b"Serial*,State*\nS1,Certified\n", "first line"),
        (b"# Entity:   \nSerial*,State*\n", "blank"),
        (b"# Entity: A\n# only comments\n", "no header"),
        (b"# Entity: A\nSerial*,Asset name\nS1,x\n", "State"),
        (b"# Entity: A\nAsset name,State*\nx,Certified\n", "Serial"),
        (b"# Entity: A\nSerial*,State*\nS1,Certified,extra\n", "3 cells"),
        (b"# Entity: A\n\xff\xfe\n", "UTF-8"),
    ],
)
def test_unreadable_input_raises_csverror(raw, fragment):
    with pytest.raises(CsvError) as exc:
        parse_csv_text(raw)
    assert fragment in str(exc.value)


def test_error_carries_the_line_number():
    with pytest.raises(CsvError) as exc:
        parse_csv_text(b"# Entity: A\nSerial*,State*\nS1,Certified\nS2,In use,extra\n")
    assert exc.value.line == 4


def test_missing_file_is_a_csverror(tmp_path):
    with pytest.raises(CsvError):
        read_csv(tmp_path / "nope.csv")
