export async function mergeLocalPdfs(files, onProgress = () => {}) {
  if (!files.length) throw new Error("Bitte mindestens eine PDF-Datei auswählen.");
  const { PDFDocument, PDFHexString, PDFName } = await import("pdf-lib");
  const merged = await PDFDocument.create();
  const entries = [];
  for (const [index, file] of files.entries()) {
    onProgress(0.9 * (index / files.length), `Datei ${index + 1} von ${files.length}: ${file.name}`);
    const bytes = await file.arrayBuffer();
    const header = new TextDecoder().decode(bytes.slice(0, 5));
    if (header !== "%PDF-") throw new Error(`Ungültige PDF-Datei: ${file.name}`);
    const source = await PDFDocument.load(bytes);
    if (!source.getPageCount()) throw new Error(`PDF enthält keine Seiten: ${file.name}`);
    const pages = await merged.copyPages(source, source.getPageIndices());
    for (const page of pages) merged.addPage(page);
    entries.push({ title: file.name.replace(/\.pdf$/i, ""), page: pages[0] });
  }
  onProgress(0.9, "Zusammengeführte PDF wird gespeichert…");
  const context = merged.context;
  const root = context.obj({ Type: "Outlines", Count: entries.length });
  const rootRef = context.register(root);
  const refs = entries.map(() => context.nextRef());
  entries.forEach((entry, index) => {
    const item = context.obj({
      Title: PDFHexString.fromText(entry.title),
      Parent: rootRef,
      Dest: [entry.page.ref, PDFName.of("Fit")],
    });
    if (index) item.set(PDFName.of("Prev"), refs[index - 1]);
    if (index + 1 < refs.length) item.set(PDFName.of("Next"), refs[index + 1]);
    context.assign(refs[index], item);
  });
  root.set(PDFName.of("First"), refs[0]);
  root.set(PDFName.of("Last"), refs.at(-1));
  merged.catalog.set(PDFName.of("Outlines"), rootRef);
  return new Blob([await merged.save()], { type: "application/pdf" });
}
