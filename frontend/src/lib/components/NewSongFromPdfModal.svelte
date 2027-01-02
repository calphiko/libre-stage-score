<script>
  import { goto } from "$app/navigation";
  import { tick } from "svelte";
  import { commitLocalSongPdfUpload, getInstruments, getSongMetadata } from "$lib/api.js";
  import { analyzeLocalPdf } from "$lib/localPdfUpload.js";
  import { mergeLocalPdfs } from "$lib/pdfMerge.js";
  import { showToast } from "$lib/toasts.js";
  import PdfPageEditor from "$lib/components/PdfPageEditor.svelte";
  import { removeUnassignedChapter, updateMappingsAfterBlockChange } from "$lib/pdfPagePlan.js";

  export let canManage = false;
  export let onOpen = () => {};
  export let toolbar = false;

  let showModal = false;
  let isDragActive = false;
  let instruments = [];
  $: sortedInstruments = [...instruments].sort((a, b) =>
    a.instrument_name.localeCompare(b.instrument_name, "de", { sensitivity: "base" })
  );
  let songMetadata = null;
  let isLoadingInstruments = false;
  let isAnalyzingPdf = false;
  let isMergingPdfs = false;
  let isSubmitting = false;
  let loadingProgress = 0;
  let loadingMessage = "";
  $: loadingPercent = Math.round(loadingProgress * 100);
  let uploadStep = "select";
  let uploadPreview = null;
  let pdfPreviewUrl = "";
  let isPdfPreviewExpanded = false;
  let chapterPreviewImage = null;
  let chapterPreviewDialog;
  let chapterMappings = [];
  let additionalChapters = [];
  let nextVoiceGroupNumber = 1;
  let pageRegions = [];
  let pagesConfirmed = false;
  $: allChapters = [...(uploadPreview?.chapters ?? []), ...additionalChapters];
  $: chapterLabels = Object.fromEntries(chapterMappings.map((mapping) => {
    const chapter = allChapters.find((item) => item.chapter_index === mapping.chapter_index);
    const chapterTitle = chapter?.original_chapter_title ?? chapter?.chapter_title ?? `Kapitel ${mapping.chapter_index + 1}`;
    const instrumentName = mapping.use_new_instrument
      ? mapping.new_instrument_name.trim()
      : instruments.find((instrument) => String(instrument.id) === mapping.instrument_id)?.instrument_name;
    const label = instrumentName && instrumentName !== chapterTitle ? `${instrumentName} – ${chapterTitle}` : chapterTitle;
    return [mapping.chapter_index, mapping.include ? label : `${label} (nicht importiert)`];
  }));
  let form = {
    file: null,
    default_new_instrument_tuning: "C",
    score_notes: "",
    name: "",
    tune: "",
    composer: "",
    arrangement: "",
    publisher: "",
    physical_storage_id: "",
    ensemble_id: "",
    kind_of_song_id: "",
    difficulty_level_id: "",
    song_rythm_id: "",
    score_completed: false,
    song_with_solo: false,
  };

  function resetFlow() {
    if (pdfPreviewUrl) {
      URL.revokeObjectURL(pdfPreviewUrl);
      pdfPreviewUrl = "";
    }
    showModal = false;
    isDragActive = false;
    isLoadingInstruments = false;
    isAnalyzingPdf = false;
    isMergingPdfs = false;
    isSubmitting = false;
    uploadStep = "select";
    uploadPreview = null;
    isPdfPreviewExpanded = false;
    chapterPreviewImage = null;
    chapterMappings = [];
    additionalChapters = [];
    nextVoiceGroupNumber = 1;
    pageRegions = [];
    pagesConfirmed = false;
    form = {
      file: null,
      default_new_instrument_tuning: "C",
      score_notes: "",
      name: "",
      tune: "",
      composer: "",
      arrangement: "",
      publisher: "",
      physical_storage_id: "",
      ensemble_id: "",
      kind_of_song_id: "",
      difficulty_level_id: "",
      song_rythm_id: "",
      score_completed: false,
      song_with_solo: false,
    };
  }

  function isPdfStoragePath(path) {
    return (path ?? "").toString().toLowerCase().endsWith(".pdf");
  }

  async function openModal() {
    if (!canManage) return;
    onOpen();
    showModal = true;
    try {
      isLoadingInstruments = true;
      const [loadedInstruments, loadedSongMetadata] = await Promise.all([
        getInstruments("editor"),
        getSongMetadata(),
      ]);
      instruments = loadedInstruments;
      songMetadata = loadedSongMetadata;
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      isLoadingInstruments = false;
    }
  }

  function closeModal() {
    if (isSubmitting || isAnalyzingPdf || isMergingPdfs) return;
    resetFlow();
  }

  function chapterDisplayRange(chapter) {
    return chapter.manual ? "Manuell zugeordnet" : `Quellseiten ${chapter.start_page + 1}-${chapter.end_page}`;
  }

  function togglePdfPreview(event = null) {
    if (event) {
      event.preventDefault();
      event.stopPropagation();
    }
    if (!pdfPreviewUrl || isAnalyzingPdf) return;
    isPdfPreviewExpanded = !isPdfPreviewExpanded;
  }

  async function openChapterPreview(event, image) {
    event.stopPropagation();
    chapterPreviewImage = image;
    await tick();
    if (chapterPreviewDialog && !chapterPreviewDialog.open) {
      chapterPreviewDialog.showModal();
    }
  }

  function closeChapterPreview(event = null) {
    event?.stopPropagation();
    if (chapterPreviewDialog?.open) {
      chapterPreviewDialog.close();
    }
  }

  function setAllChapterImportSelection(include) {
    chapterMappings = chapterMappings.map((mapping) => ({ ...mapping, include, auto_excluded_by_block: false }));
  }

  function setChapterImportSelection(chapterIndex, include) {
    chapterMappings = chapterMappings.map((mapping) => mapping.chapter_index === chapterIndex
      ? { ...mapping, include, auto_excluded_by_block: false }
      : mapping);
  }

  function handleBlockSelectionChange(chapterIndex, include, regions) {
    chapterMappings = updateMappingsAfterBlockChange(chapterMappings, regions, chapterIndex, include);
  }

  function addVoiceGroup() {
    const chapter_index = uploadPreview.chapters.length + additionalChapters.length;
    const chapter_title = `Zusätzliche Stimmgruppe ${nextVoiceGroupNumber++}`;
    additionalChapters = [...additionalChapters, { chapter_index, chapter_title, manual: true }];
    chapterMappings = [...chapterMappings, {
      chapter_index,
      include: true,
      use_new_instrument: true,
      instrument_id: instruments.length > 0 ? String(instruments[0].id) : "",
      new_instrument_name: "",
      new_instrument_tuning: form.default_new_instrument_tuning,
    }];
    pagesConfirmed = false;
  }

  function removeVoiceGroup(chapterIndex) {
    const updated = removeUnassignedChapter(additionalChapters, chapterMappings, pageRegions, chapterIndex);
    if (!updated) return;
    additionalChapters = updated.chapters;
    chapterMappings = updated.mappings;
    pageRegions = updated.regions;
    pagesConfirmed = false;
  }

  function initializeChapterMappings(preview) {
    chapterMappings = preview.chapters.map((chapter) => {
      const originalChapterTitle = chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`;
      const suggestedInstrumentId = chapter.suggested_instrument_id != null ? String(chapter.suggested_instrument_id) : "";
      const knownInstrumentId = instruments.some((instrument) => String(instrument.id) === suggestedInstrumentId)
        ? suggestedInstrumentId
        : "";

      if (knownInstrumentId) {
        return {
          chapter_index: chapter.chapter_index,
          include: true,
          use_new_instrument: false,
          instrument_id: knownInstrumentId,
          new_instrument_name: originalChapterTitle,
          new_instrument_tuning: chapter.suggested_instrument_tuning ?? form.default_new_instrument_tuning,
        };
      }
      return {
        chapter_index: chapter.chapter_index,
        include: true,
        use_new_instrument: true,
        instrument_id: instruments.length > 0 ? String(instruments[0].id) : "",
        new_instrument_name: originalChapterTitle,
        new_instrument_tuning: form.default_new_instrument_tuning,
      };
    });
  }

  function applySuggestedMetadata(preview) {
    const nextName = (preview?.suggested_song_name ?? "").toString().trim();
    const nextComposer = (preview?.suggested_composer ?? "").toString().trim();
    const nextArrangement = (preview?.suggested_arrangement ?? "").toString().trim();

    form = {
      ...form,
      name: nextName || form.name,
      composer: nextComposer || form.composer,
      arrangement: nextArrangement || form.arrangement,
    };
  }

  function selectUploadFile(file, confirmed = false) {
    if (!file || isSubmitting || isAnalyzingPdf || (isMergingPdfs && !confirmed)) return false;
    if (!isPdfStoragePath(file.name)) {
      showToast("Es sind nur PDF-Dateien erlaubt.", "error");
      return false;
    }
    if (!confirmed && uploadStep === "mapping" && uploadPreview && !confirm("Die aktuelle Zuordnung geht verloren. Neue PDF trotzdem auswählen?")) {
      return false;
    }
    if (pdfPreviewUrl) {
      URL.revokeObjectURL(pdfPreviewUrl);
    }
    pdfPreviewUrl = URL.createObjectURL(file);
    form.file = file;
    uploadStep = "select";
    uploadPreview = null;
    chapterMappings = [];
    additionalChapters = [];
    nextVoiceGroupNumber = 1;
    pageRegions = [];
    pagesConfirmed = false;
    return true;
  }

  function handleFileInputChange(event) {
    selectUploadFile(event.currentTarget.files?.[0] ?? null);
    event.currentTarget.value = "";
  }

  async function handleFolderInputChange(event) {
    const selected = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (!selected.length || isLoadingInstruments || isSubmitting || isAnalyzingPdf || isMergingPdfs) return;
    const files = selected
      .filter((file) => file.webkitRelativePath.split("/").length === 2 && isPdfStoragePath(file.name))
      .sort((a, b) => a.name.localeCompare(b.name, "de", { numeric: true, sensitivity: "base" }));
    if (!files.length) {
      showToast("Der ausgewählte Ordner enthält keine PDF-Dateien.", "error");
      return;
    }
    if (uploadStep === "mapping" && uploadPreview && !confirm("Die aktuelle Zuordnung geht verloren. Neuen Ordner trotzdem auswählen?")) {
      return;
    }
    const folderName = files[0].webkitRelativePath.split("/")[0];
    isMergingPdfs = true;
    showProgress(0, "PDFs werden vorbereitet…");
    try {
      const merged = await mergeLocalPdfs(files, showProgress);
      const file = new File([merged], `${folderName}.pdf`, { type: "application/pdf" });
      if (selectUploadFile(file, true)) await analyzePdf();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      isMergingPdfs = false;
    }
  }

  function handleDrop(event) {
    event.preventDefault();
    isDragActive = false;
    selectUploadFile(event.dataTransfer?.files?.[0] ?? null);
  }

  function showProgress(progress, message) {
    loadingProgress = progress;
    loadingMessage = message;
  }

  async function analyzePdf() {
    if (!canManage) {
      showToast("Nur Admins und Editoren dürfen Stücke anlegen.", "error");
      return;
    }
    if (!form.file) {
      showToast("Bitte eine PDF-Datei auswählen.", "error");
      return;
    }
    if (!isPdfStoragePath(form.file.name)) {
      showToast("Es sind nur PDF-Dateien erlaubt.", "error");
      return;
    }
    if (isAnalyzingPdf) return;

    isAnalyzingPdf = true;
    showProgress(0, "Analyse wird gestartet…");
    try {
      uploadPreview = await analyzeLocalPdf(form.file, showProgress);
      uploadStep = "mapping";
      additionalChapters = [];
      nextVoiceGroupNumber = 1;
      initializeChapterMappings(uploadPreview);
      applySuggestedMetadata(uploadPreview);
      if (uploadPreview.ocrWarning) showToast(`${uploadPreview.ocrWarning} Eingebetteter Text wird verwendet.`, "error");
      else showToast("PDF analysiert. Bitte Angaben prüfen und importieren.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      isAnalyzingPdf = false;
    }
  }

  async function createSongFromPdf() {
    if (!uploadPreview) {
      showToast("Bitte zuerst eine PDF analysieren.", "error");
      return;
    }
    if (!pagesConfirmed) {
      showToast("Bitte die Einzelseiten und ihre Zuordnung prüfen und bestätigen.", "error");
      return;
    }
    if (!form.name.trim()) {
      showToast("Bitte einen Titel für das Stück eingeben.", "error");
      return;
    }

    const selectedMappings = chapterMappings.filter((mapping) => mapping.include);
    if (selectedMappings.length === 0) {
      showToast("Bitte mindestens eine Stimme zum Import auswählen.", "error");
      return;
    }

    for (const mapping of selectedMappings) {
      if (!pageRegions.some((region) => region.include !== false && region.chapter_index === mapping.chapter_index)) {
        showToast(`Kapitel ${mapping.chapter_index + 1} enthält keine Ausgabeseite. Bitte eine Seite wiederherstellen oder das Kapitel abwählen.`, "error");
        return;
      }
      if (mapping.use_new_instrument) {
        if (!mapping.new_instrument_name.trim()) {
          showToast("Bitte für alle neuen Stimmen einen Namen angeben.", "error");
          return;
        }
      } else if (!mapping.instrument_id) {
        showToast("Bitte für alle Kapitel eine vorhandene Stimme auswählen.", "error");
        return;
      }
    }

    try {
      isSubmitting = true;
      const result = await commitLocalSongPdfUpload(form.file, {
        chapters: uploadPreview.chapters.map(({ chapter_title, start_page, end_page }) => ({ chapter_title, start_page, end_page })),
        name: form.name.trim(),
        tune: form.tune.trim() || null,
        composer: form.composer.trim() || null,
        arrangement: form.arrangement.trim() || null,
        publisher: form.publisher.trim() || null,
        physical_storage_id: form.physical_storage_id ? Number(form.physical_storage_id) : null,
        ensemble_id: form.ensemble_id ? Number(form.ensemble_id) : null,
        kind_of_song_id: form.kind_of_song_id ? Number(form.kind_of_song_id) : null,
        difficulty_level_id: form.difficulty_level_id ? Number(form.difficulty_level_id) : null,
        song_rythm_id: form.song_rythm_id ? Number(form.song_rythm_id) : null,
        score_completed: Boolean(form.score_completed),
        song_with_solo: Boolean(form.song_with_solo),
        score_notes: form.score_notes.trim() || null,
        additional_chapters: additionalChapters.map((chapter) => chapter.chapter_title),
        page_regions: pageRegions,
        mappings: chapterMappings.map((mapping) => ({
          chapter_index: mapping.chapter_index,
          include: Boolean(mapping.include),
          instrument_id: mapping.include ? (mapping.use_new_instrument ? null : Number(mapping.instrument_id)) : null,
          create_instrument_name: mapping.include && mapping.use_new_instrument ? mapping.new_instrument_name.trim() : null,
          create_instrument_tuning:
            mapping.include && mapping.use_new_instrument ? mapping.new_instrument_tuning.trim() || "C" : null,
        })),
      });
      showToast(`Stück "${result.song?.name ?? form.name.trim()}" wurde angelegt.`, "ok");
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("songs:changed"));
      }
      resetFlow();
      goto("/songs");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      isSubmitting = false;
    }
  }
</script>

{#if canManage}
  <button
    class="secondary"
    class:app-header__quick-action={!toolbar}
    class:toolbar-action={toolbar}
    onclick={openModal}
    aria-label="Neues Stück per PDF anlegen"
    title="Neues Stück per PDF anlegen"
  >
    &#9835;+
  </button>
{/if}

{#if showModal}
  <div class="modal-backdrop">
    <div
      class="modal form-dialog"
      role="dialog"
      tabindex="0"
      aria-modal="true"
      aria-busy={isAnalyzingPdf || isMergingPdfs}
      aria-labelledby="create-song-pdf-title"
      onkeydown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          closeModal();
        }
      }}
    >
      {#if isAnalyzingPdf || isMergingPdfs}
        <div class="modal-loading-overlay">
          <div
            class="progress-ring"
            style:--progress="{loadingPercent}%"
            role="progressbar"
            aria-label={isAnalyzingPdf ? "PDF wird analysiert" : "PDFs werden zusammengeführt"}
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={loadingPercent}
          >
            <span>{loadingPercent}%</span>
          </div>
          <span>{isAnalyzingPdf ? "PDF wird analysiert…" : "PDFs werden zusammengeführt…"}</span>
          <small class="loading-note" aria-live="polite">{loadingMessage}</small>
        </div>
      {/if}
      <div class="row" style="justify-content: space-between; align-items: center;">
        <h3 id="create-song-pdf-title" style="margin: 0;">Neues Stück aus PDF</h3>
        <button type="button" class="secondary" onclick={closeModal} aria-label="Schließen" title="Schließen">✕</button>
      </div>

      <div class="card">
        <div class="row">
          <div style="flex: 1 1 240px;">
            <label for="new-song-upload-default-tuning">Standard-Stimmung für neue Stimmen</label>
            <input
              id="new-song-upload-default-tuning"
              placeholder="z. B. C oder Bb"
              bind:value={form.default_new_instrument_tuning}
            />
          </div>
          <div
            style="flex: 2 1 420px;"
            class={`drop-zone ${isDragActive ? "active" : ""}`}
            role="region"
            aria-label="PDF Drag-and-Drop Upload-Bereich"
            ondragenter={() => (isDragActive = true)}
            ondragleave={() => (isDragActive = false)}
            ondragover={(event) => event.preventDefault()}
            ondrop={handleDrop}
          >
            <label for="new-song-upload-file">PDF-Datei</label>
            <input
              id="new-song-upload-file"
              type="file"
              accept=".pdf,application/pdf"
              onchange={handleFileInputChange}
              disabled={isLoadingInstruments || isSubmitting || isAnalyzingPdf || isMergingPdfs}
            />
            <p style="margin: 0.5rem 0 0 0;">Datei hier hineinziehen oder per Dateiauswahl wählen.</p>
            <label for="new-song-upload-folder">Oder PDF-Ordner auswählen</label>
            <input
              id="new-song-upload-folder"
              type="file"
              webkitdirectory
              multiple
              onchange={handleFolderInputChange}
              disabled={isLoadingInstruments || isSubmitting || isAnalyzingPdf || isMergingPdfs}
            />
            <p style="margin: 0.5rem 0 0 0;">PDFs direkt im Ordner werden nach Dateinamen sortiert und als Kapitel zusammengeführt. Unterordner werden nicht eingelesen.</p>
            {#if form.file}
              <p style="margin: 0.25rem 0 0 0;"><strong>Ausgewählt:</strong> {form.file.name}</p>
            {/if}
            {#if pdfPreviewUrl}
              <div
                class="pdf-preview-toggle inline-pdf-preview"
                role="button"
                tabindex="0"
                onclick={(event) => togglePdfPreview(event)}
                onkeydown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    togglePdfPreview(event);
                  }
                }}
                aria-label="PDF Vorschau vergrößern"
              >
                <embed src={pdfPreviewUrl} type="application/pdf" title="PDF Vorschau" />
              </div>
            {/if}
            {#if uploadStep === "mapping" && uploadPreview}
              <p style="margin: 0.25rem 0 0 0;">
                <strong>PDF eingelesen:</strong> {uploadPreview.chapters.length} Kapitel erkannt ({uploadPreview.page_count}
                Seiten)
              </p>
            {/if}
          </div>
        </div>
        <p style="margin-top: 1rem;">
          <button onclick={analyzePdf} disabled={isLoadingInstruments || isSubmitting || isAnalyzingPdf || isMergingPdfs}>PDF analysieren</button>
        </p>
      </div>

      {#if isPdfPreviewExpanded && pdfPreviewUrl}
        <div
          class="pdf-preview-overlay"
          role="dialog"
          aria-modal="true"
          tabindex="0"
          aria-label="Große PDF Vorschau"
          onclick={(event) => {
            if (event.target === event.currentTarget) togglePdfPreview(event);
          }}
          onkeydown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              togglePdfPreview(event);
            }
          }}
        >
          <div class="pdf-preview-overlay__content">
            <div class="pdf-preview-overlay__header">
              <strong>PDF Vorschau</strong>
              <button type="button" class="secondary" onclick={(event) => togglePdfPreview(event)} aria-label="Schließen" title="Schließen">✕</button>
            </div>
            <embed src={pdfPreviewUrl} type="application/pdf" title="Große PDF Vorschau" />
          </div>
        </div>
      {/if}

      <dialog
        bind:this={chapterPreviewDialog}
        class="chapter-preview-dialog"
        aria-label="Vergrößerte Stimmvorschau"
        onclick={(event) => {
          if (event.target === event.currentTarget) closeChapterPreview(event);
        }}
        onclose={() => (chapterPreviewImage = null)}
      >
        <div class="chapter-preview-dialog__content">
          <button type="button" class="secondary" onclick={closeChapterPreview} aria-label="Schließen">✕</button>
          {#if chapterPreviewImage}
            <img src={chapterPreviewImage} alt="Vergrößerte Vorschau des oberen Seitenbereichs" />
          {/if}
        </div>
      </dialog>

      {#if uploadStep === "mapping" && uploadPreview}
        <div class="modal-subgrid">
          <div class="card">
            <div class="metadata-header">
              <h4 style="margin: 0;">Erkannte Stückdaten</h4>
            </div>
            <div class="metadata-grid">
              <div class="metadata-fields">
                <label>
                  <span>Titel</span>
                  <input bind:value={form.name} placeholder="Titel" />
                </label>
                <label>
                  <span>Tonart</span>
                  <input bind:value={form.tune} placeholder="z. B. C, Bb, Eb" />
                </label>
                <label>
                  <span>Komponist</span>
                  <input bind:value={form.composer} placeholder="Komponist" />
                </label>
                <label>
                  <span>Arrangeur</span>
                  <input bind:value={form.arrangement} placeholder="Arrangeur" />
                </label>
                <label>
                  <span>Verlag</span>
                  <input bind:value={form.publisher} placeholder="Verlag" />
                </label>
                <label>
                  <span>Besetzung</span>
                  <select bind:value={form.ensemble_id}>
                    <option value="">Keine Auswahl</option>
                    {#each songMetadata?.ensembles ?? [] as ensemble}
                      <option value={String(ensemble.id)}>{ensemble.name}</option>
                    {/each}
                  </select>
                </label>
                <label>
                  <span>Art des Stücks</span>
                  <select bind:value={form.kind_of_song_id}>
                    <option value="">Keine Auswahl</option>
                    {#each songMetadata?.kinds ?? [] as kind}
                      <option value={String(kind.id)}>{kind.name}</option>
                    {/each}
                  </select>
                </label>
                <label>
                  <span>Schwierigkeitsgrad</span>
                  <select bind:value={form.difficulty_level_id}>
                    <option value="">Keine Auswahl</option>
                    {#each songMetadata?.difficulty_levels ?? [] as level}
                      <option value={String(level.id)}>{level.name}</option>
                    {/each}
                  </select>
                </label>
                <label>
                  <span>Rhythmus</span>
                  <select bind:value={form.song_rythm_id}>
                    <option value="">Keine Auswahl</option>
                    {#each songMetadata?.rhythms ?? [] as rhythm}
                      <option value={String(rhythm.id)}>{rhythm.name}</option>
                    {/each}
                  </select>
                </label>
                <label>
                  <span>Physischer Aufbewahrungsort</span>
                  <select bind:value={form.physical_storage_id}>
                    <option value="">Keine Auswahl</option>
                    {#each songMetadata?.physical_storages ?? [] as storage}
                      <option value={String(storage.id)}>{storage.storage_path || storage.notes || `#${storage.id}`}</option>
                    {/each}
                  </select>
                </label>
                <label>
                  <span><input type="checkbox" bind:checked={form.score_completed} /> Notenmaterial vollständig</span>
                </label>
                <label>
                  <span><input type="checkbox" bind:checked={form.song_with_solo} /> Stück enthält ein Solo</span>
                </label>
                <label>
                  <span>Notizen für importierte Stimmen</span>
                  <input bind:value={form.score_notes} placeholder="z. B. nur bestimmte Seiten/Anmerkungen" />
                </label>
              </div>
            </div>
          </div>

          <PdfPageEditor preview={uploadPreview} chapters={allChapters} chapterLabels={chapterLabels} onBlockSelectionChange={handleBlockSelectionChange} bind:regions={pageRegions} bind:confirmed={pagesConfirmed}>
            <div slot="controls">
              <button type="button" class="secondary" onclick={addVoiceGroup}>Stimmgruppe hinzufügen</button>
              <p>Seiten lassen sich über „Kapitel“ einer zusätzlichen Stimmgruppe zuordnen.</p>
              <label>
                <input
                  type="checkbox"
                  checked={chapterMappings.length > 0 && chapterMappings.every((mapping) => mapping.include)}
                  onchange={(event) => setAllChapterImportSelection(event.currentTarget.checked)}
                />
                Alle Stimmen importieren
              </label>
            </div>
            <svelte:fragment slot="chapter-mapping" let:chapter>
              {@const index = chapterMappings.findIndex((mapping) => mapping.chapter_index === chapter.chapter_index)}
              {#if index >= 0}
                <div class="chapter-mapping">
                  <div class="chapter-mapping__options">
                    <label>
                      <input type="checkbox" checked={chapterMappings[index].include} onchange={(event) => setChapterImportSelection(chapter.chapter_index, event.currentTarget.checked)} />
                      Stimme importieren
                    </label>
                    <span>Kapitel: {chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`} · {chapterDisplayRange(chapter)}</span>
                    {#if chapter.manual}
                      <button
                        type="button"
                        class="secondary"
                        disabled={pageRegions.some((region) => region.chapter_index === chapter.chapter_index)}
                        title="Zum Entfernen zuerst alle zugeordneten Seiten einer anderen Gruppe zuweisen"
                        onclick={() => removeVoiceGroup(chapter.chapter_index)}
                      >Stimmgruppe entfernen</button>
                    {/if}
                    {#if chapter.top_preview_data_url}
                      <button
                        type="button"
                        class="secondary"
                        onclick={(event) => openChapterPreview(event, chapter.top_preview_data_url)}
                        aria-label={`Stimmvorschau für ${chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`} vergrößern`}
                      >Stimmvorschau</button>
                    {/if}
                  </div>
                  {#if chapterMappings[index].include}
                    <label>
                      <input type="checkbox" bind:checked={chapterMappings[index].use_new_instrument} />
                      Neue Stimme anlegen
                    </label>
                    <div class="chapter-mapping__fields">
                      {#if chapterMappings[index].use_new_instrument}
                        <label>
                          <span>Neue Stimme</span>
                          <input placeholder="Neue Stimme" bind:value={chapterMappings[index].new_instrument_name} />
                        </label>
                        <label>
                          <span>Stimmung</span>
                          <input placeholder="Stimmung" bind:value={chapterMappings[index].new_instrument_tuning} />
                        </label>
                      {:else}
                        <label>
                          <span>Vorhandene Stimme</span>
                          <select bind:value={chapterMappings[index].instrument_id}>
                            <option value="">-- bitte wählen --</option>
                            {#each sortedInstruments as instrument}
                              <option value={String(instrument.id)}>
                                {instrument.instrument_name} ({instrument.instrument_tuning})
                              </option>
                            {/each}
                          </select>
                        </label>
                      {/if}
                    </div>
                    {#if chapter.suggested_instrument_name}
                      <span class="mapping-hint">
                        Vorschlag: {chapter.suggested_instrument_name}
                        {#if chapter.suggested_instrument_tuning}
                          ({chapter.suggested_instrument_tuning})
                        {/if}
                      </span>
                    {/if}
                  {/if}
                </div>
              {/if}
            </svelte:fragment>
          </PdfPageEditor>
        </div>
        <div class="modal-actions">
          <button onclick={createSongFromPdf} disabled={isSubmitting}>Stück anlegen</button>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .toolbar-action {
    min-width: 2.5rem;
    width: 2.5rem;
    height: 2.5rem;
    padding: 0.15rem;
    line-height: 1;
    border: 1px solid var(--color-surface-700);
    border-radius: 4px;
  }

  .app-header__quick-action {
    min-width: 2.2rem;
    padding: 0.15rem 0.45rem;
    line-height: 1;
    font-size: 0.9rem;
  }

  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: oklch(0 0 0 / 0.72);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 1000;
    padding: 1rem;
  }

  .modal {
    position: relative;
    width: min(1200px, 100%);
    max-height: 90vh;
    overflow: auto;
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
    padding: 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }

  .modal-loading-overlay {
    position: absolute;
    inset: 0;
    z-index: 2;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-direction: column;
    gap: 0.75rem;
    background: color-mix(in oklab, var(--color-surface-900) 92%, transparent);
    backdrop-filter: blur(2px);
    font-weight: 600;
    color: var(--color-surface-100);
  }

  .progress-ring {
    display: grid;
    place-items: center;
    width: 5rem;
    height: 5rem;
    border-radius: 50%;
    background: conic-gradient(var(--color-primary-400) var(--progress), var(--color-surface-700) 0);
  }

  .progress-ring span {
    display: grid;
    place-items: center;
    width: 4.3rem;
    height: 4.3rem;
    border-radius: 50%;
    background: var(--color-surface-900);
    font-size: 0.95rem;
  }

  .loading-note {
    max-width: 90%;
    text-align: center;
    overflow-wrap: anywhere;
    font-weight: 400;
    color: var(--color-surface-300);
  }

  .modal-subgrid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 0.75rem;
  }

  .metadata-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 1rem;
    margin-bottom: 0.75rem;
  }

  .pdf-preview-toggle {
    padding: 0;
    border: 1px solid var(--color-surface-700);
    border-radius: 8px;
    overflow: hidden;
    background: transparent;
    cursor: pointer;
  }

  .pdf-preview-toggle embed {
    display: block;
    width: 100%;
    height: 100%;
    min-height: 100%;
    pointer-events: none;
  }

  .pdf-preview-overlay {
    position: fixed;
    inset: 0;
    background: oklch(0 0 0 / 0.78);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 1100;
    padding: 1rem;
  }

  .pdf-preview-overlay__content {
    width: min(1100px, 100%);
    height: min(90vh, 900px);
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    padding: 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
  }

  .pdf-preview-overlay__header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
  }

  .pdf-preview-overlay__content embed {
    flex: 1;
    width: 100%;
    min-height: 0;
    border: 1px solid var(--color-surface-700);
    border-radius: 8px;
    background: var(--color-surface-900);
    pointer-events: none;
  }

  .chapter-preview-dialog {
    max-width: 98vw;
    max-height: 98vh;
    padding: 0;
    overflow: visible;
    border: 0;
    background: transparent;
  }

  .chapter-preview-dialog::backdrop {
    background: oklch(0 0 0 / 0.82);
  }

  .chapter-preview-dialog__content {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 0.5rem;
    max-width: calc(98vw - 1.5rem);
    max-height: calc(98vh - 1.5rem);
    padding: 0.75rem;
    overflow: auto;
    border-radius: 8px;
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
  }

  .chapter-preview-dialog__content img {
    display: block;
    width: min(96vw, 1500px);
    height: auto;
    max-width: 100%;
    max-height: calc(94vh - 3rem);
    object-fit: contain;
  }

  .metadata-grid {
    display: flex;
    gap: 1rem;
  }

  .metadata-fields {
    flex: 1;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
    align-items: end;
    gap: 0.75rem;
  }

  .pdf-preview-box {
    width: 210px;
    min-width: 210px;
    height: 160px;
    border: 1px solid var(--color-surface-700);
    border-radius: 8px;
    overflow: hidden;
    background: var(--color-surface-900);
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .pdf-preview-box embed {
    width: 100%;
    height: 100%;
    display: block;
    border: none;
    background: white;
    pointer-events: none;
  }

  .inline-pdf-preview {
    width: min(220px, 100%);
    height: 160px;
    margin-top: 0.75rem;
    border: 1px solid var(--color-surface-700);
    border-radius: 8px;
    overflow: hidden;
    background: var(--color-surface-900);
  }

  .inline-pdf-preview embed {
    width: 100%;
    height: 100%;
    display: block;
    border: none;
    background: white;
    pointer-events: none;
  }

  .drop-zone {
    border: 2px dashed var(--color-surface-700);
    border-radius: 4px;
    padding: 1rem;
    background: var(--color-surface-900);
    transition: border-color 0.15s ease-in-out, background 0.15s ease-in-out;
  }

  .drop-zone.active {
    border-color: var(--color-primary-400);
    background: color-mix(in oklab, var(--color-primary-500) 14%, var(--color-surface-900));
  }

  .mapping-hint {
    display: block;
    margin-top: 0.35rem;
    color: var(--color-surface-300);
    font-size: 0.85rem;
    line-height: 1.4;
  }

  .chapter-mapping {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 0.5rem;
    margin-top: 0.75rem;
  }

  .chapter-mapping__options {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 1rem;
  }

  .chapter-mapping__fields {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
    width: 100%;
  }

  .chapter-mapping__fields label {
    flex: 1 1 180px;
    max-width: 300px;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }
</style>
