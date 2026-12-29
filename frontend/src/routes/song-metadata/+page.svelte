<script>
  import { goto } from "$app/navigation";
  import { page } from "$app/stores";
  import { onMount } from "svelte";
  import { createSongMetadata, deleteSongMetadata, getSongMetadata, getUser, updateSongMetadata } from "$lib/api.js";
  import { showToast } from "$lib/toasts.js";
  import InstrumentsManager from "$lib/components/InstrumentsManager.svelte";
  import Tabs from "$lib/components/Tabs.svelte";
  import SaveIcon from "$lib/components/icons/SaveIcon.svelte";
  import DeleteIcon from "$lib/components/icons/DeleteIcon.svelte";
  import { createFieldAutosave } from "$lib/fieldAutosave.js";

  const categories = [
    { key: "ensembles", label: "Besetzungen", createLabel: "Neue Besetzung", field: "name", valueLabel: "Name" },
    { key: "kinds", label: "Arten des Stücks", createLabel: "Neue Stückart", field: "name", valueLabel: "Name" },
    { key: "rhythms", label: "Rhythmen", createLabel: "Neuer Rhythmus", field: "name", valueLabel: "Name" },
    { key: "difficulty_levels", label: "Schwierigkeitsgrade", createLabel: "Neuer Schwierigkeitsgrad", field: "name", valueLabel: "Name" },
    { key: "physical_storages", label: "Aufbewahrungsorte", createLabel: "Neuer Aufbewahrungsort", field: "storage_path", valueLabel: "Aufbewahrungsort" },
  ];

  const tabs = [
    { id: categories[0].key, label: categories[0].label },
    { id: "instruments", label: "Instrumente" },
    ...categories.slice(1).map((category) => ({ id: category.key, label: category.label })),
  ];
  let activeTab = categories[0].key;
  let instrumentsOpened = false;
  let previousLocation;
  let me = null;
  let metadata = {};
  let createCategory = null;
  let newItem = { value: "", notes: "" };

  $: if ($page.url.href !== previousLocation) {
    previousLocation = $page.url.href;
    const requestedTab = $page.url.searchParams.get("tab");
    activeTab = tabs.some((tab) => tab.id === requestedTab) ? requestedTab : categories[0].key;
  }
  $: if (activeTab === "instruments") instrumentsOpened = true;

  const metadataAutosave = createFieldAutosave(async (_key, item) => {
    const category = categories.find((entry) => entry.key === item.category);
    if (category.key !== "physical_storages" && !item[category.field].trim()) {
      throw new Error("Bitte einen Namen eingeben.");
    }
    if (category.key === "physical_storages" && !item[category.field].trim() && !item.notes.trim()) {
      throw new Error("Bitte einen Aufbewahrungsort oder Notizen eingeben.");
    }
    const saved = await updateSongMetadata(category.key, item.id, payloadFor(category, item));
    return { ...saved, category: category.key, [category.field]: saved[category.field] ?? "", notes: saved.notes ?? "" };
  });

  function openCreateModal(category) {
    newItem = { value: "", notes: "" };
    createCategory = category;
  }

  function closeCreateModal() {
    createCategory = null;
    newItem = { value: "", notes: "" };
  }

  function canManageMetadata() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function normalizeItems(category, loaded) {
    const descriptor = categories.find((item) => item.key === category);
    return (loaded ?? []).map((item) => {
      const normalized = {
        ...item,
        [descriptor.field]: item[descriptor.field] ?? "",
        notes: item.notes ?? "",
      };
      metadataAutosave.register(`${category}:${item.id}`, { ...normalized, category });
      return normalized;
    });
  }

  async function loadAll() {
    try {
      me = await getUser();
      if (!canManageMetadata()) {
        goto("/songs");
        return;
      }
      const loaded = await getSongMetadata();
      metadata = Object.fromEntries(
        categories.map((category) => [category.key, normalizeItems(category.key, loaded[category.key])])
      );
    } catch (error) {
      showToast(error.message, "error");
      goto("/");
    }
  }

  function payloadFor(category, item) {
    return {
      [category.field]: item[category.field]?.trim() || null,
      notes: item.notes?.trim() || null,
    };
  }

  async function addItem(category) {
    const value = newItem.value.trim();
    if (!value && category.key !== "physical_storages") {
      showToast("Bitte einen Namen eingeben.", "error");
      return;
    }
    if (!value && !newItem.notes.trim()) {
      showToast("Bitte einen Aufbewahrungsort oder Notizen eingeben.", "error");
      return;
    }
    try {
      const created = await createSongMetadata(category.key, {
        [category.field]: value || null,
        notes: newItem.notes.trim() || null,
      });
      closeCreateModal();
      const items = [...(metadata[category.key] ?? []), ...normalizeItems(category.key, [created])];
      items.sort((a, b) => a[category.field].localeCompare(b[category.field]));
      metadata = { ...metadata, [category.key]: items };
      showToast("Eintrag angelegt.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function saveItemField(category, item, field, value) {
    const normalized = value.trim();
    try {
      const result = await metadataAutosave.saveField(`${category.key}:${item.id}`, field, normalized);
      const current = metadata[category.key]?.find((entry) => entry.id === item.id);
      if (current && current[field].trim() === normalized) {
        current[field] = result.saved[field];
        metadata = { ...metadata };
      }
    } catch (error) {
      showToast(`Änderung nicht gespeichert: ${error.message} Bitte das Feld erneut verlassen.`, "error");
    }
  }

  async function removeItem(category, item) {
    const label = item[category.field] || item.notes || `#${item.id}`;
    if (!confirm(`Eintrag "${label}" wirklich löschen?`)) return;
    try {
      await Promise.allSettled([metadataAutosave.wait(`${category.key}:${item.id}`)]);
      await deleteSongMetadata(category.key, item.id);
      metadataAutosave.remove(`${category.key}:${item.id}`);
      metadata = { ...metadata, [category.key]: metadata[category.key].filter((entry) => entry.id !== item.id) };
      showToast("Eintrag gelöscht.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  onMount(loadAll);
</script>

{#if me && canManageMetadata()}
  <div class="metadata-page">
    <h1>Stammdaten</h1>
    <p>Hier verwaltest du Instrumente und Auswahllisten für deine Stücke.</p>
    <Tabs {tabs} bind:activeTab idPrefix="metadata" label="Stammdaten" />

    <div
      class="metadata-panel instruments-panel"
      id="metadata-panel-instruments"
      role="tabpanel"
      aria-labelledby="metadata-tab-instruments"
      tabindex="0"
      hidden={activeTab !== "instruments"}
    >
      {#if instrumentsOpened}
        <InstrumentsManager />
      {/if}
    </div>

    {#each categories as category (category.key)}
      <div
        class="card metadata-panel"
        id={`metadata-panel-${category.key}`}
        role="tabpanel"
        aria-labelledby={`metadata-tab-${category.key}`}
        tabindex="0"
        hidden={activeTab !== category.key}
      >
        <div class="row metadata-header">
          <h2>{category.label}</h2>
          <button type="button" class="icon-button" onclick={() => openCreateModal(category)} aria-label="Neuen Eintrag anlegen" title="Neuen Eintrag anlegen">＋</button>
        </div>

        {#if (metadata[category.key] ?? []).length === 0}
          <p>Keine Einträge vorhanden.</p>
        {:else}
          <div class="table-wrap">
            <table class="editable-table">
              <colgroup>
                <col class="editable-table__name" />
                <col />
                <col class="editable-table__actions-column" />
              </colgroup>
              <thead>
                <tr>
                  <th>{category.valueLabel}</th>
                  <th>Notizen</th>
                  <th>Aktionen</th>
                </tr>
              </thead>
              <tbody>
                {#each metadata[category.key] as item (item.id)}
                  <tr>
                    <td>
                      <input
                        aria-label={`${category.valueLabel} für ${item[category.field] || item.notes || `Eintrag ${item.id}`}`}
                        bind:value={item[category.field]}
                        onblur={(event) => saveItemField(category, item, category.field, event.currentTarget.value)}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={`Notizen für ${item[category.field] || item.notes || `Eintrag ${item.id}`}`}
                        bind:value={item.notes}
                        onblur={(event) => saveItemField(category, item, "notes", event.currentTarget.value)}
                      />
                    </td>
                    <td>
                      <div class="editable-table__actions">
                        <button
                          type="button"
                          class="warn table-icon-button"
                          onclick={() => removeItem(category, item)}
                          aria-label={`Eintrag ${item[category.field] || item.notes || item.id} löschen`}
                          title="Eintrag löschen"
                        ><DeleteIcon /></button>
                      </div>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </div>
    {/each}

  </div>

  {#if createCategory}
    <div
      class="modal-backdrop"
      role="button"
      tabindex="0"
      onclick={closeCreateModal}
      onkeydown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Escape") {
          event.preventDefault();
          closeCreateModal();
        }
      }}
    >
      <div
        class="modal form-dialog"
        role="dialog"
        tabindex="0"
        aria-modal="true"
        aria-labelledby="create-metadata-title"
        onclick={(event) => event.stopPropagation()}
        onkeydown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            closeCreateModal();
          }
        }}
      >
        <h3 id="create-metadata-title">{createCategory.createLabel}</h3>
        <form class="modal-form" onsubmit={(event) => { event.preventDefault(); addItem(createCategory); }}>
          <label>
            <span>{createCategory.valueLabel}</span>
            <input
              bind:value={newItem.value}
              placeholder={createCategory.key === "physical_storages" ? "Optional" : "Neuer Eintrag"}
            />
          </label>
          <label>
            <span>Notizen</span>
            <input bind:value={newItem.notes} placeholder="Optional" />
          </label>
          <div class="modal-actions">
            <button type="button" class="secondary" onclick={closeCreateModal}>Abbrechen</button>
            <button type="submit" aria-label="Eintrag anlegen" title="Eintrag anlegen"><SaveIcon /></button>
          </div>
        </form>
      </div>
    </div>
  {/if}
{/if}

<style>
  :global(main:has(.metadata-page)) {
    width: 100%;
    max-width: none;
  }

  .metadata-page > p {
    margin-bottom: 0.75rem;
  }

  .metadata-panel,
  .instruments-panel > :global(.card) {
    min-height: max(420px, calc(100dvh - 15rem));
  }

  .metadata-panel[hidden] {
    display: none;
  }

  .table-wrap,
  .instruments-panel :global(.table-wrap) {
    max-height: max(420px, calc(100dvh - 22rem));
    overflow: auto;
  }

  .table-wrap th,
  .instruments-panel :global(.table-wrap th) {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--color-surface-900);
  }

  .metadata-header {
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.5rem;
  }

  .metadata-header h2 {
    margin: 0;
  }

  .modal-backdrop {
    position: fixed;
    inset: 0;
    z-index: 1000;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1rem;
    background: oklch(0 0 0 / 0.72);
  }

  .modal {
    width: min(760px, 100%);
    max-height: calc(100dvh - 2rem);
    overflow: auto;
    padding: 1rem;
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    background: var(--color-surface-900);
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
  }

  .modal h3 {
    margin: 0 0 0.75rem;
  }

  .modal-form {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }

  .icon-button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2.25rem;
    height: 2.25rem;
    padding: 0;
  }

</style>
