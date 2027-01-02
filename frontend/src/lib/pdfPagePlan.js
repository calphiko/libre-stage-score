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

export function singleVoicePlan(regions, mappings) {
  const chapterIndex = mappings[0]?.chapter_index;
  if (chapterIndex == null) return { regions, mappings };

  return {
    regions: regions.map((region) => ({ ...region, chapter_index: chapterIndex })),
    mappings: mappings.map((mapping) => ({
      ...mapping,
      include: mapping.chapter_index === chapterIndex,
    })),
  };
}

export function regionsForPage(regions, page) {
  return regions.filter((region) => region.source_page === page.source_page)
    .sort((a, b) => a.left - b.left || a.top - b.top);
}

export function groupPageRegions(regions) {
  let outputIndex = 0;
  return regions.reduce((groups, region, index) => {
    let group = groups.at(-1);
    if (!group || group.chapterIndex !== region.chapter_index) {
      group = { chapterIndex: region.chapter_index, entries: [] };
      groups.push(group);
    }
    group.entries.push({ region, index, outputIndex: region.include === false ? -1 : outputIndex++ });
    return groups;
  }, []);
}

export function chaptersWithoutRegions(chapters, regions) {
  const assigned = new Set(regions.map((region) => region.chapter_index));
  return chapters.filter((chapter) => !assigned.has(chapter.chapter_index));
}

export function removeUnassignedChapter(chapters, mappings, regions, chapterIndex) {
  if (!chapters.some((chapter) => chapter.chapter_index === chapterIndex)
      || regions.some((region) => region.chapter_index === chapterIndex)) return null;
  const reindex = (item) => item.chapter_index > chapterIndex
    ? { ...item, chapter_index: item.chapter_index - 1 }
    : item;
  return {
    chapters: chapters.filter((chapter) => chapter.chapter_index !== chapterIndex).map(reindex),
    mappings: mappings.filter((mapping) => mapping.chapter_index !== chapterIndex).map(reindex),
    regions: regions.map(reindex),
  };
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

// Pages a block-wide split toggle may change: owned by this block alone, complete, and split or splittable.
export function blockSplitPages(regions, pages, chapterIndex) {
  return pages.filter((page) => {
    const parts = regionsForPage(regions, page);
    return parts.length > 0
      && parts.every((part) => part.chapter_index === chapterIndex && part.include !== false)
      && (parts.length === 2 || page.suggested_split != null);
  });
}

export function setBlockSplit(regions, pages, chapterIndex, enabled) {
  return blockSplitPages(regions, pages, chapterIndex).reduce((result, page) => {
    const split = regionsForPage(result, page).length === 2;
    if (split === enabled) return result;
    if (!enabled) return changePageSplit(result, page, "none");
    const index = result.findIndex((region) => region.source_page === page.source_page);
    const suggested = initialPageRegions({ pages: [page] })
      .map((region) => ({ ...region, chapter_index: chapterIndex }));
    return result.toSpliced(index, 1, ...suggested);
  }, regions);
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

export function reorderPageRegion(regions, fromIndex, toIndex, after = false) {
  const activeIndices = regions
    .map((region, index) => region.include === false ? -1 : index)
    .filter((index) => index !== -1);
  const fromPosition = activeIndices.indexOf(fromIndex);
  const toPosition = activeIndices.indexOf(toIndex);
  if (fromPosition === -1 || toPosition === -1) return regions;
  if (fromPosition === toPosition) return regions;

  const activeRegions = activeIndices.map((index) => regions[index]);
  const [moved] = activeRegions.splice(fromPosition, 1);
  let destination = toPosition + (after ? 1 : 0);
  if (fromPosition < destination) destination -= 1;
  if (destination === fromPosition) return regions;
  activeRegions.splice(destination, 0, moved);

  const reordered = [...regions];
  activeIndices.forEach((index, position) => {
    reordered[index] = activeRegions[position];
  });
  return reordered;
}

export function setPageRegionIncluded(regions, index, include) {
  return regions.map((region, i) => i === index ? { ...region, include } : region);
}

export function setPageGroupIncluded(regions, group, include) {
  const indices = new Set(group.entries.map((entry) => entry.index));
  return regions.map((region, index) => indices.has(index) ? { ...region, include } : region);
}

export function updateMappingsAfterBlockChange(mappings, regions, chapterIndex, include) {
  const hasPages = regions.some((region) => region.chapter_index === chapterIndex && region.include !== false);
  return mappings.map((mapping) => {
    if (mapping.chapter_index !== chapterIndex) return mapping;
    if (!include && !hasPages && mapping.include) {
      return { ...mapping, include: false, auto_excluded_by_block: true };
    }
    if (include && hasPages && mapping.auto_excluded_by_block) {
      return { ...mapping, include: true, auto_excluded_by_block: false };
    }
    return mapping;
  });
}
