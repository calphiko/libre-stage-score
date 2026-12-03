import test from "node:test";
import assert from "node:assert/strict";
import {
  changePageSplit, changeSplitPosition, initialPageRegions, movePageRegion, regionsForPage, setPageRegionIncluded, splitMode,
} from "../src/lib/pdfPagePlan.js";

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
