import test from "node:test";
import assert from "node:assert/strict";
import { createSongColumns, matchesSongFilter } from "../src/lib/songGrid.js";

const metadata = {
  ensembles: [{ id: 7, name: "Blasorchester" }],
  physical_storages: [{ id: 2, storage_path: "Regal" }],
  kinds: [], difficulty_levels: [], rhythms: [],
};
const columns = (editable) => createSongColumns(metadata, [], editable, {});

test("default and optional columns cover every song field", () => {
  const defs = columns(true);
  assert.deepEqual(defs.filter((column) => !column.initialHide).map((column) => column.colId), [
    "actions", "name", "composer", "arrangement", "collections",
  ]);
  assert.deepEqual(defs.filter((column) => column.initialHide).map((column) => column.colId), [
    "id", "tune", "length", "notes", "my_groups", "publisher", "physical_storage_id", "ensemble_id", "kind_of_song_id",
    "difficulty_level_id", "song_rythm_id", "score_completed", "song_with_solo",
  ]);
  assert.equal(defs[0].pinned, "left");
  assert.equal(defs.find((column) => column.colId === "name").flex, 2);
  assert.equal(defs.find((column) => column.colId === "composer").flex, 2);
  assert.equal(defs.find((column) => column.colId === "arrangement").flex, 2);
  assert.equal(defs.find((column) => column.colId === "actions").flex, 0);
});

test("only managers can edit fields; derived values and id remain read-only", () => {
  const user = columns(false);
  assert.equal(user.some((column) => column.editable), false);
  const editor = columns(true);
  assert.equal(editor.find((column) => column.colId === "name").editable, true);
  assert.equal(editor.find((column) => column.colId === "collections").editable, true);
  assert.equal(editor.find((column) => column.colId === "id").editable, false);
  assert.notEqual(editor.find((column) => column.colId === "my_groups").editable, true);
});

test("song share action is manager-only and passes the selected row", () => {
  const previousDocument = globalThis.document;
  const element = () => ({
    children: [],
    attributes: {},
    append(...children) { this.children.push(...children); },
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(_name, listener) { this.click = listener; },
  });
  globalThis.document = { createElement: element, createElementNS: element };
  try {
    const selected = { id: 12, name: "Konzert" };
    let shared = null;
    const actions = { open() {}, edit() {}, remove() {}, share: (song) => { shared = song; } };
    const render = (manager) => createSongColumns(metadata, [], manager, actions)[0].cellRenderer({ data: selected });
    const managerButtons = render(true).children;
    const share = managerButtons.find((button) => button.attributes["aria-label"] === "Ganzes Stück per Magic-Link teilen");
    assert.ok(share);
    let stopped = false;
    share.click({ stopPropagation() { stopped = true; } });
    assert.equal(shared, selected);
    assert.ok(stopped);
    assert.equal(render(false).children.length, 1);
  } finally {
    globalThis.document = previousDocument;
  }
});

test("compact actions open a menu for the selected song", () => {
  const previousDocument = globalThis.document;
  const element = () => ({
    children: [],
    attributes: {},
    append(...children) { this.children.push(...children); },
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(_name, listener) { this.click = listener; },
  });
  globalThis.document = { createElement: element };
  try {
    const song = { id: 12, name: "Konzert" };
    for (const editable of [false, true]) {
      let opened;
      const actions = { showMenu: (selected, button) => { opened = { selected, button }; } };
      const column = createSongColumns(metadata, [], editable, actions, true)[0];
      const wrapper = column.cellRenderer({ data: song });
      assert.equal(column.width, 72);
      assert.equal(wrapper.children.length, 1);
      const button = wrapper.children[0];
      assert.equal(button.attributes["aria-label"], "Aktionen für Konzert");
      assert.equal(button.attributes["aria-expanded"], "false");
      assert.equal(button.attributes["aria-controls"], "song-actions-menu");
      let stopped = false;
      button.click({ stopPropagation() { stopped = true; } });
      assert.ok(stopped);
      assert.deepEqual(opened, { selected: song, button });
    }
  } finally {
    globalThis.document = previousDocument;
  }
});

test("metadata and group columns display and filter by names", () => {
  const defs = columns(true);
  const ensemble = defs.find((column) => column.colId === "ensemble_id");
  assert.equal(ensemble.valueFormatter({ value: 7 }), "Blasorchester");
  assert.equal(ensemble.filterValueGetter({ data: { ensemble_id: 7 } }), "Blasorchester");
  assert.deepEqual(ensemble.cellEditorParams.values, ["", 7]);
  const group = defs.find((column) => column.colId === "my_groups");
  assert.equal(group.filterValueGetter({ data: { my_groups: [{ id: 1, name: "Flöten" }] } }), "Flöten");
});

test("search and group memberships combine; no selected groups show no songs", () => {
  const song = {
    name: "Stück", tune: "C", composer: "Bach", notes: null,
    collections: [{ name: "Sommer" }], my_groups: [{ id: 1, name: "Flöten" }],
  };
  assert.ok(!matchesSongFilter(song, " sommer ", []));
  assert.ok(!matchesSongFilter(song, "", []));
  assert.ok(matchesSongFilter(song, "BACH", [1, 2]));
  assert.ok(!matchesSongFilter(song, "Bach", [2]));
  assert.ok(!matchesSongFilter(song, "Mozart", [1]));
  assert.ok(!matchesSongFilter({ ...song, my_groups: [] }, "", [1]));
});

test("editor mode includes songs without groups while preserving the group filter", () => {
  const unassignedSong = { name: "Unzugeordnet", my_groups: [] };
  const assignedSong = { name: "Zugeordnet", my_groups: [{ id: 1 }] };
  assert.ok(matchesSongFilter(unassignedSong, "", [1], true));
  assert.ok(!matchesSongFilter(unassignedSong, "", [1]));
  assert.ok(matchesSongFilter(assignedSong, "", [1], true));
  assert.ok(!matchesSongFilter(assignedSong, "", [2], true));
});
