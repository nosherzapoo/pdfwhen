"""Offline tests for the fiddly bits (PDF/HTTP date parsing, metadata regex)."""

from pdfwhen import (_parse_pdf_date, _parse_http_date, _extract_info_dict,
                     _extract_xmp)


def test_pdf_date_full_with_offset():
    assert _parse_pdf_date("D:20230115120000+05'30'") == "2023-01-15T12:00:00+05:30"


def test_pdf_date_utc_z():
    assert _parse_pdf_date("D:20240410211143Z") == "2024-04-10T21:11:43+00:00"


def test_pdf_date_no_tz_and_partial():
    assert _parse_pdf_date("D:20070223175637").startswith("2007-02-23T17:56:37")
    assert _parse_pdf_date("D:2020").startswith("2020-01-01T00:00:00")


def test_pdf_date_empty_and_garbage():
    assert _parse_pdf_date("") is None
    assert _parse_pdf_date(None) is None
    assert _parse_pdf_date("(nonsense)") is None


def test_http_date():
    assert _parse_http_date("Mon, 27 Aug 2007 17:15:36 GMT") == "2007-08-27T17:15:36+00:00"
    assert _parse_http_date(None) is None


def test_extract_info_dict():
    data = (b"%PDF-1.4\n1 0 obj<</Producer(pdfTeX)/CreationDate(D:20240410211143Z)"
            b"/ModDate(D:20240411090000Z)>>endobj")
    info = _extract_info_dict(data)
    assert info["CreationDate"] == "D:20240410211143Z"
    assert info["ModDate"] == "D:20240411090000Z"
    assert info["Producer"] == "pdfTeX"


def test_extract_xmp_tag_and_attr_forms():
    tag = b"<xmp:ModifyDate>2024-04-10T21:11:43Z</xmp:ModifyDate>"
    assert _extract_xmp(tag)["ModifyDate"] == "2024-04-10T21:11:43Z"
    attr = b'<rdf:Description xmp:CreateDate="2023-01-01T00:00:00+00:00"/>'
    assert _extract_xmp(attr)["CreateDate"] == "2023-01-01T00:00:00+00:00"
