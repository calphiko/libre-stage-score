import * as pdfjs from "pdfjs-dist";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import ocrWorkerUrl from "tesseract.js/dist/worker.min.js?url";
import ocrCoreUrl from "tesseract.js-core/tesseract-core-lstm.wasm.js?url";
import ocrLanguageUrl from "@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz?url";
import { createWorker, PSM } from "tesseract.js";
import { set } from "idb-keyval";
import { suggestSpread, transposeRgba } from "./pdfAnalysis.js";

pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

const standardFonts = import.meta.glob("/node_modules/pdfjs-dist/standard_fonts/*.{pfb,ttf}", {
  eager: true, query: "?url", import: "default",
});
const cmaps = import.meta.glob("/node_modules/pdfjs-dist/cmaps/*.bcmap", {
  eager: true, query: "?url", import: "default",
});

async function loadAsset(assets, filename) {
  const url = Object.entries(assets).find(([path]) => path.endsWith(`/${filename}`))?.[1];
  if (!url) throw new Error(`PDF-Ressource fehlt: ${filename}`);
  const response = await fetch(url);
  if (!response.ok) throw new Error(`PDF-Ressource konnte nicht geladen werden: ${filename}`);
  return new Uint8Array(await response.arrayBuffer());
}

class WorkerCanvasFactory {
  create(width, height) {
    const canvas = new OffscreenCanvas(width, height);
    return { canvas, context: canvas.getContext("2d") };
  }
  reset(pair, width, height) {
    pair.canvas.width = width;
    pair.canvas.height = height;
  }
  destroy(pair) {
    pair.canvas.width = 0;
    pair.canvas.height = 0;
    pair.canvas = null;
    pair.context = null;
  }
}

class WorkerStandardFontDataFactory {
  fetch({ filename }) {
    return loadAsset(standardFonts, filename);
  }
}

class WorkerCMapReaderFactory {
  async fetch({ name }) {
    return { cMapData: await loadAsset(cmaps, `${name}.bcmap`), isCompressed: true };
  }
}

async function withTimeout(promise, milliseconds) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("Zeitlimit für die lokale Texterkennung überschritten.")), milliseconds);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

async function imageUrl(canvas) {
  const blob = await canvas.convertToBlob({ type: "image/png" });
  return await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

async function outlineChapters(pdf) {
  const entries = [];
  async function visit(items) {
    for (const item of items ?? []) {
      try {
        const destination = typeof item.dest === "string" ? await pdf.getDestination(item.dest) : item.dest;
        if (destination?.[0] != null) {
          const index = typeof destination[0] === "number" ? destination[0] : await pdf.getPageIndex(destination[0]);
          if (index >= 0 && index < pdf.numPages) entries.push({ title: item.title?.trim() || "Unbenanntes Kapitel", index });
        }
      } catch (error) {
        console.warn("PDF-Lesezeichen konnte nicht gelesen werden:", error);
      }
      await visit(item.items);
    }
  }
  await visit(await pdf.getOutline());
  entries.sort((a, b) => a.index - b.index);
  if (!entries.length) entries.push({ title: "Gesamte PDF", index: 0 });
  else if (entries[0].index > 0) entries.unshift({ title: "Seiten vor dem ersten Kapitel", index: 0 });
  return entries.map((entry, index) => ({
    chapter_index: index,
    chapter_title: entry.title,
    original_chapter_title: entry.title,
    start_page: entry.index,
    end_page: index + 1 < entries.length ? Math.max(entry.index + 1, entries[index + 1].index) : pdf.numPages,
  }));
}

function ocrLines(tsv) {
  const rows = tsv.split("\n");
  const columns = ["level", "page_num", "block_num", "par_num", "line_num", "word_num",
    "left", "top", "width", "height", "conf", "text"];
  if (rows[0].startsWith("level\t")) rows.shift();
  const index = Object.fromEntries(columns.map((name, i) => [name, i]));
  const lines = [];
  let lastKey = "";
  for (const row of rows) {
    const fields = row.split("\t");
    const text = fields[index.text]?.trim();
    if (fields[index.level] !== "5" || !text) continue;
    const key = ["block_num", "par_num", "line_num"].map((name) => fields[index[name]]).join(":");
    const height = Number(fields[index.height]) || 0;
    if (key !== lastKey) {
      lines.push({ text, height });
      lastKey = key;
    } else {
      lines.at(-1).text += ` ${text}`;
      lines.at(-1).height = Math.max(lines.at(-1).height, height);
    }
  }
  return lines.slice(0, 30);
}

function report(progress, message) {
  self.postMessage({ kind: "pdf-progress", progress, message });
}

async function analyze(file) {
  report(0.02, "PDF wird geöffnet…");
  if (typeof OffscreenCanvas === "undefined") throw new Error("Dieser Browser unterstützt die lokale PDF-Analyse nicht.");
  const bytes = await file.arrayBuffer();
  if (new TextDecoder().decode(bytes.slice(0, 5)) !== "%PDF-") throw new Error("Ungültige PDF-Datei.");
  const pdf = await pdfjs.getDocument({
    data: bytes, disableFontFace: true, useWorkerFetch: false,
    CanvasFactory: WorkerCanvasFactory, StandardFontDataFactory: WorkerStandardFontDataFactory,
    CMapReaderFactory: WorkerCMapReaderFactory,
  }).promise;
  let ocr;
  let ocrWarning = null;
  try {
    const chapters = await outlineChapters(pdf);
    const pages = [];
    const textLines = [];
    const ocrImages = [];
    const { info } = await pdf.getMetadata();
    for (let index = 0; index < pdf.numPages; index++) {
      report(0.05 + 0.55 * (index / pdf.numPages), `Seite ${index + 1} von ${pdf.numPages} wird gelesen…`);
      const page = await pdf.getPage(index + 1);
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: 1200 / Math.max(base.width, base.height) });
      const canvas = new OffscreenCanvas(Math.max(1, Math.round(viewport.width)), Math.max(1, Math.round(viewport.height)));
      await page.render({ canvasContext: canvas.getContext("2d", { alpha: false }), viewport }).promise;
      const preview = await imageUrl(canvas);
      const scale = 500 / Math.max(canvas.width, canvas.height);
      const small = new OffscreenCanvas(Math.max(1, Math.round(canvas.width * scale)), Math.max(1, Math.round(canvas.height * scale)));
      const ctx = small.getContext("2d", { willReadFrequently: true, alpha: false });
      ctx.drawImage(canvas, 0, 0, small.width, small.height);
      const pixels = ctx.getImageData(0, 0, small.width, small.height).data;
      let split = suggestSpread(small.width, small.height, pixels);
      let axis = split == null ? null : "horizontal";
      if (split == null && base.height >= 1000 && small.height > small.width) {
        split = suggestSpread(small.height, small.width, transposeRgba(small.width, small.height, pixels));
        if (split != null) axis = "vertical";
      }
      const indices = chapters.flatMap((chapter, i) => chapter.start_page <= index && index < chapter.end_page ? [i] : []);
      pages.push({ source_page: index, width: base.width, height: base.height, image_data_url: preview,
        suggested_split: split, suggested_axis: axis, chapter_indices: indices });
      for (const chapter of chapters) {
        if (chapter.start_page === index) {
          const top = new OffscreenCanvas(canvas.width, Math.max(1, Math.round(canvas.height / 5)));
          top.getContext("2d", { alpha: false }).drawImage(canvas, 0, 0);
          chapter.top_preview_data_url = await imageUrl(top);
        }
      }
      if (index < 2) {
        const text = await page.getTextContent();
        let line = "";
        let previousY = null;
        for (const item of text.items) {
          if (typeof item.str !== "string") continue;
          const y = item.transform?.[5];
          if (line && y != null && previousY != null && Math.abs(y - previousY) > 2) {
            textLines.push({ text: line.trim(), height: 0 });
            line = "";
          }
          line += `${line ? " " : ""}${item.str}`;
          previousY = y;
          if (item.hasEOL && line.trim()) {
            textLines.push({ text: line.trim(), height: 0 });
            line = "";
            previousY = null;
          }
        }
        if (line.trim()) textLines.push({ text: line.trim(), height: 0 });
        const ocrViewport = page.getViewport({ scale: 2400 / Math.max(base.width, base.height) });
        const header = new OffscreenCanvas(Math.round(ocrViewport.width), Math.min(600, Math.round(ocrViewport.height)));
        await page.render({ canvasContext: header.getContext("2d", { alpha: false }), viewport: ocrViewport }).promise;
        ocrImages.push(await header.convertToBlob({ type: "image/png" }));
      }
      page.cleanup();
    }
    let lines = [];
    let recognized = 0;
    const reportRecognition = (fraction) => report(
      0.7 + 0.25 * ((recognized + fraction) / ocrImages.length),
      `Text wird erkannt (Seite ${recognized + 1} von ${ocrImages.length})…`,
    );
    try {
      report(0.6, "Texterkennung wird geladen…");
      const response = await fetch(ocrLanguageUrl);
      if (!response.ok) throw new Error(`OCR-Sprachdaten: HTTP ${response.status}`);
      const language = new Uint8Array(await response.arrayBuffer());
      const cachePath = "libre-stage-score-ocr-v1";
      await set(`${cachePath}/eng.traineddata`, language);
      ocr = await withTimeout(createWorker("eng", 1, {
        workerPath: ocrWorkerUrl, corePath: ocrCoreUrl, workerBlobURL: false, cachePath,
        errorHandler: (error) => console.error("Texterkennung:", error),
        logger: ({ status, progress }) => {
          if (status === "recognizing text") reportRecognition(progress);
        },
      }), 60000);
      await withTimeout(ocr.setParameters({ tessedit_pageseg_mode: PSM.SPARSE_TEXT }), 60000);
      for (const image of ocrImages) {
        reportRecognition(0);
        const result = await withTimeout(ocr.recognize(image, {}, { tsv: true }), 60000);
        lines.push(...ocrLines(result.data.tsv));
        recognized++;
      }
    } catch (error) {
      ocrWarning = `Texterkennung nicht verfügbar: ${error?.message || String(error)}`;
    } finally {
      if (ocr) await ocr.terminate();
    }
    if (!lines.length) lines = textLines;
    return { source_filename: file.name, page_count: pdf.numPages, chapters, pages,
      title: info?.Title?.slice(0, 1024) || null, author: info?.Author?.slice(0, 1024) || null,
      lines: lines.slice(0, 60).map((line) => ({ text: line.text.slice(0, 2048), height: line.height })), ocrWarning };
  } finally {
    await pdf.destroy();
  }
}

self.onmessage = async ({ data }) => {
  if (!data.file) return;
  try {
    self.postMessage({ kind: "pdf-analysis", result: await analyze(data.file) });
  } catch (error) {
    self.postMessage({ kind: "pdf-analysis", error: error.message || "PDF konnte nicht analysiert werden." });
  }
};
