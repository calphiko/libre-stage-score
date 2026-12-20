<script>
  import { createMagicLink, getCollections, getInstruments, getGroups, getScores, getSongs } from "$lib/api.js";
  import MagicLinkIcon from "$lib/components/icons/MagicLinkIcon.svelte";

  export let prefill = null;
  export let onCreated = null;
  export let showButton = true;

  let dialog;
  let step = 1;
  let recipientName = "";
  let recipientEmail = "";
  let recipientComment = "";
  let expiresIn = "1_week";
  let expiresAt = "";
  let songIds = [];
  let scoreIds = [];
  let songLabels = {};
  let scoreLabels = {};
  let collectionSelections = [];
  let collections = [];
  let instruments = [];
  let groups = [];
  let songs = [];
  let scores = [];
  let createdLink = null;
  let error = "";
  let busy = false;
  let dialogVersion = 0;

  export function open(selection = prefill) {
    dialogVersion += 1;
    step = 1;
    createdLink = null;
    error = "";
    recipientName = "";
    recipientEmail = "";
    recipientComment = "";
    expiresIn = "1_week";
    expiresAt = "";
    songIds = selection?.songIds ? [...selection.songIds] : [];
    scoreIds = selection?.scoreIds ? [...selection.scoreIds] : [];
    songLabels = selection?.songLabels ?? {};
    scoreLabels = selection?.scoreLabels ?? {};
    collectionSelections = selection?.collectionIds
      ? selection.collectionIds.map((collectionId) => ({ collectionId, allInstruments: true, groupIds: [], instrumentIds: [] }))
      : [];
    dialog?.showModal();
  }

  async function prepare() {
    [collections, instruments, groups, songs, scores] = await Promise.all([
      getCollections(), getInstruments("editor"), getGroups(), getSongs(), getScores(),
    ]);
  }

  async function next() {
    const version = dialogVersion;
    error = "";
    if (step === 2) {
      if (!expiresIn && !expiresAt) {
        error = "Bitte eine Laufzeit oder ein Datum auswählen.";
        return;
      }
      try {
        await prepare();
      } catch (prepareError) {
        if (version === dialogVersion && dialog.open) error = prepareError.message;
        return;
      }
    }
    if (version !== dialogVersion || !dialog.open) return;
    step = Math.min(step + 1, 3);
  }

  function back() {
    step = Math.max(step - 1, 1);
  }

  async function copyLink() {
    if (!createdLink?.link) return;
    await navigator.clipboard.writeText(createdLink.link);
  }

  async function submit() {
    if (!songIds.length && !scoreIds.length && !collectionSelections.length) {
      error = "Mindestens eine Freigabe auswählen.";
      return;
    }
    busy = true;
    error = "";
    try {
      createdLink = await createMagicLink({
        recipient_name: recipientName || null,
        recipient_email: recipientEmail || null,
        recipient_comment: recipientComment || null,
        expires_in: expiresIn || null,
        expires_at: expiresAt || null,
        song_ids: songIds,
        score_ids: scoreIds,
        collections: collectionSelections.map((item) => ({
          collection_id: item.collectionId,
          all_instruments: item.allInstruments,
          group_ids: item.allInstruments ? [] : item.groupIds,
          instrument_ids: item.allInstruments ? [] : item.instrumentIds,
        })),
      });
      if (onCreated) onCreated(createdLink);
    } catch (createError) {
      error = createError.message;
    } finally {
      busy = false;
    }
  }
</script>

{#if showButton}
  <button class="secondary" onclick={() => open()}><MagicLinkIcon /> Magic-Link erstellen</button>
{/if}

<dialog bind:this={dialog} oncancel={(event) => { if (busy) event.preventDefault(); }}>
  <form onsubmit={(event) => event.preventDefault()}>
    <div class="modal-header">
      <h2>{createdLink ? "Magic-Link erstellt" : `Magic-Link · Schritt ${step} von 3`}</h2>
      <button type="button" class="secondary close-button" aria-label="Dialog schließen" title="Schließen" disabled={busy} onclick={() => dialog.close()}>✕</button>
    </div>
    {#if createdLink}
      <p class="hint">Der Link kann jetzt geteilt werden. Wer ihn besitzt, kann auf die freigegebenen Inhalte zugreifen.</p>
      <div class="share-summary">
        <strong>Freigaben</strong>
        <ul>
          {#each songIds as id}<li>Ganzes Stück: {songs.find((song) => song.id === id)?.name ?? songLabels[id] ?? `ID ${id}`}</li>{/each}
          {#each scoreIds as id}
            {@const score = scores.find((item) => item.id === id)}
            <li>Einzelstimme: {scoreLabels[id] ?? `${songs.find((song) => song.id === score?.song_id)?.name ?? `Stück ${score?.song_id}`} – ${score?.instrument_name ?? `Stimme ${id}`}`}</li>
          {/each}
          {#each collectionSelections as selection}
            <li>Sammlung: {collections.find((collection) => collection.id === selection.collectionId)?.name ?? selection.collectionId}
              {#if selection.allInstruments}
                – alle Instrumente
              {:else}
                – {selection.instrumentIds.map((id) => instruments.find((item) => item.id === id)?.instrument_name ?? `Instrument ${id}`).join(", ")}
                {#if selection.instrumentIds.length && selection.groupIds.length}, {/if}
                {selection.groupIds.map((id) => groups.find((item) => item.id === id)?.name ?? `Gruppe ${id}`).join(", ")}
              {/if}
            </li>
          {/each}
        </ul>
      </div>
      <label class="form-field">Magic-Link
        <input value={createdLink.link} readonly />
      </label>
      <div class="modal-actions">
        <button type="button" class="secondary" onclick={() => dialog.close()}>Schließen</button>
        <button type="button" onclick={copyLink}>Link kopieren</button>
      </div>
    {:else}
      <ol class="steps" aria-label="Schritte zur Linkerstellung">
        {#each ["Empfänger", "Gültigkeit", "Inhalt"] as title, index}
          <li class:current={step === index + 1} aria-current={step === index + 1 ? "step" : undefined}>
            <span class="step-number">{index + 1}</span> {title}
          </li>
        {/each}
      </ol>
      {#if step === 1}
        <div>
          <h3>Empfänger</h3>
          <p class="hint">Alle Angaben sind optional und dienen nur der Verwaltung.</p>
        </div>
        <div class="field-grid">
          <label class="form-field">Name<input bind:value={recipientName} maxlength="255" autocomplete="off" /></label>
          <label class="form-field">E-Mail<input bind:value={recipientEmail} type="email" autocomplete="off" /></label>
        </div>
        <label class="form-field">Kommentar<textarea bind:value={recipientComment} maxlength="2000" rows="3"></textarea></label>
      {:else if step === 2}
        <div>
          <h3>Gültigkeit</h3>
          <p class="hint">Wähle eine Laufzeit oder ein festes Ablaufdatum.</p>
        </div>
        <fieldset class="period-options">
          <legend>Laufzeit</legend>
          <div class="period-grid">
            {#each [["1_week", "1 Woche"], ["2_weeks", "2 Wochen"], ["1_month", "1 Monat"], ["1_year", "1 Jahr (365 Tage)"]] as [value, label]}
              <label class="period-option" class:selected={expiresIn === value}>
                <input type="radio" name="expires-in" checked={expiresIn === value} onchange={() => { expiresIn = value; expiresAt = ""; }} />
                {label}
              </label>
            {/each}
          </div>
        </fieldset>
        <label class="form-field">Oder festes Ablaufdatum
          <input type="date" value={expiresAt} oninput={(event) => { expiresAt = event.currentTarget.value; expiresIn = ""; }} />
        </label>
      {:else}
        <div>
          <h3>Freigaben</h3>
          <p class="hint">Wähle mindestens einen Inhalt für den Link aus. Ganze Stücke und Sammlungen werden bei passenden Änderungen automatisch erweitert.</p>
        </div>
        {#if songIds.length}<p class="share-summary">Ganze Stücke: {songIds.map((id) => songLabels[id] ? `${songLabels[id]} (ID ${id})` : `ID ${id}`).join(", ")}</p>{/if}
        {#if scoreIds.length}<p class="share-summary">Einzelstimmen: {scoreIds.map((id) => scoreLabels[id] ? `${scoreLabels[id]} (ID ${id})` : `ID ${id}`).join(", ")}</p>{/if}
        <div class="field-grid">
          <label class="form-field">Ganze Stücke
            <select multiple bind:value={songIds}>
              {#each songs as song}<option value={song.id}>{song.name}</option>{/each}
            </select>
          </label>
          <label class="form-field">Einzelstimmen
            <select multiple bind:value={scoreIds}>
              {#each scores as score}
                <option value={score.id}>{songs.find((song) => song.id === score.song_id)?.name ?? `Stück ${score.song_id}`} – {score.instrument_name ?? `Stimme ${score.id}`}</option>
              {/each}
            </select>
          </label>
        </div>
        {#if collectionSelections.length}
          {#each collectionSelections as selection}
            <fieldset class="collection-selection">
              <legend>{collections.find((collection) => collection.id === selection.collectionId)?.name ?? `Sammlung ${selection.collectionId}`}</legend>
              <label class="checkbox-option"><input type="checkbox" bind:checked={selection.allInstruments} /> Alle Instrumente</label>
              {#if !selection.allInstruments}
                <p class="hint">Wähle Instrumente und/oder Gruppen aus. Mehrere Einträge können ausgewählt werden.</p>
                <div class="field-grid">
                <label class="form-field">Instrumente
                  <select multiple bind:value={selection.instrumentIds}>
                    {#each instruments as instrument}<option value={instrument.id}>{instrument.instrument_name}</option>{/each}
                  </select>
                </label>
                <label class="form-field">Gruppen
                  <select multiple bind:value={selection.groupIds}>
                    {#each groups as group}<option value={group.id}>{group.name}</option>{/each}
                  </select>
                </label>
                </div>
              {/if}
              <button type="button" class="secondary remove-button" onclick={() => collectionSelections = collectionSelections.filter((item) => item !== selection)}>Sammlung entfernen</button>
            </fieldset>
          {/each}
        {/if}
        <label class="form-field">Sammlung hinzufügen
          <select onchange={(event) => { if (event.currentTarget.value) { collectionSelections = [...collectionSelections, { collectionId: Number(event.currentTarget.value), allInstruments: true, groupIds: [], instrumentIds: [] }]; event.currentTarget.value = ""; } }}>
            <option value="">Auswählen</option>
            {#each collections.filter((collection) => !collectionSelections.some((selection) => selection.collectionId === collection.id)) as collection}<option value={collection.id}>{collection.name}</option>{/each}
          </select>
        </label>
      {/if}
      {#if error}<p class="error" role="alert">{error}</p>{/if}
      <div class="modal-actions">
        {#if step > 1}<button type="button" class="secondary" onclick={back}>Zurück</button>{/if}
        {#if step < 3}<button type="button" onclick={next}>Weiter</button>{:else}<button type="button" disabled={busy} onclick={submit}><MagicLinkIcon /> {busy ? "Erstellen…" : "Freigabe erstellen"}</button>{/if}
      </div>
    {/if}
  </form>
</dialog>

<style>
  dialog { width: min(900px, calc(100vw - 2rem)); max-width: none; max-height: calc(100dvh - 2rem); overflow: auto; box-sizing: border-box; }
  form { display: grid; gap: 1.1rem; min-width: 0; overflow-wrap: anywhere; }
  .modal-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; }
  .modal-header h2 { margin: 0; }
  .close-button { flex: none; }
  h3 { margin: 0; font-size: 1.15rem; }
  .hint { margin: 0.25rem 0 0; color: var(--color-surface-300); }
  .steps { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; margin: 0; padding: 0 0 0.9rem; list-style: none; border-bottom: 1px solid var(--color-surface-700); color: var(--color-surface-300); }
  .steps li { display: flex; align-items: center; gap: 0.4rem; }
  .steps .current { color: var(--color-primary-300); font-weight: 600; }
  .step-number { display: inline-grid; place-items: center; width: 1.6rem; height: 1.6rem; border: 1px solid currentColor; border-radius: 50%; font-size: 0.8rem; }
  .field-grid, .period-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.9rem; }
  .form-field { display: grid; gap: 0.4rem; min-width: 0; font-weight: 600; color: var(--color-surface-200); }
  dialog .form-field input:not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="range"]):not([type="color"]),
  dialog .form-field textarea, dialog .form-field select {
    width: 100%; min-width: 0; max-width: 100%; padding: 0.7rem 0.8rem;
    color: var(--color-surface-100); background-color: var(--color-surface-950);
    border: 1px solid var(--color-surface-500); border-radius: 0.375rem; font-weight: 400;
  }
  dialog .form-field input:not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="range"]):not([type="color"]):focus-visible,
  dialog .form-field textarea:focus-visible, dialog .form-field select:focus-visible {
    outline: 2px solid var(--color-primary-400); outline-offset: 2px;
  }
  fieldset { min-width: 0; }
  legend { padding: 0 0.25rem; font-weight: 600; }
  .period-options { margin: 0; padding: 0; border: 0; }
  .period-options legend { margin-bottom: 0.5rem; padding: 0; }
  .period-grid .period-option { display: flex; width: 100%; align-items: center; gap: 0.65rem; min-height: 3rem; padding: 0.7rem 0.9rem; background: var(--color-surface-950); border: 1px solid var(--color-surface-500); border-radius: 0.375rem; cursor: pointer; }
  .period-grid .period-option.selected { border-color: var(--color-primary-400); box-shadow: inset 0 0 0 1px var(--color-primary-400); }
  .period-option input, .checkbox-option input { accent-color: var(--color-primary-400); }
  .collection-selection { display: grid; gap: 0.9rem; margin: 0; padding: 1rem; border: 1px solid var(--color-surface-600); border-radius: 0.5rem; }
  .share-summary { margin: 0; padding: 0.7rem; background: var(--color-surface-950); border: 1px solid var(--color-surface-700); border-radius: 0.375rem; }
  dialog .form-field select[multiple] { min-height: 9rem; padding: 0.5rem; background-image: none; }
  select[multiple] option { padding: 0.3rem; }
  .remove-button { justify-self: start; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.5rem; padding-top: 0.9rem; border-top: 1px solid var(--color-surface-700); }
  @media (max-width: 600px) {
    .field-grid, .period-grid { grid-template-columns: 1fr; }
  }
</style>
