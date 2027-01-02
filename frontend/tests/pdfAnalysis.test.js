import assert from "node:assert/strict";
import test from "node:test";
import { suggestSpread, transposeRgba } from "../src/lib/pdfAnalysis.js";

test("suggests the quiet center of an inked spread but not a blank page", () => {
  const width = 100;
  const height = 60;
  const pixels = new Uint8ClampedArray(width * height * 4).fill(255);
  assert.equal(suggestSpread(width, height, pixels), null);
  for (let y = 10; y < 50; y++) {
    for (let x = 10; x < 90; x++) {
      if (x >= 47 && x <= 53) continue;
      const offset = (y * width + x) * 4;
      pixels[offset] = pixels[offset + 1] = pixels[offset + 2] = 0;
    }
  }
  assert.equal(suggestSpread(width, height, pixels), 0.5);
  const scanEdge = pixels.slice();
  for (let x = 0; x < width; x++) scanEdge.set([0, 0, 0], x * 4);
  assert.equal(suggestSpread(width, height, scanEdge), 0.5);
  const transposed = transposeRgba(width, height, pixels);
  assert.equal(suggestSpread(height, width, transposed), null);
  assert.deepEqual(transposeRgba(height, width, transposed), pixels);
});

test("rejects malformed image data", () => {
  assert.throws(() => suggestSpread(10, 10, new Uint8ClampedArray(3)), /Ungültiges Seitenbild/);
});
