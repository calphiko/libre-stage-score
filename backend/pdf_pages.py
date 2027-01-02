"""Geometry and rendering primitives for normalising score pages to A4."""

from dataclasses import dataclass
from math import isfinite

from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.generic import ContentStream, DictionaryObject, NameObject, RectangleObject, StreamObject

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
    # Scan edges often leave a dark line across the whole page, including the gutter.
    margin = (height + 49) // 50
    rows = height - 2 * margin
    for y in range(margin, height - margin):
        for x in range(width):
            column_ink[x] += grayscale[y * width + x] < 200

    # At least one side must contain marks; the proposed gutter must be mostly empty.
    left_ink = sum(column_ink[: width * 2 // 5])
    right_ink = sum(column_ink[width * 3 // 5 :])
    if max(left_ink, right_ink) < width * rows * 0.002:
        return None
    half_band = max(1, width // 100)
    candidates = range(width * 2 // 5, width * 3 // 5 + 1)
    split = min(
        candidates,
        key=lambda x: (sum(column_ink[x - half_band : x + half_band + 1]), abs(x - width / 2)),
    )
    band_ink = sum(column_ink[split - half_band : split + half_band + 1])
    if band_ink / ((2 * half_band + 1) * rows) > 0.002:
        return None
    return split / width


def _flatten_annotations(page: PageObject, writer: PdfWriter) -> None:
    """Draw annotation appearances into the unrotated page content, then drop the annotations."""
    unsupported = "PDF annotations cannot be safely transformed"
    if not page.get("/Annots"):
        return
    resources = DictionaryObject(page.get("/Resources", DictionaryObject()).get_object())
    xobjects = DictionaryObject(resources.get("/XObject", DictionaryObject()).get_object())
    drawings = []
    for index, reference in enumerate(page["/Annots"]):
        annotation = reference.get_object()
        if not isinstance(annotation, DictionaryObject):
            raise ValueError(unsupported)
        flags = int(annotation.get("/F", 0))
        # Links and popups are not part of the printed page; 2 = Hidden, 32 = NoView.
        if annotation.get("/Subtype") in ("/Link", "/Popup") or flags & (2 | 32):
            continue
        try:
            appearance = annotation["/AP"]["/N"]
            if not isinstance(appearance, StreamObject):
                state = annotation.get("/AS", "/Off")
                if state not in appearance:
                    continue
                appearance = appearance[state]
            # NoRotate (16) annotations would need to stay upright on a rotated page.
            if not isinstance(appearance, StreamObject) or (flags & 16 and page.rotation):
                raise ValueError(unsupported)
            a, b, c, d, e, f = (float(value) for value in appearance.get("/Matrix", (1, 0, 0, 1, 0, 0)))
            x0, y0, x1, y1 = (float(value) for value in appearance["/BBox"])
            corners = [(a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
            left, right = min(x for x, _ in corners), max(x for x, _ in corners)
            bottom, top = min(y for _, y in corners), max(y for _, y in corners)
            rect = RectangleObject(annotation["/Rect"])
            scale_x = (max(rect.left, rect.right) - min(rect.left, rect.right)) / (right - left)
            scale_y = (max(rect.top, rect.bottom) - min(rect.top, rect.bottom)) / (top - bottom)
            offset_x = min(rect.left, rect.right) - left * scale_x
            offset_y = min(rect.bottom, rect.top) - bottom * scale_y
        except (KeyError, TypeError, ZeroDivisionError) as exc:
            raise ValueError(unsupported) from exc
        appearance[NameObject("/Subtype")] = NameObject("/Form")
        name = f"/LssAnnotation{index}"
        xobjects[NameObject(name)] = appearance.indirect_reference
        drawings.append(f"q {scale_x:.6f} 0 0 {scale_y:.6f} {offset_x:.6f} {offset_y:.6f} cm {name} Do Q\n")
    del page["/Annots"]
    if not drawings:
        return
    resources[NameObject("/XObject")] = xobjects
    page[NameObject("/Resources")] = resources
    contents = page.get_contents()
    stream = ContentStream(None, writer)
    # Isolate the original content so its graphics state cannot move the annotations.
    stream.set_data(b"q\n" + (contents.get_data() if contents else b"") + b"\nQ\n" + "".join(drawings).encode())
    page.replace_contents(stream)


def _display_page(page: PageObject, flatten_annotations: bool = False) -> PageObject:
    writer = PdfWriter()
    result = writer.add_page(page)
    if result.rotation not in (0, 90, 180, 270):
        raise ValueError("Invalid PDF page rotation")
    if flatten_annotations:
        _flatten_annotations(result, writer)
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
    page = _display_page(reader.pages[region.source_page], flatten_annotations=True)
    _user_unit(page)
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
