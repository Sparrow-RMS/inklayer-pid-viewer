import base64

import pymupdf

from hazop_agent.harness.sandbox import MAX_IMAGE_PX, cap_image


def png(width, height):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(255)
    return base64.b64encode(pix.tobytes('png')).decode('ascii')


def size(b64):
    pix = pymupdf.Pixmap(base64.b64decode(b64))
    return pix.width, pix.height


def test_large_images_are_capped_on_the_long_side_keeping_their_shape():
    assert size(cap_image(png(3200, 1000), 'png')) == (MAX_IMAGE_PX, 500)
    assert size(cap_image(png(900, 2400), 'png')) == (600, MAX_IMAGE_PX)


def test_images_within_the_cap_are_passed_through_unchanged():
    small = png(1600, 1200)
    assert cap_image(small, 'png') is small
