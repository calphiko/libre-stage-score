import test from "node:test";
import assert from "node:assert/strict";
import { createInstrumentAutosave, normalizeInstrument } from "../src/lib/instrumentAutosave.js";

test("instrument edits are serialized and send normalized full records", async () => {
  const requests = [];
  let release;
  const blocked = new Promise((resolve) => { release = resolve; });
  const autosave = createInstrumentAutosave(async (id, payload) => {
    requests.push({ id, payload });
    if (requests.length === 1) await blocked;
    return { id, ...payload };
  });
  autosave.register(7, normalizeInstrument({ id: 7, instrument_name: "Flöte", instrument_tuning: "C", notes: null }));

  const name = autosave.saveField(7, "instrument_name", "  Oboe  ");
  const notes = autosave.saveField(7, "notes", "  Solo  ");
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(requests.length, 1);
  release();
  await Promise.all([name, notes]);
  assert.deepEqual(requests, [
    { id: 7, payload: { instrument_name: "Oboe", instrument_tuning: "C", notes: null } },
    { id: 7, payload: { instrument_name: "Oboe", instrument_tuning: "C", notes: "Solo" } },
  ]);
  assert.equal((await autosave.saveField(7, "notes", "")).saved.notes, "");
  assert.equal(requests[2].payload.notes, null);
});

test("invalid required fields and failed updates leave the saved baseline intact", async () => {
  const requests = [];
  let fail = true;
  const autosave = createInstrumentAutosave(async (id, payload) => {
    requests.push(payload);
    if (fail) {
      fail = false;
      throw new Error("offline");
    }
    return { id, ...payload };
  });
  autosave.register(1, normalizeInstrument({ id: 1, instrument_name: "Flöte", instrument_tuning: "C", notes: null }));

  await assert.rejects(autosave.saveField(1, "instrument_name", "  "), /Instrumentnamen/);
  await assert.rejects(autosave.saveField(1, "instrument_tuning", ""), /Stimmung/);
  assert.equal(requests.length, 0);
  await assert.rejects(autosave.saveField(1, "instrument_name", "Oboe"), /offline/);
  await autosave.saveField(1, "instrument_tuning", "F");
  assert.deepEqual(requests[1], { instrument_name: "Flöte", instrument_tuning: "F", notes: null });
  await autosave.saveField(1, "instrument_name", "Oboe");
  assert.deepEqual(requests[2], { instrument_name: "Oboe", instrument_tuning: "F", notes: null });
});
