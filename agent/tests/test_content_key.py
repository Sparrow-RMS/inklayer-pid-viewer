from pathlib import Path

import pymupdf
import pytest

from hazop_agent.pipeline.content_key import content_key

PDF = Path(__file__).parents[2] / 'docs' / 'HSD Piping P&ID 01 of 03 1.pdf'
needs_sample = pytest.mark.skipif(not PDF.exists(), reason='sample drawing not present')


def _edit(fn, **save):
    doc = pymupdf.open(PDF)
    if fn:
        fn(doc[0])
    data = doc.tobytes(**save)
    doc.close()
    return data


@pytest.fixture(scope='module')
def base():  # only the tests marked needs_sample ask for it
    return PDF.read_bytes()


@needs_sample
def test_same_bytes_same_key(base):
    assert content_key(base) == content_key(base) is not None


@needs_sample
def test_resave_changes_bytes_not_key(base):
    resaved = _edit(None, garbage=4, deflate=True, clean=True)
    assert resaved != base
    assert content_key(resaved) == content_key(base)


@needs_sample
def test_line_moved_text_untouched_changes_key(base):
    edited = _edit(lambda p: p.draw_line((100, 100), (180, 100)))
    assert content_key(edited) != content_key(base)


@needs_sample
def test_tag_text_changed_changes_key(base):
    edited = _edit(lambda p: p.insert_text((100, 100), 'XV-9999'))
    assert content_key(edited) != content_key(base)


def test_no_text_layer_has_no_key():
    doc = pymupdf.open()
    doc.new_page().draw_rect((10, 10, 50, 50))
    assert content_key(doc.tobytes()) is None


def _drawing(labels, dashes=None, image=False):
    """A one-page drawing with a text layer: `labels` are placed on a grid, one line below them."""
    doc = pymupdf.open()
    page = doc.new_page()
    for i, label in enumerate(labels):
        page.insert_text((40 + 80 * (i % 6), 100 + 40 * (i // 6)), label)
    page.draw_line((40, 300), (400, 300), dashes=dashes)
    if image:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
        pix.clear_with(200)
        page.insert_image(page.rect, pixmap=pix)
    return doc.tobytes()


TAGS = [f'TK-{n:03d}' for n in range(30)]


def test_swapped_labels_change_the_key():
    swapped = [TAGS[1], TAGS[0], *TAGS[2:]]
    assert content_key(_drawing(swapped)) != content_key(_drawing(TAGS)) is not None


def test_dashed_vs_solid_line_changes_the_key():
    assert content_key(_drawing(TAGS, dashes='[4 2] 0')) != content_key(_drawing(TAGS)) is not None


def test_text_layer_over_a_page_sized_image_has_no_key():
    assert content_key(_drawing(TAGS)) is not None
    assert content_key(_drawing(TAGS, image=True)) is None
