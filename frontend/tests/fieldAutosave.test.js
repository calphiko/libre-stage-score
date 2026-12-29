import test from "node:test";
import assert from "node:assert/strict";
import { createFieldAutosave } from "../src/lib/fieldAutosave.js";

test("serializes edits to a row using the latest saved fields", async () => {
  const payloads = [];
  let release;
  const blocked = new Promise((resolve) => { release = resolve; });
  const autosave = createFieldAutosave(async (_key, value) => {
    payloads.push(value);
    if (payloads.length === 1) await blocked;
    return value;
  });
  autosave.register(1, { name: "Alt", notes: "Alt" });

  const first = autosave.saveField(1, "name", "Neu");
  const second = autosave.saveField(1, "notes", "Neue Notiz");
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(payloads.length, 1);
  release();
  await Promise.all([first, second]);
  assert.deepEqual(payloads, [
    { name: "Neu", notes: "Alt" },
    { name: "Neu", notes: "Neue Notiz" },
  ]);
  assert.equal((await autosave.saveField(1, "name", "Neu")).changed, false);
  assert.equal(payloads.length, 2);
});

test("failed saves leave the saved baseline intact and can be retried", async () => {
  let attempts = 0;
  const autosave = createFieldAutosave(async (_key, value) => {
    if (++attempts === 1) throw new Error("offline");
    return value;
  });
  autosave.register(1, { name: "Alt", notes: "Alt" });
  await assert.rejects(autosave.saveField(1, "name", "Neu"), /offline/);
  const result = await autosave.saveField(1, "notes", "Neu");
  assert.deepEqual(result.saved, { name: "Alt", notes: "Neu" });
  assert.deepEqual((await autosave.saveField(1, "name", "Neu")).saved, { name: "Neu", notes: "Neu" });
});

test("different rows save independently", async () => {
  let release;
  const blocked = new Promise((resolve) => { release = resolve; });
  const autosave = createFieldAutosave(async (key, value) => {
    if (key === 1) await blocked;
    return value;
  });
  autosave.register(1, { name: "A" });
  autosave.register(2, { name: "B" });
  const first = autosave.saveField(1, "name", "A2");
  assert.equal((await autosave.saveField(2, "name", "B2")).saved.name, "B2");
  release();
  await first;
});

test("refreshing a row cannot replace its in-flight saved baseline", async () => {
  const payloads = [];
  let release;
  const blocked = new Promise((resolve) => { release = resolve; });
  const autosave = createFieldAutosave(async (_key, value) => {
    payloads.push(value);
    if (payloads.length === 1) await blocked;
    return value;
  });
  autosave.register(1, { name: "Alt", notes: "Alt" });
  const first = autosave.saveField(1, "name", "Neu");
  autosave.register(1, { name: "Veraltet", notes: "Veraltet" });
  const second = autosave.saveField(1, "notes", "Neue Notiz");
  release();
  await Promise.all([first, second]);
  assert.deepEqual(payloads[1], { name: "Neu", notes: "Neue Notiz" });
});
