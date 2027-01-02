export function suggestSpread(width, height, rgba) {
  if (width <= 0 || height <= 0 || rgba.length !== width * height * 4) {
    throw new Error("Ungültiges Seitenbild.");
  }
  if (width / height < 1.15 || width < 50) return null;
  const ink = new Uint32Array(width);
  // Scan edges often leave a dark line across the whole page, including the gutter.
  const margin = Math.ceil(height / 50);
  const rows = height - 2 * margin;
  for (let y = margin; y < height - margin; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2] < 200) ink[x]++;
    }
  }
  const sum = (start, end) => ink.slice(start, end).reduce((a, b) => a + b, 0);
  const left = sum(0, Math.floor(width * 2 / 5));
  const right = sum(Math.floor(width * 3 / 5), width);
  if (Math.max(left, right) < width * rows * 0.002) return null;
  const half = Math.max(1, Math.floor(width / 100));
  let best = null;
  let bestInk = Infinity;
  for (let x = Math.floor(width * 2 / 5); x <= Math.floor(width * 3 / 5); x++) {
    const band = sum(x - half, x + half + 1);
    if (band < bestInk || (band === bestInk && Math.abs(x - width / 2) < Math.abs(best - width / 2))) {
      best = x;
      bestInk = band;
    }
  }
  return bestInk / ((2 * half + 1) * rows) > 0.002 ? null : best / width;
}

export function transposeRgba(width, height, rgba) {
  const result = new Uint8ClampedArray(rgba.length);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const from = (y * width + x) * 4;
      const to = (x * height + y) * 4;
      result.set(rgba.subarray(from, from + 4), to);
    }
  }
  return result;
}
