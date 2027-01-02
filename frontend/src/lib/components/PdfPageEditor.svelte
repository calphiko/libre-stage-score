<script>
  import { tick } from "svelte";
  import { initialPageRegions, regionsForPage, groupPageRegions, chaptersWithoutRegions, splitMode, changePageSplit, changeSplitPosition, movePageRegion, reorderPageRegion, setPageGroupIncluded, setPageRegionIncluded, blockSplitPages, setBlockSplit } from "$lib/pdfPagePlan.js";

  export let preview;
  export let regions = [];
  export let confirmed = false;
  export let chapterLabels = {};
  export let chapters = preview.chapters;
  export let onBlockSelectionChange = () => {};

  let groupByChapter = true;
  let pageEditor;
  let initialized = null;
  let zoomDialog;
  let zoomRegion = null;
  let draggedIndex = null;
  let selectedIndex = null;
  let dragOverZone = null;
  $: groups = groupPageRegions(regions);
  $: displayGroups = groupByChapter
    ? groups
    : groups.length
      ? [{ chapterIndex: null, entries: groups.flatMap((group) => group.entries) }]
      : [];
  $: unassignedChapters = chaptersWithoutRegions(chapters, regions);
  $: outputCount = regions.filter((region) => region.include !== false).length;
  $: firstOutputIndex = regions.findIndex((region) => region.include !== false);
  $: lastOutputIndex = regions.reduce((last, region, index) => region.include === false ? last : index, -1);
  $: if (preview && preview !== initialized) {
    initialized = preview;
    regions = initialPageRegions(preview);
    confirmed = false;
  }

  function pageRegions(page) {
    return regionsForPage(regions, page);
  }

  function splitPage(page, mode) {
    regions = changePageSplit(regions, page, mode);
    selectedIndex = null;
    confirmed = false;
  }

  function splitBlock(chapterIndex, enabled) {
    regions = setBlockSplit(regions, preview.pages, chapterIndex, enabled);
    selectedIndex = null;
    confirmed = false;
  }

  function setSplit(page, value) {
    regions = changeSplitPosition(regions, page, value);
    confirmed = false;
  }

  function move(index, direction) {
    const selectedRegion = selectedIndex === null ? null : regions[selectedIndex];
    const reordered = movePageRegion(regions, index, direction);
    if (reordered === regions) return;
    regions = reordered;
    selectedIndex = selectedRegion === null ? null : regions.indexOf(selectedRegion);
    confirmed = false;
  }

  async function moveWithArrowKeys(event, index) {
    if (selectedIndex !== index || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    move(index, event.key === "ArrowLeft" ? -1 : 1);
    await tick();
    pageEditor?.querySelector(`[data-region-index="${selectedIndex}"] .drag-handle`)?.focus();
  }

  function selectPage(index) {
    selectedIndex = selectedIndex === index ? null : index;
  }

  function startDrag(event, index) {
    draggedIndex = index;
    selectedIndex = index;
    event.dataTransfer?.setData("text/plain", String(index));
    if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
  }

  function allowDrop(event, index, zone) {
    if (regions[index]?.include === false) return;
    event.preventDefault();
    if (draggedIndex !== null) dragOverZone = zone;
  }

  function drop(event, index, after) {
    event.preventDefault();
    if (draggedIndex !== null) {
      const draggedRegion = regions[draggedIndex];
      const reordered = reorderPageRegion(regions, draggedIndex, index, after);
      if (reordered !== regions) {
        regions = reordered;
        selectedIndex = regions.indexOf(draggedRegion);
        confirmed = false;
      }
    }
    draggedIndex = null;
    dragOverZone = null;
  }

  function setChapter(index, value) {
    regions = regions.map((region, i) => i === index ? { ...region, chapter_index: Number(value) } : region);
    onBlockSelectionChange(Number(value), true, regions);
    confirmed = false;
  }

  function setIncluded(index, include) {
    regions = setPageRegionIncluded(regions, index, include);
    if (!include && selectedIndex === index) selectedIndex = null;
    if (include) onBlockSelectionChange(regions[index].chapter_index, true, regions);
    confirmed = false;
  }

  function setGroupIncluded(group, include) {
    regions = setPageGroupIncluded(regions, group, include);
    if (!include && group.entries.some((entry) => entry.index === selectedIndex)) selectedIndex = null;
    onBlockSelectionChange(group.chapterIndex, include, regions);
    confirmed = false;
  }

  function cropStyle(region) {
    const page = preview.pages[region.source_page];
    const horizontal = region.right - region.left;
    const vertical = region.bottom - region.top;
    const x = horizontal === 1 ? 0 : 100 * region.left / (1 - horizontal);
    const y = vertical === 1 ? 0 : 100 * region.top / (1 - vertical);
    return `aspect-ratio: ${page.width * horizontal} / ${page.height * vertical}; background-image: url("${page.image_data_url}"); background-size: ${100 / horizontal}% ${100 / vertical}%; background-position: ${x}% ${y}%;`;
  }

  async function zoom(region) {
    zoomRegion = { ...region };
    await tick();
    zoomDialog?.showModal();
  }
</script>

<section bind:this={pageEditor} class:drag-active={draggedIndex !== null} class="page-editor" aria-label="PDF-Seiten bearbeiten">
  {#key preview.upload_token}
  <details>
  <summary>Einzelseiten prüfen</summary>
  <p>Trennungen sind Vorschläge. Bitte alle Seiten, die Reihenfolge und die Stimmenzuordnung prüfen. Einzelseiten im Querformat nicht teilen.</p>
  <div class="sources">
    {#each preview.pages as page (page.source_page)}
      {@const parts = pageRegions(page)}
      <div class="source">
        <strong>Quellseite {page.source_page + 1}</strong>
        <img src={page.image_data_url} alt="Quellseite {page.source_page + 1}" />
        {#if page.chapter_indices.length > 1}
          <p>Mehrere Kapitel beginnen auf dieser Seite. Bitte Ausschnitte den Stimmen zuordnen.</p>
        {/if}
        <label>
          Aufteilung
          <select value={splitMode(parts)} disabled={parts.some((part) => part.include === false)} onchange={(event) => splitPage(page, event.currentTarget.value)}>
            <option value="none">Eine Seite</option>
            <option value="horizontal">Links und rechts</option>
            <option value="vertical">Oben und unten</option>
          </select>
        </label>
        {#if parts.some((part) => part.include === false)}
          <p>Entfernte Ausschnitte dieser Seite zuerst wiederherstellen, um die Aufteilung zu ändern.</p>
        {/if}
        {#if parts.length === 2}
          {@const position = splitMode(parts) === "vertical" ? parts[0].bottom : parts[0].right}
          <label>
            Schnittposition: {Math.round(position * 100)} %
            <input type="range" min="10" max="90" value={position * 100} disabled={parts.some((part) => part.include === false)} oninput={(event) => setSplit(page, event.currentTarget.value)} />
          </label>
        {/if}
      </div>
    {/each}
  </div>
  </details>
  {/key}

  <h4>Ausgabeseiten und Reihenfolge</h4>
  <p>Ausgabeseiten können nach Stimmen/Kapiteln gruppiert oder in einer gemeinsamen Liste angezeigt werden. Die Auswahl eines Blocks betrifft nur dessen Seiten; eine abgewählte Stimme wird nicht importiert.</p>
  <slot name="controls" />
  <label class="group-toggle">
    <input type="checkbox" bind:checked={groupByChapter} />
    Nach Stimmen/Kapiteln gruppieren
  </label>
  {#if !groupByChapter && $$slots["chapter-mapping"]}
    <details class="ungrouped-mappings">
      <summary>Stimmenzuordnung nach Kapitel</summary>
      {#each chapters as chapter (chapter.chapter_index)}
        <div class="ungrouped-mapping">
          <slot name="chapter-mapping" {chapter} />
        </div>
      {/each}
    </details>
  {/if}
  {#if outputCount > 0}
    <div class:drag-over={dragOverZone === "start"} class="drop-zone edge-drop-zone" role="group" aria-label="Dropzone am Anfang der Ausgabeseiten" ondragover={(event) => allowDrop(event, firstOutputIndex, "start")} ondrop={(event) => drop(event, firstOutputIndex, false)}>Am Anfang ablegen</div>
  {/if}
  {#each displayGroups as group}
    {@const chapter = groupByChapter ? chapters.find((item) => item.chapter_index === group.chapterIndex) : null}
    {@const label = groupByChapter ? chapterLabels[group.chapterIndex] || chapter?.chapter_title || `Kapitel ${group.chapterIndex + 1}` : "Alle Ausgabeseiten"}
    <section class="output-group" aria-label={groupByChapter ? `Stimme: ${label}` : label}>
      {#if groupByChapter}
        <h5>Stimme: {label}</h5>
        <label class="group-toggle">
          <input
            type="checkbox"
            checked={group.entries.some(({ region }) => region.include !== false)}
            indeterminate={group.entries.some(({ region }) => region.include !== false) && group.entries.some(({ region }) => region.include === false)}
            onchange={(event) => setGroupIncluded(group, event.currentTarget.checked)}
            aria-label={`Alle Seiten dieses Blocks für ${label} auswählen`}
          />
          Alle Seiten dieses Blocks auswählen ({group.entries.filter(({ region }) => region.include !== false).length}/{group.entries.length})
        </label>
        {@const splitPages = blockSplitPages(regions, preview.pages, group.chapterIndex)}
        {#if splitPages.length}
          {@const splitCount = splitPages.filter((page) => regions.filter((region) => region.source_page === page.source_page).length === 2).length}
          <label class="group-toggle">
            <input
              type="checkbox"
              checked={splitCount > 0}
              indeterminate={splitCount > 0 && splitCount < splitPages.length}
              onchange={(event) => splitBlock(group.chapterIndex, event.currentTarget.checked)}
              aria-label={`Doppelseiten für ${label} teilen`}
            />
            Doppelseiten teilen
          </label>
        {/if}
      {/if}
      {#if chapter}
        <slot name="chapter-mapping" {chapter} />
      {/if}
      {#if group.entries.every(({ region }) => region.include === false)}
        <p>Alle Seiten dieses Abschnitts wurden entfernt und können wiederhergestellt werden.</p>
      {/if}
      <div class="outputs">
        {#each group.entries as { region, index, outputIndex }}
          {@const removed = region.include === false}
          <div class:removed class:selected={selectedIndex === index} class="output" data-region-index={index} role="group" aria-label={removed ? `Entfernter Ausschnitt aus Quellseite ${region.source_page + 1}` : `Ausgabeseite ${outputIndex + 1}`}>
            <div class="output-header">
              <button type="button" class="secondary drag-handle" draggable={!removed} disabled={removed} aria-pressed={selectedIndex === index} onclick={() => selectPage(index)} onkeydown={(event) => moveWithArrowKeys(event, index)} ondragstart={(event) => startDrag(event, index)} ondragend={() => { draggedIndex = null; dragOverZone = null; }} aria-label={removed ? "Entfernte Seite kann nicht verschoben werden" : selectedIndex === index ? `Seite ${outputIndex + 1} markiert; mit Pfeil links oder rechts verschieben` : `Seite ${outputIndex + 1} markieren oder per Drag and Drop verschieben`} title={selectedIndex === index ? "Markiert – mit ← / → verschieben" : "Markieren oder zum Verschieben ziehen"}>↕</button>
              <strong>{removed ? "Entfernt" : `Seite ${outputIndex + 1}`}</strong>
              {#if removed}
                <button type="button" class="secondary" onclick={() => setIncluded(index, true)} aria-label="Ausschnitt aus Quellseite {region.source_page + 1} wiederherstellen">Wiederherstellen</button>
              {:else}
                <button type="button" class="secondary remove-button" onclick={() => setIncluded(index, false)} aria-label="Seite {outputIndex + 1} entfernen" title="Seite entfernen">×</button>
              {/if}
            </div>
            <button type="button" class="crop-button" onclick={() => zoom(region)} aria-label={removed ? `Entfernten Ausschnitt aus Quellseite ${region.source_page + 1} vergrößern` : `Seite ${outputIndex + 1} vergrößern`}>
              <div class="crop" style={cropStyle(region)}></div>
            </button>
            <span>Quellseite {region.source_page + 1}</span>
            <label>
              Kapitel
              <select value={region.chapter_index} disabled={removed} onchange={(event) => setChapter(index, event.currentTarget.value)}>
                {#each chapters as chapter}
                  <option value={chapter.chapter_index}>{chapterLabels[chapter.chapter_index] || chapter.chapter_title}</option>
                {/each}
              </select>
            </label>
            <div>
              <button type="button" class="secondary" disabled={removed || outputIndex === 0} onclick={() => move(index, -1)} aria-label={removed ? "Entfernte Seite nach vorne verschieben" : `Seite ${outputIndex + 1} nach vorne verschieben`}>↑</button>
              <button type="button" class="secondary" disabled={removed || outputIndex === outputCount - 1} onclick={() => move(index, 1)} aria-label={removed ? "Entfernte Seite nach hinten verschieben" : `Seite ${outputIndex + 1} nach hinten verschieben`}>↓</button>
            </div>
          </div>
          {#if !removed}
            <div class:drag-over={dragOverZone === `after-${index}`} class="drop-zone page-drop-zone" role="group" aria-label={`Dropzone nach Seite ${outputIndex + 1}`} ondragover={(event) => allowDrop(event, index, `after-${index}`)} ondrop={(event) => drop(event, index, true)}>Danach</div>
          {/if}
        {/each}
      </div>
    </section>
  {/each}
  {#if groupByChapter && $$slots["chapter-mapping"]}
    {#each unassignedChapters as chapter (chapter.chapter_index)}
      {@const label = chapterLabels[chapter.chapter_index] || chapter.chapter_title || `Kapitel ${chapter.chapter_index + 1}`}
      <section class="output-group" aria-label={`Stimme: ${label}`}>
        <h5>Stimme: {label}</h5>
        <p>Dieser Stimme ist keine Seite zugeordnet. Bitte eine Seite zuordnen oder die Stimme vom Import ausschließen.</p>
        <slot name="chapter-mapping" {chapter} />
      </section>
    {/each}
  {/if}
  {#if outputCount > 0}
    <div class:drag-over={dragOverZone === "end"} class="drop-zone edge-drop-zone" role="group" aria-label="Dropzone am Ende der Ausgabeseiten" ondragover={(event) => allowDrop(event, lastOutputIndex, "end")} ondrop={(event) => drop(event, lastOutputIndex, true)}>Am Ende ablegen</div>
  {/if}
  {#if outputCount === 0}
    <p>Keine Ausgabeseiten ausgewählt. Bitte mindestens eine Seite wiederherstellen.</p>
  {/if}
  <label>
    <input type="checkbox" bind:checked={confirmed} />
    Ich habe Trennung, Reihenfolge und Kapitelzuordnung aller Seiten geprüft.
  </label>
  <dialog bind:this={zoomDialog} onclose={() => (zoomRegion = null)} aria-label="Vergrößerte Seitenvorschau">
    <button type="button" class="secondary" onclick={() => zoomDialog.close()}>Schließen</button>
    {#if zoomRegion}
      <div class="crop zoomed" style={cropStyle(zoomRegion)} role="img" aria-label="Vergrößerter Seitenausschnitt"></div>
    {/if}
  </dialog>
</section>

<style>
  .page-editor { margin: 1rem 0; }
  .sources, .outputs { display: flex; flex-wrap: wrap; gap: 1rem; margin: 1rem 0; }
  .source, .output { display: flex; flex-direction: column; gap: .4rem; width: 180px; max-width: 100%; }
  .output-group { margin: 1rem 0; padding: .75rem; border: 1px solid var(--color-surface-600); border-radius: var(--radius-container); background: var(--color-surface-800); }
  .output-group h5 { margin: 0; }
  .output-group .outputs { margin-bottom: 0; }
  .group-toggle { display: flex; align-items: center; gap: .5rem; margin: .5rem 0; }
  .ungrouped-mappings { margin: .5rem 0 1rem; padding: .75rem; border: 1px solid var(--color-surface-600); border-radius: var(--radius-container); }
  .ungrouped-mapping + .ungrouped-mapping { margin-top: .75rem; padding-top: .75rem; border-top: 1px solid var(--color-surface-600); }
  summary { cursor: pointer; font-weight: bold; }
  .output-header { display: flex; align-items: center; justify-content: space-between; }
  .output.selected { outline: 3px solid var(--color-primary-500); outline-offset: 2px; }
  .drag-handle { cursor: grab; }
  .drag-handle:active { cursor: grabbing; }
  .drop-zone { display: none; align-items: center; justify-content: center; border: 2px dashed var(--color-surface-500); border-radius: var(--radius-container); color: var(--color-surface-300); background: var(--color-surface-700); text-align: center; }
  .page-editor.drag-active .drop-zone { display: flex; }
  .drop-zone.drag-over { border-color: var(--color-primary-500); background: var(--color-primary-900); color: var(--color-primary-100); }
  .edge-drop-zone { min-height: 2.75rem; margin: .5rem 0; }
  .page-drop-zone { flex: 0 0 2rem; min-height: 12rem; writing-mode: vertical-rl; cursor: copy; }
  .remove-button { padding: .2rem .5rem; }
  .output.removed .crop { filter: grayscale(1); opacity: .4; }
  .output.removed > span, .output.removed > label { opacity: .6; }
  .source img, .crop { width: 100%; border: 1px solid #888; background-repeat: no-repeat; background-color: white; }
  .crop-button { padding: 0; width: 100%; background: none; }
  dialog { max-width: 90vw; max-height: 90vh; }
  .zoomed { width: min(700px, 75vw); }
  .source label, .output label { display: flex; flex-direction: column; }
  .output select { max-width: 100%; }
</style>
