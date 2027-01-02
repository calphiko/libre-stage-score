import { getLocalPdfSuggestions } from "./api.js";

let nextPreviewId = 0;

export async function analyzeLocalPdf(file, onProgress = () => {}) {
  const worker = new Worker(new URL("./pdfAnalysis.worker.js", import.meta.url), { type: "module" });
  let preview;
  try {
    preview = await new Promise((resolve, reject) => {
      worker.onmessage = ({ data }) => {
        if (data.kind === "pdf-progress") onProgress(data.progress, data.message);
        if (data.kind !== "pdf-analysis") return;
        if (data.error) reject(new Error(data.error));
        else resolve(data.result);
      };
      worker.onerror = (event) => reject(new Error(event.message || "PDF-Analyse fehlgeschlagen."));
      worker.onmessageerror = () => reject(new Error("PDF-Analyse konnte nicht gelesen werden."));
      worker.postMessage({ file });
    });
  } finally {
    worker.terminate();
  }
  onProgress(0.97, "Instrumente und Angaben werden zugeordnet…");
  const suggestions = await getLocalPdfSuggestions({
    filename: file.name, title: preview.title, author: preview.author, lines: preview.lines,
    chapter_titles: preview.chapters.map((chapter) => chapter.chapter_title),
  });
  for (const [index, chapter] of preview.chapters.entries()) {
    const instrument = suggestions.instruments[index];
    chapter.suggested_instrument_id = instrument?.id ?? null;
    chapter.suggested_instrument_name = instrument?.name ?? null;
    chapter.suggested_instrument_tuning = instrument?.tuning ?? null;
  }
  return { ...preview, ...suggestions, upload_token: ++nextPreviewId };
}
