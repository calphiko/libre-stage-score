import assert from "node:assert/strict";
import test from "node:test";
import { PDFArray, PDFDict, PDFDocument, PDFName } from "pdf-lib";
import { mergeLocalPdfs } from "../src/lib/pdfMerge.js";

async function file(name, pages) {
  const pdf = await PDFDocument.create();
  for (let i = 0; i < pages; i++) pdf.addPage([595, 842]);
  return new File([await pdf.save()], name, { type: "application/pdf" });
}

test("merges PDFs in order with Unicode chapter bookmarks", async () => {
  const blob = await mergeLocalPdfs([await file("Flöte.pdf", 2), await file("Horn.pdf", 1)]);
  const pdf = await PDFDocument.load(await blob.arrayBuffer());
  assert.equal(pdf.getPageCount(), 3);
  const outline = pdf.catalog.lookup(PDFName.of("Outlines"), PDFDict);
  const first = outline.lookup(PDFName.of("First"), PDFDict);
  const second = first.lookup(PDFName.of("Next"), PDFDict);
  assert.equal(first.lookup(PDFName.of("Title")).decodeText(), "Flöte");
  assert.equal(second.lookup(PDFName.of("Title")).decodeText(), "Horn");
  assert.equal(first.lookup(PDFName.of("Dest"), PDFArray).get(0).toString(), pdf.getPage(0).ref.toString());
  assert.equal(second.lookup(PDFName.of("Dest"), PDFArray).get(0).toString(), pdf.getPage(2).ref.toString());
});

test("rejects empty input and invalid PDFs", async () => {
  await assert.rejects(mergeLocalPdfs([]), /mindestens eine/);
  await assert.rejects(mergeLocalPdfs([new File(["invalid"], "bad.pdf")]), /Ungültige PDF-Datei/);
});
