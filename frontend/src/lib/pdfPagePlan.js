export function initialPageRegions(preview) {
  return preview.pages.flatMap((page) => {
    const chapters = page.chapter_indices;
    if (page.suggested_split != null) {
      const stacked = page.suggested_axis === "vertical";
      return [
        { source_page: page.source_page, left: 0, right: stacked ? 1 : page.suggested_split,
          top: 0, bottom: stacked ? page.suggested_split : 1, chapter_index: chapters[0] },
        { source_page: page.source_page, left: stacked ? 0 : page.suggested_split, right: 1,
          top: stacked ? page.suggested_split : 0, bottom: 1, chapter_index: chapters[1] ?? chapters[0] },
      ];
    }
    return [{ source_page: page.source_page, left: 0, right: 1, top: 0, bottom: 1, chapter_index: chapters[0] }];
  });
}

export function regionsForPage(regions, page) {
  return regions.filter((region) => region.source_page === page.source_page)
    .sort((a, b) => a.left - b.left || a.top - b.top);
}

export function splitMode(parts) {
  return parts.length === 1 ? "none" : parts[0].right < 1 ? "horizontal" : "vertical";
}

export function changePageSplit(regions, page, mode) {
  const existing = regionsForPage(regions, page);
  const firstIndex = regions.findIndex((region) => region.source_page === page.source_page);
  const remaining = regions.filter((region) => region.source_page !== page.source_page);
  const chapter = existing[0]?.chapter_index ?? page.chapter_indices[0];
  const stacked = mode === "vertical";
  const replacements = mode !== "none"
    ? [
        { source_page: page.source_page, left: 0, right: stacked ? 1 : 0.5, top: 0, bottom: stacked ? 0.5 : 1, chapter_index: chapter },
        { source_page: page.source_page, left: stacked ? 0 : 0.5, right: 1, top: stacked ? 0.5 : 0, bottom: 1,
          chapter_index: existing[1]?.chapter_index ?? page.chapter_indices[1] ?? chapter },
      ]
    : [{ source_page: page.source_page, left: 0, right: 1, top: 0, bottom: 1, chapter_index: chapter }];
  remaining.splice(firstIndex, 0, ...replacements);
  return remaining;
}

export function changeSplitPosition(regions, page, percent) {
  const split = Number(percent) / 100;
  const stacked = splitMode(regionsForPage(regions, page)) === "vertical";
  return regions.map((region) => {
    if (region.source_page !== page.source_page) return region;
    if (stacked) return region.top === 0 ? { ...region, bottom: split } : { ...region, top: split };
    return region.left === 0 ? { ...region, right: split } : { ...region, left: split };
  });
}

export function movePageRegion(regions, index, direction) {
  let next = index + direction;
  while (next >= 0 && next < regions.length && regions[next].include === false) {
    next += direction;
  }
  if (next < 0 || next >= regions.length) return regions;
  const reordered = [...regions];
  [reordered[index], reordered[next]] = [reordered[next], reordered[index]];
  return reordered;
}

export function setPageRegionIncluded(regions, index, include) {
  return regions.map((region, i) => i === index ? { ...region, include } : region);
}
