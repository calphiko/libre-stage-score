<script>
  import { tick } from "svelte";
  import { initialPageRegions, regionsForPage, groupPageRegions, chaptersWithoutRegions, splitMode, changePageSplit, changeSplitPosition, movePageRegion, setPageRegionIncluded } from "$lib/pdfPagePlan.js";

  export let preview;
  export let regions = [];
  export let confirmed = false;
  export let chapterLabels = {};

  let initialized = null;
  let zoomDialog;
  let zoomRegion = null;
  $: groups = groupPageRegions(regions);
  $: unassignedChapters = chaptersWithoutRegions(preview.chapters, regions);
  $: outputCount = regions.filter((region) => region.include !== false).length;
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
    confirmed = false;
  }

  function setSplit(page, value) {
    regions = changeSplitPosition(regions, page, value);
    confirmed = false;
  }

  function move(index, direction) {
    regions = movePageRegion(regions, index, direction);
    confirmed = false;
  }

  function setChapter(index, value) {
    regions = regions.map((region, i) => i === index ? { ...region, chapter_index: Number(value) } : region);
    confirmed = false;
  }

  function setIncluded(index, include) {
    regions = setPageRegionIncluded(regions, index, include);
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

<section class="page-editor" aria-label="PDF-Seiten bearbeiten">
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
  <p>Zusammenhängende Seiten derselben Stimme sind gruppiert. Bei Unterbrechungen erscheint die Stimme erneut.</p>
  <slot name="controls" />
  {#each groups as group}
    {@const chapter = preview.chapters.find((item) => item.chapter_index === group.chapterIndex)}
    {@const label = chapterLabels[group.chapterIndex] || chapter?.chapter_title || `Kapitel ${group.chapterIndex + 1}`}
    <section class="output-group" aria-label={`Stimme: ${label}`}>
      <h5>Stimme: {label}</h5>
      {#if chapter}
        <slot name="chapter-mapping" {chapter} />
      {/if}
      {#if group.entries.every(({ region }) => region.include === false)}
        <p>Alle Seiten dieses Abschnitts wurden entfernt und können wiederhergestellt werden.</p>
      {/if}
      <div class="outputs">
        {#each group.entries as { region, index, outputIndex }}
          {@const removed = region.include === false}
          <div class:removed class="output">
            <div class="output-header">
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
                {#each preview.chapters as chapter}
                  <option value={chapter.chapter_index}>{chapter.chapter_title}</option>
                {/each}
                {#if $$slots["chapter-mapping"]}
                  {#each unassignedChapters as chapter (chapter.chapter_index)}
                    {@const label = chapterLabels[chapter.chapter_index] || chapter.chapter_title || `Kapitel ${chapter.chapter_index + 1}`}
                    <section class="output-group" aria-label={`Stimme: ${label}`}>
                      <h5>Stimme: {label}</h5>
                      <p>Dieser Stimme ist keine Seite zugeordnet. Bitte eine Seite zuordnen oder die Stimme vom Import ausschließen.</p>
                      <slot name="chapter-mapping" {chapter} />
                    </section>
                  {/each}
                {/if}
              </select>
            </label>
            <div>
              <button type="button" class="secondary" disabled={removed || outputIndex === 0} onclick={() => move(index, -1)} aria-label={removed ? "Entfernte Seite nach vorne verschieben" : `Seite ${outputIndex + 1} nach vorne verschieben`}>↑</button>
              <button type="button" class="secondary" disabled={removed || outputIndex === outputCount - 1} onclick={() => move(index, 1)} aria-label={removed ? "Entfernte Seite nach hinten verschieben" : `Seite ${outputIndex + 1} nach hinten verschieben`}>↓</button>
            </div>
          </div>
        {/each}
      </div>
    </section>
  {/each}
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
  summary { cursor: pointer; font-weight: bold; }
  .output-header { display: flex; align-items: center; justify-content: space-between; }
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
