<script>
  import { goto } from "$app/navigation";
  import { onMount } from "svelte";
  import { createInstrument, deleteInstrument, getInstruments, getUser, updateInstrument } from "$lib/api.js";
  import DeleteIcon from "$lib/components/icons/DeleteIcon.svelte";
  import { createInstrumentAutosave, normalizeInstrument } from "$lib/instrumentAutosave.js";
  import { showToast } from "$lib/toasts.js";

  let me = null;
  let error = "";
  let ok = "";
  let instruments = [];
  let selectedInstrumentIds = [];
  let deletingInstrumentIds = [];
  let showInstrumentModal = false;
  let instrumentForm = { instrument_name: "", instrument_tuning: "", notes: "" };
  const instrumentAutosave = createInstrumentAutosave(updateInstrument);

  $: if (error) {
    showToast(error, "error");
    error = "";
  }

  $: if (ok) {
    showToast(ok, "ok");
    ok = "";
  }

  function canManageInstruments() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function resetInstrumentForm() {
    showInstrumentModal = false;
    instrumentForm = { instrument_name: "", instrument_tuning: "", notes: "" };
  }

  function registerInstrument(instrument) {
    const normalized = normalizeInstrument(instrument);
    instrumentAutosave.register(normalized.id, normalized);
    return normalized;
  }

  async function loadAll() {
    error = "";
    ok = "";
    try {
      me = await getUser();
      if (!canManageInstruments()) {
        goto("/songs");
        return;
      }
      instruments = (await getInstruments("editor")).map(registerInstrument);
      selectedInstrumentIds = selectedInstrumentIds.filter((instrumentId) =>
        instruments.some((instrument) => Number(instrument.id) === Number(instrumentId))
      );
    } catch (err) {
      error = err.message;
      goto("/");
    }
  }

  function openCreateInstrumentModal() {
    instrumentForm = { instrument_name: "", instrument_tuning: "", notes: "" };
    showInstrumentModal = true;
    error = "";
    ok = "";
  }

  async function saveInstrument() {
    error = "";
    ok = "";
    if (!instrumentForm.instrument_name.trim()) {
      error = "Bitte einen Instrumentnamen eingeben.";
      return;
    }
    if (!instrumentForm.instrument_tuning.trim()) {
      error = "Bitte eine Stimmung eingeben.";
      return;
    }
    try {
      const created = await createInstrument({
        instrument_name: instrumentForm.instrument_name.trim(),
        instrument_tuning: instrumentForm.instrument_tuning.trim(),
        notes: instrumentForm.notes.trim() || null,
      });
      instruments = [...instruments, registerInstrument(created)];
      resetInstrumentForm();
      ok = "Instrument angelegt.";
    } catch (err) {
      error = err.message;
    }
  }

  async function saveInstrumentField(instrument, field, value) {
    const normalized = value.trim();
    try {
      const result = await instrumentAutosave.saveField(instrument.id, field, normalized);
      const current = instruments.find((item) => item.id === instrument.id);
      if (current && current[field].trim() === normalized) {
        current[field] = result.saved[field];
        instruments = [...instruments];
      }
    } catch (err) {
      showToast(`Änderung nicht gespeichert: ${err.message} Bitte das Feld erneut verlassen.`, "error");
    }
  }

  async function deleteRegisteredInstrument(instrumentId) {
    await Promise.allSettled([instrumentAutosave.wait(instrumentId)]);
    await deleteInstrument(instrumentId);
    instrumentAutosave.remove(instrumentId);
    instruments = instruments.filter((instrument) => instrument.id !== instrumentId);
    selectedInstrumentIds = selectedInstrumentIds.filter((id) => id !== instrumentId);
  }

  async function removeInstrument(instrument) {
    error = "";
    ok = "";
    if (!confirm(`Instrument "${instrument.instrument_name}" wirklich löschen?`)) return;
    deletingInstrumentIds = [...deletingInstrumentIds, instrument.id];
    try {
      await deleteRegisteredInstrument(instrument.id);
      ok = "Instrument gelöscht.";
    } catch (err) {
      error = err.message;
    } finally {
      deletingInstrumentIds = deletingInstrumentIds.filter((id) => id !== instrument.id);
    }
  }

  function setAllInstrumentSelection(checked) {
    selectedInstrumentIds = checked ? instruments.map((instrument) => instrument.id) : [];
  }

  async function removeSelectedInstruments() {
    error = "";
    ok = "";
    if (selectedInstrumentIds.length === 0) {
      error = "Bitte mindestens ein Instrument auswählen.";
      return;
    }
    if (!confirm(`${selectedInstrumentIds.length} Instrument(e) wirklich löschen?`)) return;

    const instrumentIds = [...selectedInstrumentIds];
    deletingInstrumentIds = [...deletingInstrumentIds, ...instrumentIds];
    let deletedCount = 0;
    const failed = [];
    for (const instrumentId of instrumentIds) {
      const instrument = instruments.find((item) => item.id === instrumentId);
      try {
        await deleteRegisteredInstrument(instrumentId);
        deletedCount += 1;
      } catch (err) {
        failed.push(`${instrument?.instrument_name ?? instrumentId}: ${err.message}`);
      } finally {
        deletingInstrumentIds = deletingInstrumentIds.filter((id) => id !== instrumentId);
      }
    }

    if (failed.length === 0) {
      ok = `${deletedCount} Instrument(e) gelöscht.`;
      return;
    }
    if (deletedCount > 0) {
      ok = `${deletedCount} Instrument(e) gelöscht.`;
    }
    error = `Konnte ${failed.length} Instrument(e) nicht löschen: ${failed.join(" | ")}`;
  }

  onMount(loadAll);
</script>

{#if me && canManageInstruments()}
  <section class="card">
    <div class="toolbar">
      <h2>Instrumente</h2>
      <button type="button" class="icon-button" onclick={openCreateInstrumentModal} aria-label="Neues Instrument anlegen" title="Neues Instrument anlegen">＋</button>
    </div>

    {#if instruments.length === 0}
      <p>Keine Instrumente vorhanden.</p>
    {:else}
      <div class="selection-actions">
        <label class="mobile-select-all">
          <input
            type="checkbox"
            checked={instruments.length > 0 && instruments.every((instrument) => selectedInstrumentIds.includes(instrument.id))}
            onchange={(event) => setAllInstrumentSelection(event.currentTarget.checked)}
            disabled={deletingInstrumentIds.length > 0}
          />
          Alle auswählen
        </label>
        <button
          type="button"
          class="warn table-icon-button"
          onclick={removeSelectedInstruments}
          disabled={selectedInstrumentIds.length === 0 || deletingInstrumentIds.length > 0}
          aria-label="Ausgewählte Instrumente löschen"
          title="Ausgewählte Instrumente löschen"
        ><DeleteIcon /></button>
        <span>{selectedInstrumentIds.length} ausgewählt</span>
      </div>
      <div class="table-wrap">
        <table class="editable-table mobile-cards">
          <colgroup>
            <col class="selection-column" />
            <col class="editable-table__name" />
            <col class="tuning-column" />
            <col />
            <col class="editable-table__actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th class="selection-cell">
                <label style="font-weight: normal;">
                  <input
                    type="checkbox"
                    checked={instruments.length > 0 && instruments.every((instrument) => selectedInstrumentIds.includes(instrument.id))}
                    onchange={(event) => setAllInstrumentSelection(event.currentTarget.checked)}
                    disabled={deletingInstrumentIds.length > 0}
                    aria-label="Alle Instrumente auswählen"
                  />
                  Alle
                </label>
              </th>
              <th>Name</th>
              <th>Stimmung</th>
              <th>Notizen</th>
              <th>Aktion</th>
            </tr>
          </thead>
          <tbody>
            {#each instruments as instrument (instrument.id)}
              <tr>
                <td class="selection-cell" data-label="Auswahl">
                  <input
                    type="checkbox"
                    bind:group={selectedInstrumentIds}
                    value={instrument.id}
                    disabled={deletingInstrumentIds.length > 0}
                    aria-label={`${instrument.instrument_name} auswählen`}
                  />
                </td>
                <td data-label="Name">
                  <input
                    bind:value={instrument.instrument_name}
                    onblur={(event) => saveInstrumentField(instrument, "instrument_name", event.currentTarget.value)}
                    disabled={deletingInstrumentIds.includes(instrument.id)}
                    aria-label={`Name für ${instrument.instrument_name || `Instrument ${instrument.id}`}`}
                    maxlength="128"
                  />
                </td>
                <td data-label="Stimmung">
                  <input
                    bind:value={instrument.instrument_tuning}
                    onblur={(event) => saveInstrumentField(instrument, "instrument_tuning", event.currentTarget.value)}
                    disabled={deletingInstrumentIds.includes(instrument.id)}
                    aria-label={`Stimmung für ${instrument.instrument_name || `Instrument ${instrument.id}`}`}
                    maxlength="32"
                  />
                </td>
                <td data-label="Notizen">
                  <input
                    bind:value={instrument.notes}
                    onblur={(event) => saveInstrumentField(instrument, "notes", event.currentTarget.value)}
                    disabled={deletingInstrumentIds.includes(instrument.id)}
                    aria-label={`Notizen für ${instrument.instrument_name || `Instrument ${instrument.id}`}`}
                  />
                </td>
                <td data-label="Aktion">
                  <div class="editable-table__actions">
                    <button
                      type="button"
                      class="warn table-icon-button"
                      onclick={() => removeInstrument(instrument)}
                      disabled={deletingInstrumentIds.length > 0}
                      aria-label={`Instrument ${instrument.instrument_name || instrument.id} löschen`}
                      title="Instrument löschen"
                    ><DeleteIcon /></button>
                  </div>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </section>

  {#if showInstrumentModal}
    <div
      class="modal-backdrop"
      role="button"
      tabindex="0"
      onclick={resetInstrumentForm}
      onkeydown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Escape") {
          event.preventDefault();
          resetInstrumentForm();
        }
      }}
    >
      <div
        class="modal form-dialog"
        role="dialog"
        tabindex="0"
        aria-modal="true"
        aria-labelledby="instrument-modal-title"
        onclick={(event) => event.stopPropagation()}
        onkeydown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            resetInstrumentForm();
          }
        }}
      >
        <h3 id="instrument-modal-title">Instrument anlegen</h3>
        <div class="field-row">
          <label>
            <span>Instrument</span>
            <input bind:value={instrumentForm.instrument_name} />
          </label>
          <label>
            <span>Stimmung</span>
            <input bind:value={instrumentForm.instrument_tuning} />
          </label>
        </div>
        <label>
          <span>Notizen</span>
          <input bind:value={instrumentForm.notes} />
        </label>
        <div class="modal-actions">
          <button class="secondary" onclick={resetInstrumentForm}>Abbrechen</button>
          <button class="primary" onclick={saveInstrument}>Anlegen</button>
        </div>
      </div>
    </div>
  {/if}
{/if}

<style>
  .toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
  }

  .icon-button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2.25rem;
    height: 2.25rem;
    padding: 0;
  }

  .selection-actions {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin-bottom: 0.5rem;
  }

  .mobile-select-all {
    display: none;
  }

  .selection-column {
    width: 5rem;
  }

  .tuning-column {
    width: 20%;
  }

  .selection-cell input[type="checkbox"] {
    width: auto;
    padding: 0;
  }

  .primary,
  .secondary,
  .warn {
    cursor: pointer;
  }

  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: oklch(0 0 0 / 0.72);
    display: grid;
    place-items: center;
    z-index: 1000;
    padding: 1rem;
  }

  .modal {
    width: min(560px, 100%);
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    padding: 1.5rem;
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
  }

  .field-row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1rem;
  }

  .modal label {
    display: block;
    margin-bottom: 1rem;
  }

  .modal label span {
    display: block;
    margin-bottom: 0.4rem;
    font-weight: 600;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.75rem;
    margin-top: 1rem;
  }

  @media (max-width: 700px) {
    .mobile-select-all {
      display: inline-flex;
    }

    .field-row {
      grid-template-columns: 1fr;
    }

    .modal {
      max-height: calc(100dvh - 2rem);
      overflow: auto;
    }
  }
</style>
