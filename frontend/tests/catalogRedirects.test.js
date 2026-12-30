import test from "node:test";
import assert from "node:assert/strict";
import { load as loadInstruments } from "../src/routes/instruments/+page.js";
import { load as loadCollections } from "../src/routes/collections/+page.js";
import { load as loadMetadata } from "../src/routes/song-metadata/+page.js";

test("old instrument and collection URLs open the corresponding catalog tabs", () => {
  for (const [load, location] of [
    [loadInstruments, "/song-metadata?tab=instruments"],
    [loadCollections, "/songs?tab=collections"],
  ]) {
    assert.throws(load, (error) => error.status === 307 && error.location === location);
  }
});

test("the former catalog collections tab redirects while other metadata tabs remain available", () => {
  assert.throws(
    () => loadMetadata({ url: new URL("https://example.test/song-metadata?tab=collections") }),
    (error) => error.status === 307 && error.location === "/songs?tab=collections"
  );
  assert.equal(loadMetadata({ url: new URL("https://example.test/song-metadata?tab=instruments") }), undefined);
  assert.equal(loadMetadata({ url: new URL("https://example.test/song-metadata") }), undefined);
});

test("the former email settings tab redirects to system settings", () => {
  assert.throws(
    () => loadMetadata({ url: new URL("https://example.test/song-metadata?tab=email") }),
    (error) => error.status === 307 && error.location === "/sync?tab=email"
  );
});
