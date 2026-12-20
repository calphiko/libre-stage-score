import test from "node:test";
import assert from "node:assert/strict";

import { describeMagicLinkShares } from "../src/lib/magicLinkDetails.js";

test("Freigaben zeigen einzelne Stimmen und sammlungsspezifische Filter", () => {
  const shares = describeMagicLinkShares({
    song_ids: [1],
    score_ids: [7, 8],
    collections: [
      { collection_id: 2, all_instruments: false, group_ids: [3], instrument_ids: [4] },
      { collection_id: 5, all_instruments: true, group_ids: [], instrument_ids: [] },
    ],
  }, {
    songs: [{ id: 1, name: "Konzert" }],
    scores: [{ id: 7, song_id: 1, instrument_id: 4, song_name: "Konzert", instrument_name: "Flöte" }],
    collections: [{ id: 2, name: "Sommer" }, { id: 5, name: "Winter" }],
    groups: [{ id: 3, name: "Holzbläser" }],
    instruments: [{ id: 4, instrument_name: "Flöte" }],
  });

  assert.deepEqual(shares, [
    { type: "Ganzes Stück", name: "Konzert (ID 1)", filters: [] },
    { type: "Einzelstimme", name: "Konzert – Flöte (ID 7)", filters: [] },
    { type: "Einzelstimme", name: "Stimme (ID 8)", filters: [] },
    { type: "Sammlung", name: "Sommer (ID 2)", filters: ["Gruppe: Holzbläser (ID 3)", "Instrument: Flöte (ID 4)"] },
    { type: "Sammlung", name: "Winter (ID 5)", filters: ["Alle Instrumente"] },
  ]);
});

test("Fehlende Namen verdecken die gespeicherten Freigaben nicht", () => {
  assert.deepEqual(describeMagicLinkShares({
    song_ids: [1],
    collections: [{ collection_id: 2, group_ids: [3], instrument_ids: [4] }],
  }), [
    { type: "Ganzes Stück", name: "Stück (ID 1)", filters: [] },
    { type: "Sammlung", name: "Sammlung (ID 2)", filters: ["Gruppe: Gruppe (ID 3)", "Instrument: Instrument (ID 4)"] },
  ]);
});
