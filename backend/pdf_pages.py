"""Geometry and rendering primitives for normalising score pages to A4."""

from dataclasses import dataclass
from math import isfinite

from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.generic import RectangleObject

A4_WIDTH = 210 * 72 / 25.4
A4_HEIGHT = 297 * 72 / 25.4


@dataclass(frozen=True)
class PageRegion:
    """A region in displayed page coordinates, expressed as fractions from top left."""

    source_page: int
    left: float = 0.0
    right: float = 1.0
    top: float = 0.0
    bottom: float = 1.0


def suggest_spread(width: int, height: int, grayscale: bytes) -> float | None:
    """Suggest a split from a rendered page; a suggestion is not proof of a spread."""
    if width <= 0 or height <= 0 or len(grayscale) != width * height:
        raise ValueError("Invalid rendered page")
    if width / height < 1.15 or width < 50:
        return None

    column_ink = [0] * width
    for y in range(height):
        for x in range(width):
            column_ink[x] += grayscale[y * width + x] < 200

    # At least one side must contain marks; the proposed gutter must be mostly empty.
    left_ink = sum(column_ink[: width * 2 // 5])
    right_ink = sum(column_ink[width * 3 // 5 :])
    if max(left_ink, right_ink) < width * height * 0.002:
        return None
    half_band = max(1, width // 100)
    candidates = range(width * 2 // 5, width * 3 // 5 + 1)
    split = min(
        candidates,
        key=lambda x: (sum(column_ink[x - half_band : x + half_band + 1]), abs(x - width / 2)),
    )
    band_ink = sum(column_ink[split - half_band : split + half_band + 1])
    if band_ink / ((2 * half_band + 1) * height) > 0.002:
        return None
    return split / width


def _display_page(page: PageObject) -> PageObject:
    result = PdfWriter().add_page(page)
    if result.rotation not in (0, 90, 180, 270):
        raise ValueError("Invalid PDF page rotation")
    if result.rotation:
        result.transfer_rotation_to_content()

    media = result.mediabox
    crop = result.cropbox
    bounds = (
        max(float(media.left), float(crop.left)),
        max(float(media.bottom), float(crop.bottom)),
        min(float(media.right), float(crop.right)),
        min(float(media.top), float(crop.top)),
    )
    if not all(isfinite(value) for value in bounds) or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError("Invalid PDF page bounds")
    result.cropbox = RectangleObject(bounds)
    return result


def displayed_size(page: PageObject) -> tuple[float, float]:
    """Return the physical size of the visible, rotated page in PDF points."""
    page = _display_page(page)
    unit = _user_unit(page)
    return float(page.cropbox.width) * unit, float(page.cropbox.height) * unit


def _user_unit(page: PageObject) -> float:
    try:
        unit = float(page.get("/UserUnit", 1))
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid PDF UserUnit") from exc
    if not isfinite(unit) or unit <= 0:
        raise ValueError("Invalid PDF UserUnit")
    return unit


def validate_regions(regions: list[PageRegion], page_count: int) -> None:
    """Require each source page to be covered exactly once, without gaps or overlaps."""
    if page_count <= 0:
        raise ValueError("PDF has no pages")
    by_page: dict[int, list[PageRegion]] = {index: [] for index in range(page_count)}
    for region in regions:
        if region.source_page not in by_page:
            raise ValueError("Invalid source page")
        if not (isfinite(region.left) and isfinite(region.right) and 0 <= region.left < region.right <= 1
                and isfinite(region.top) and isfinite(region.bottom) and 0 <= region.top < region.bottom <= 1):
            raise ValueError("Invalid page region")
        by_page[region.source_page].append(region)

    for page_regions in by_page.values():
        if not page_regions or len(page_regions) > 2:
            raise ValueError("Page regions do not cover the source page")
        if any(region.right - region.left < 0.1 - 1e-9 or region.bottom - region.top < 0.1 - 1e-9 for region in page_regions):
            raise ValueError("Page region is too narrow")
        if len(page_regions) == 1:
            region = page_regions[0]
            if (region.left, region.right, region.top, region.bottom) != (0, 1, 0, 1):
                raise ValueError("Page regions do not cover the source page")
            continue
        first, second = sorted(page_regions, key=lambda region: (region.left, region.top))
        side_by_side = (first.left == 0 and first.right == second.left and second.right == 1
                        and first.top == second.top == 0 and first.bottom == second.bottom == 1)
        stacked = (first.top == 0 and first.bottom == second.top and second.bottom == 1
                   and first.left == second.left == 0 and first.right == second.right == 1)
        if not (side_by_side or stacked):
            raise ValueError("Page regions overlap or leave a gap")


def append_a4_page(writer: PdfWriter, reader: PdfReader, region: PageRegion) -> None:
    """Append one cropped region, preserving its aspect ratio and vector content."""
    if not 0 <= region.source_page < len(reader.pages):
        raise ValueError("Invalid source page")
    if not (isfinite(region.left) and isfinite(region.right) and 0 <= region.left < region.right <= 1
            and isfinite(region.top) and isfinite(region.bottom) and 0 <= region.top < region.bottom <= 1):
        raise ValueError("Invalid page region")
    page = _display_page(reader.pages[region.source_page])
    _user_unit(page)
    if page.get("/Annots"):
        raise ValueError("PDF annotations cannot be safely transformed")
    crop = page.cropbox
    left = float(crop.left) + float(crop.width) * region.left
    right = float(crop.left) + float(crop.width) * region.right
    bottom = float(crop.top) - float(crop.height) * region.bottom
    top = float(crop.top) - float(crop.height) * region.top
    page.cropbox = RectangleObject((left, bottom, right, top))
    width, height = right - left, top - bottom
    target_width, target_height = (A4_WIDTH, A4_HEIGHT) if width <= height else (A4_HEIGHT, A4_WIDTH)
    scale = min(target_width / width, target_height / height)
    x = (target_width - width * scale) / 2
    y = (target_height - height * scale) / 2
    transform = Transformation().translate(-left, -bottom).scale(scale).translate(x, y)
    target = writer.add_blank_page(width=target_width, height=target_height)
    target.merge_transformed_page(page, transform)
