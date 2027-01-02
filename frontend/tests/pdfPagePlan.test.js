import test from "node:test";
import assert from "node:assert/strict";
import {
  changePageSplit, changeSplitPosition, setBlockSplit, chaptersWithoutRegions, groupPageRegions, initialPageRegions, movePageRegion, removeUnassignedChapter, reorderPageRegion, regionsForPage, setPageGroupIncluded, setPageRegionIncluded, singleVoicePlan, splitMode, updateMappingsAfterBlockChange,
} from "../src/lib/pdfPagePlan.js";

test("single voice plan assigns every page region and mapping to one chapter", () => {
  const regions = [
    { source_page: 0, chapter_index: 0, left: 0, right: 0.5 },
    { source_page: 0, chapter_index: 1, left: 0.5, right: 1 },
    { source_page: 1, chapter_index: 2, include: false },
  ];
  const mappings = [
    { chapter_index: 0, include: false, instrument_id: 4 },
    { chapter_index: 1, include: true, instrument_id: 8 },
    { chapter_index: 2, include: true, instrument_id: 9 },
  ];

  const plan = singleVoicePlan(regions, mappings);

  assert.deepEqual(plan.regions.map((region) => region.chapter_index), [0, 0, 0]);
  assert.deepEqual(plan.regions.map((region) => region.include), [undefined, undefined, false]);
  assert.deepEqual(plan.mappings.map((mapping) => mapping.include), [true, false, false]);
  assert.deepEqual(plan.mappings.map((mapping) => mapping.instrument_id), [4, 8, 9]);
});

test("suggestions assign both halves to chapters in source order", () => {
  const preview = { pages: [
    { source_page: 0, suggested_axis: "horizontal", suggested_split: 0.48, chapter_indices: [0, 1] },
    { source_page: 1, suggested_axis: "vertical", suggested_split: 0.52, chapter_indices: [1] },
    { source_page: 2, suggested_split: null, chapter_indices: [2] },
  ] };
  const regions = initialPageRegions(preview);
  assert.equal(regions.length, 5);
  assert.deepEqual(regions.map((region) => region.chapter_index), [0, 1, 1, 1, 2]);
  assert.equal(splitMode(regionsForPage(regions, preview.pages[0])), "horizontal");
  assert.equal(splitMode(regionsForPage(regions, preview.pages[1])), "vertical");
  assert.equal(regions[0].right, 0.48);
  assert.equal(regions[3].top, 0.52);
});

test("removed regions remain in the plan, can be restored and are skipped while reordering", () => {
  const pages = [0, 1, 2].map((source_page) => ({ source_page, suggested_split: null, chapter_indices: [0] }));
  let regions = initialPageRegions({ pages });
  regions = setPageRegionIncluded(regions, 1, false);
  assert.deepEqual(regions.map((region) => region.include !== false), [true, false, true]);
  regions = movePageRegion(regions, 0, 1);
  assert.deepEqual(regions.map((region) => region.source_page), [2, 1, 0]);
  assert.equal(regions[1].include, false);
  regions = setPageRegionIncluded(regions, 1, true);
  assert.deepEqual(regions.filter((region) => region.include !== false).map((region) => region.source_page), [2, 1, 0]);
});

test("drag reordering inserts around active regions and leaves removed slots untouched", () => {
  const regions = [
    { source_page: 0 },
    { source_page: 1, include: false },
    { source_page: 2 },
    { source_page: 3 },
  ];

  assert.deepEqual(reorderPageRegion(regions, 0, 3).map(({ source_page }) => source_page), [2, 1, 0, 3]);
  assert.deepEqual(reorderPageRegion(regions, 0, 3, true).map(({ source_page }) => source_page), [2, 1, 3, 0]);
  assert.equal(reorderPageRegion(regions, 0, 0), regions);
  assert.equal(reorderPageRegion(regions, 0, 2), regions);
  assert.equal(reorderPageRegion(regions, 2, 0, true), regions);
  assert.equal(reorderPageRegion(regions, 0, 1), regions);
  assert.equal(reorderPageRegion(regions, 1, 2), regions);
});

test("page groups preserve order, repeated chapters and removed-page positions", () => {
  const regions = [
    { source_page: 0, chapter_index: 0 },
    { source_page: 1, chapter_index: 0, include: false },
    { source_page: 2, chapter_index: 1 },
    { source_page: 3, chapter_index: 0 },
  ];

  const groups = groupPageRegions(regions);
  assert.deepEqual(groups.map((group) => group.chapterIndex), [0, 1, 0]);
  assert.deepEqual(groups.map((group) => group.entries.map(({ index, outputIndex }) => [index, outputIndex])), [
    [[0, 0], [1, -1]], [[2, 1]], [[3, 2]],
  ]);
  assert.deepEqual(groups.flatMap((group) => group.entries.map(({ region }) => region)), regions);

  const reassigned = regions.map((region, index) => index === 2 ? { ...region, chapter_index: 0 } : region);
  assert.deepEqual(groupPageRegions(reassigned).map((group) => group.entries.length), [4]);
});

test("block selection affects only that contiguous block and can restore all its pages", () => {
  const regions = [
    { source_page: 0, chapter_index: 0 },
    { source_page: 1, chapter_index: 0, include: false },
    { source_page: 2, chapter_index: 1 },
    { source_page: 3, chapter_index: 0 },
  ];
  const group = groupPageRegions(regions)[0];
  const excluded = setPageGroupIncluded(regions, group, false);
  assert.deepEqual(excluded.map((region) => region.include !== false), [false, false, true, true]);
  assert.deepEqual(excluded.map((region) => region.source_page), [0, 1, 2, 3]);
  assert.deepEqual(regions.map((region) => region.include !== false), [true, false, true, true]);
  const restored = setPageGroupIncluded(excluded, groupPageRegions(excluded)[0], true);
  assert.deepEqual(restored.map((region) => region.include !== false), [true, true, true, true]);
});

test("block exclusion only disables a voice when its last page is excluded", () => {
  let regions = [
    { source_page: 0, chapter_index: 0 },
    { source_page: 1, chapter_index: 1 },
    { source_page: 2, chapter_index: 0 },
  ];
  let mappings = [{ chapter_index: 0, include: true }, { chapter_index: 1, include: false }];
  regions = setPageGroupIncluded(regions, groupPageRegions(regions)[0], false);
  mappings = updateMappingsAfterBlockChange(mappings, regions, 0, false);
  assert.equal(mappings[0].include, true);
  regions = setPageGroupIncluded(regions, groupPageRegions(regions)[2], false);
  mappings = updateMappingsAfterBlockChange(mappings, regions, 0, false);
  assert.equal(mappings[0].include, false);
  assert.equal(mappings[0].auto_excluded_by_block, true);
  regions = setPageRegionIncluded(regions, 0, true);
  mappings = updateMappingsAfterBlockChange(mappings, regions, 0, true);
  assert.equal(mappings[0].include, true);
  assert.equal(mappings[0].auto_excluded_by_block, false);
  regions = setPageRegionIncluded(regions, 1, false);
  mappings = updateMappingsAfterBlockChange(mappings, regions, 1, false);
  regions = setPageRegionIncluded(regions, 1, true);
  mappings = updateMappingsAfterBlockChange(mappings, regions, 1, true);
  assert.equal(mappings[1].include, false);
});

test("chapters without regions remain available after reassignment", () => {
  const chapters = [{ chapter_index: 0 }, { chapter_index: 1 }, { chapter_index: 2 }];
  const regions = [
    { source_page: 0, chapter_index: 0 },
    { source_page: 1, chapter_index: 1, include: false },
  ];

  assert.deepEqual(chaptersWithoutRegions(chapters, regions).map((chapter) => chapter.chapter_index), [2]);
  const reassigned = regions.map((region) => ({ ...region, chapter_index: 2 }));
  assert.deepEqual(chaptersWithoutRegions(chapters, reassigned).map((chapter) => chapter.chapter_index), [0, 1]);
});

test("removing an empty manual group preserves later mappings and page assignments", () => {
  const chapters = [{ chapter_index: 2, chapter_title: "A" }, { chapter_index: 3, chapter_title: "B" }];
  const mappings = [0, 1, 2, 3].map((chapter_index) => ({ chapter_index }));
  const regions = [
    { source_page: 0, chapter_index: 0 },
    { source_page: 1, chapter_index: 3 },
    { source_page: 2, chapter_index: 3, include: false },
  ];
  assert.equal(removeUnassignedChapter(chapters, mappings, regions, 3), null);
  assert.equal(removeUnassignedChapter(chapters, mappings, regions, 1), null);
  const updated = removeUnassignedChapter(chapters, mappings, regions, 2);
  assert.deepEqual(updated.chapters, [{ chapter_index: 2, chapter_title: "B" }]);
  assert.deepEqual(updated.mappings.map((mapping) => mapping.chapter_index), [0, 1, 2]);
  assert.deepEqual(updated.regions.map((region) => region.chapter_index), [0, 2, 2]);
  assert.equal(updated.regions[2].include, false);
});

test("removing every page keeps each region once and permits restoring individual pages", () => {
  const pages = [0, 1, 2].map((source_page) => ({ source_page, suggested_split: null, chapter_indices: [0] }));
  let regions = initialPageRegions({ pages });
  for (let index = 0; index < regions.length; index++) {
    regions = setPageRegionIncluded(regions, index, false);
  }
  assert.deepEqual(regions.map((region) => region.source_page), [0, 1, 2]);
  assert.equal(regions.filter((region) => region.include !== false).length, 0);
  regions = setPageRegionIncluded(regions, 1, true);
  assert.deepEqual(regions.filter((region) => region.include !== false).map((region) => region.source_page), [1]);
  assert.deepEqual(regions.filter((region) => region.include === false).map((region) => region.source_page), [0, 2]);
});

test("manual splitting, positioning and reordering retain complete page coverage", () => {
  const pages = [
    { source_page: 0, suggested_split: null, chapter_indices: [0, 1] },
    { source_page: 1, suggested_split: null, chapter_indices: [2] },
  ];
  let regions = initialPageRegions({ pages });
  regions = changePageSplit(regions, pages[0], "vertical");
  regions = changeSplitPosition(regions, pages[0], 35);
  assert.deepEqual(regions.slice(0, 2).map(({ top, bottom }) => [top, bottom]), [[0, 0.35], [0.35, 1]]);
  regions = movePageRegion(regions, 0, 1);
  assert.deepEqual(regions.slice(0, 2).map((region) => region.chapter_index), [1, 0]);
  regions = changePageSplit(regions, pages[0], "horizontal");
  regions = changeSplitPosition(regions, pages[0], 60);
  assert.deepEqual(regions.slice(0, 2).map(({ left, right }) => [left, right]), [[0, 0.6], [0.6, 1]]);
  regions = changePageSplit(regions, pages[0], "none");
  assert.equal(regions.length, 2);
  assert.equal(splitMode(regionsForPage(regions, pages[0])), "none");
  assert.equal(regions[1].source_page, 1);
});

test("block toggle unsplits and restores only its own complete pages", () => {
  const pages = [
    { source_page: 0, suggested_split: 0.48, suggested_axis: "horizontal", chapter_indices: [0] },
    { source_page: 1, suggested_split: 0.5, suggested_axis: "horizontal", chapter_indices: [1] },
    { source_page: 2, suggested_split: 0.5, suggested_axis: "horizontal", chapter_indices: [0] },
  ];
  const suggested = setPageRegionIncluded(initialPageRegions({ pages }), 5, false);
  const unsplit = setBlockSplit(suggested, pages, 0, false);
  assert.deepEqual(unsplit.map((region) => region.source_page), [0, 1, 1, 2, 2]);
  assert.deepEqual(setBlockSplit(unsplit, pages, 0, true), suggested);
});
