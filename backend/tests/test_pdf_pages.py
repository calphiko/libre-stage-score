from io import BytesIO
import shutil
import subprocess

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    RectangleObject,
)

from backend.pdf_pages import (
    A4_HEIGHT,
    A4_WIDTH,
    PageRegion,
    append_a4_page,
    displayed_size,
    suggest_spread,
    validate_regions,
)
from backend.routers.admin import _page_previews


def make_reader(width=1200, height=800, rotation=0):
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    stream = DecodedStreamObject()
    stream.set_data(
        b"1 0 0 rg 0 0 600 800 re f\n"
        b"0 0 1 rg 600 0 600 800 re f\n"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    if rotation:
        page.rotate(rotation)
    buffer = BytesIO()
    writer.write(buffer)
    buffer.seek(0)
    return PdfReader(buffer)


def render_region(reader, region):
    writer = PdfWriter()
    append_a4_page(writer, reader, region)
    output = BytesIO()
    writer.write(output)
    output.seek(0)
    return output


def test_validate_regions_requires_exact_coverage():
    validate_regions([PageRegion(0, 0.5, 1), PageRegion(0, 0, 0.5), PageRegion(1)], 2)
    validate_regions([PageRegion(0, top=0.5), PageRegion(0, bottom=0.5)], 1)
    validate_regions([PageRegion(0, right=0.9), PageRegion(0, left=0.9)], 1)
    for regions in (
        [PageRegion(0, 0, 0.4), PageRegion(0, 0.5, 1)],
        [PageRegion(0, 0, 0.6), PageRegion(0, 0.5, 1)],
        [PageRegion(0), PageRegion(0)],
        [PageRegion(1)],
        [PageRegion(0, 0, float("nan"))],
        [PageRegion(0, right=0.5, bottom=0.5), PageRegion(0, left=0.5, top=0.5)],
    ):
        with pytest.raises(ValueError):
            validate_regions(regions, 1)


def test_a4_regions_have_correct_dimensions_and_do_not_mutate_source():
    source = make_reader()
    for region in (PageRegion(0, 0, 0.5), PageRegion(0, 0.5, 1)):
        page = PdfReader(render_region(source, region)).pages[0]
        assert float(page.mediabox.width) == pytest.approx(A4_WIDTH, abs=0.01)
        assert float(page.mediabox.height) == pytest.approx(A4_HEIGHT, abs=0.01)
    assert tuple(map(float, source.pages[0].cropbox)) == (0, 0, 1200, 800)
    whole = PdfReader(render_region(source, PageRegion(0))).pages[0]
    assert float(whole.mediabox.width) == pytest.approx(A4_HEIGHT, abs=0.01)
    assert float(whole.mediabox.height) == pytest.approx(A4_WIDTH, abs=0.01)


def test_displayed_size_honours_crop_rotation_and_user_unit():
    source = make_reader(rotation=90)
    page = source.pages[0]
    page.cropbox = RectangleObject((100, 100, 1100, 700))
    page[NameObject("/UserUnit")] = FloatObject(2)
    assert displayed_size(page) == pytest.approx((1200, 2000))
    result = PdfReader(render_region(source, PageRegion(0))).pages[0]
    assert float(result.mediabox.width) == pytest.approx(A4_WIDTH, abs=0.01)
    assert float(result.mediabox.height) == pytest.approx(A4_HEIGHT, abs=0.01)
    assert source.pages[0].rotation == 90


def test_spread_suggestion_requires_content_and_a_clear_gutter():
    width, height = 200, 120
    image = bytearray([255] * (width * height))
    for y in range(20, 100):
        for x in list(range(20, 70)) + list(range(130, 180)):
            image[y * width + x] = 0
    assert suggest_spread(width, height, image) == pytest.approx(0.5)
    for y in range(height):
        for x in range(80, 120):
            image[y * width + x] = 0
    assert suggest_spread(width, height, image) is None
    for ink_range in (range(20, 70), range(130, 180)):
        one_sided_image = bytearray([255] * (width * height))
        for y in range(20, 100):
            for x in ink_range:
                one_sided_image[y * width + x] = 0
        assert suggest_spread(width, height, one_sided_image) == pytest.approx(0.5)
    assert suggest_spread(width, height, bytes([255]) * (width * height)) is None
    assert suggest_spread(100, 120, bytes([255]) * 12000) is None
    with pytest.raises(ValueError):
        suggest_spread(width, height, b"")


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_preview_suggests_stacked_large_pages(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(width=842, height=1191)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 0 rg 50 50 700 400 re f 50 740 700 400 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    pdf = tmp_path / "stacked.pdf"
    with pdf.open("wb") as file:
        writer.write(file)
    preview = _page_previews(pdf, PdfReader(str(pdf)), [{"start_page": 0, "end_page": 1}])[0]
    assert preview.suggested_axis == "vertical"
    assert preview.suggested_split == pytest.approx(0.5, abs=0.02)


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_preview_suggests_split_when_only_one_side_has_content(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(width=1200, height=800)
    stream = DecodedStreamObject()
    stream.set_data(b"0 0 0 rg 50 100 450 600 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    pdf = tmp_path / "one-sided-spread.pdf"
    with pdf.open("wb") as file:
        writer.write(file)

    preview = _page_previews(pdf, PdfReader(str(pdf)), [{"start_page": 0, "end_page": 1}])[0]
    assert preview.suggested_axis == "horizontal"
    assert preview.suggested_split == pytest.approx(0.5, abs=0.02)


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_annotations_are_flattened_in_place_on_rotated_cropped_pages(tmp_path):
    writer = PdfWriter()
    writer.append(make_reader(rotation=270))
    page = writer.pages[0]
    # A4-sized crop, so source and result render with identical geometry.
    page.cropbox = RectangleObject((100, 100, 100 + A4_HEIGHT, 100 + A4_WIDTH))
    appearance = DecodedStreamObject()
    appearance.set_data(b"0 1 0 rg 0 0 10 20 re f")
    appearance[NameObject("/BBox")] = RectangleObject((0, 0, 10, 20))
    annotation = DictionaryObject({
        NameObject("/Subtype"): NameObject("/FreeText"),
        NameObject("/F"): NumberObject(4),
        NameObject("/Rect"): RectangleObject((200, 150, 300, 350)),
        NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(appearance)}),
    })
    page[NameObject("/Annots")] = ArrayObject([writer._add_object(annotation)])
    original = tmp_path / "original.pdf"
    with original.open("wb") as file:
        writer.write(file)

    result = tmp_path / "result.pdf"
    result.write_bytes(render_region(PdfReader(str(original)), PageRegion(0)).getvalue())

    assert "/Annots" not in PdfReader(str(result)).pages[0]
    green_bounds = []
    for pdf in (original, result):
        ppm = subprocess.run(
            ["pdftoppm", "-cropbox", "-scale-to", "200", "-singlefile", str(pdf)],
            capture_output=True,
            check=True,
        ).stdout
        _, dimensions, _, pixels = ppm.split(b"\n", 3)
        width, _ = map(int, dimensions.split())
        green = [divmod(i // 3, width) for i in range(0, len(pixels), 3) if pixels[i:i + 3] == b"\x00\xff\x00"]
        assert green
        rows, columns = zip(*green)
        green_bounds.append((min(rows), max(rows), min(columns), max(columns)))
    assert green_bounds[1] == pytest.approx(green_bounds[0], abs=1)


def test_annotated_page_is_rejected_rather_than_misplacing_annotations():
    source = make_reader()
    source.pages[0][NameObject("/Annots")] = ArrayObject([NameObject("/Example")])
    with pytest.raises(ValueError, match="annotations"):
        render_region(source, PageRegion(0))


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_rendered_halves_are_distinct_and_not_clipped(tmp_path):
    source = make_reader()
    for index, expected in enumerate(((255, 0, 0), (0, 0, 255))):
        pdf = tmp_path / f"{index}.pdf"
        pdf.write_bytes(render_region(source, PageRegion(0, index / 2, (index + 1) / 2)).getvalue())
        ppm = subprocess.run(
            ["pdftoppm", "-f", "1", "-l", "1", "-scale-to", "100", "-singlefile", str(pdf)],
            capture_output=True,
            check=True,
        ).stdout
        magic, dimensions, maximum, pixels = ppm.split(b"\n", 3)
        assert magic == b"P6" and maximum == b"255"
        width, height = map(int, dimensions.split())
        center = 3 * ((height // 2) * width + width // 2)
        assert tuple(pixels[center:center + 3]) == expected


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_rotated_page_is_split_in_display_coordinates(tmp_path):
    source = make_reader(rotation=90)
    for index in range(2):
        pdf = tmp_path / f"rotated-{index}.pdf"
        pdf.write_bytes(render_region(source, PageRegion(0, index / 2, (index + 1) / 2)).getvalue())
        ppm = subprocess.run(
            ["pdftoppm", "-scale-to", "100", "-singlefile", str(pdf)],
            capture_output=True,
            check=True,
        ).stdout
        _, dimensions, _, pixels = ppm.split(b"\n", 3)
        width, height = map(int, dimensions.split())
        top = 3 * ((height // 4) * width + width // 2)
        bottom = 3 * ((height * 3 // 4) * width + width // 2)
        assert tuple(pixels[top:top + 3]) == (255, 0, 0)
        assert tuple(pixels[bottom:bottom + 3]) == (0, 0, 255)


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="pdftoppm unavailable")
def test_stacked_pages_are_cropped_top_to_bottom(tmp_path):
    source = make_reader(rotation=90)
    for index, expected in enumerate(((255, 0, 0), (0, 0, 255))):
        output = render_region(source, PageRegion(0, top=index / 2, bottom=(index + 1) / 2))
        page = PdfReader(output).pages[0]
        assert float(page.mediabox.width) == pytest.approx(A4_HEIGHT, abs=0.01)
        assert float(page.mediabox.height) == pytest.approx(A4_WIDTH, abs=0.01)
        pdf = tmp_path / f"stacked-{index}.pdf"
        pdf.write_bytes(output.getvalue())
        ppm = subprocess.run(
            ["pdftoppm", "-scale-to", "100", "-singlefile", str(pdf)],
            capture_output=True,
            check=True,
        ).stdout
        _, dimensions, _, pixels = ppm.split(b"\n", 3)
        width, height = map(int, dimensions.split())
        center = 3 * ((height // 2) * width + width // 2)
        assert tuple(pixels[center:center + 3]) == expected
