<script>
  import { goto } from "$app/navigation";
  import { onMount } from "svelte";
  import DeleteIcon from "$lib/components/icons/DeleteIcon.svelte";
  import EditIcon from "$lib/components/icons/EditIcon.svelte";
  import SaveIcon from "$lib/components/icons/SaveIcon.svelte";
  import MagicLinkIcon from "$lib/components/icons/MagicLinkIcon.svelte";
  import MagicLinkModal from "$lib/components/MagicLinkModal.svelte";
  import {
    createCollection,
    deleteCollection,
    getCollections,
    getSongs,
    getUser,
    updateCollection,
    updateSongCollections,
  } from "$lib/api.js";
  import { showToast } from "$lib/toasts.js";

  export let onChange = () => {};

  let me = null;
  let collections = [];
  let songs = [];
  let collectionForm = { name: "", notes: "" };
  let showCreateCollectionModal = false;
  let showEditCollectionModal = false;
  let activeCollection = null;
  let editCollectionForm = { name: "", notes: "" };
  let collectionSongSearch = "";
  let songSearch = "";
  let magicLinkModal;

  $: collectionSongs = activeCollection
    ? songs
        .filter((song) => (song.collections ?? []).some((collection) => collection.id === activeCollection.id))
        .sort((a, b) => a.name.localeCompare(b.name))
    : [];

  $: filteredCollectionSongs = collectionSongs
    .filter((song) => normalizedSongLabel(song).includes(collectionSongSearch.trim().toLowerCase()));

  $: searchableSongs = activeCollection
    ? songs
        .filter((song) => !(song.collections ?? []).some((collection) => collection.id === activeCollection.id))
        .filter((song) => normalizedSongLabel(song).includes(songSearch.trim().toLowerCase()))
        .sort((a, b) => a.name.localeCompare(b.name))
    : [];

  function canManageCollections() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function normalizeCollections(items) {
    return items.map((collection) => ({ ...collection, notes: collection.notes ?? "" }));
  }

  function normalizeSongs(items) {
    return items.map((song) => ({ ...song, collections: song.collections ?? [] }));
  }

  function normalizedSongLabel(song) {
    return [song.name, song.composer, song.arrangement, song.notes]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
  }

  function songLabel(song) {
    return song.composer ? `${song.name} (${song.composer})` : song.name;
  }

  function openCreateCollectionModal() {
    collectionForm = { name: "", notes: "" };
    showCreateCollectionModal = true;
  }

  function closeCreateCollectionModal() {
    showCreateCollectionModal = false;
    collectionForm = { name: "", notes: "" };
  }

  async function loadAll() {
    try {
      me = await getUser();
      if (!canManageCollections()) {
        goto("/songs");
        return;
      }
      const [loadedCollections, loadedSongs] = await Promise.all([getCollections(), getSongs()]);
      collections = normalizeCollections(loadedCollections);
      songs = normalizeSongs(loadedSongs);
    } catch (err) {
      showToast(err.message, "error");
      goto("/");
    }
  }

  async function createNewCollection() {
    if (!collectionForm.name.trim()) {
      showToast("Bitte einen Sammlungsnamen eingeben.", "error");
      return;
    }
    try {
      await createCollection({
        name: collectionForm.name.trim(),
        notes: collectionForm.notes.trim() || null,
      });
      onChange();
      closeCreateCollectionModal();
      collections = normalizeCollections(await getCollections());
      showToast("Sammlung angelegt.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function openEditCollectionModal(collection) {
    activeCollection = collection;
    editCollectionForm = { name: collection.name ?? "", notes: collection.notes ?? "" };
    collectionSongSearch = "";
    songSearch = "";
    showEditCollectionModal = true;
  }

  function closeEditCollectionModal() {
    showEditCollectionModal = false;
    activeCollection = null;
    editCollectionForm = { name: "", notes: "" };
    collectionSongSearch = "";
    songSearch = "";
  }

  function updateSongInList(updatedSong) {
    songs = songs.map((song) => (song.id === updatedSong.id ? { ...updatedSong, collections: updatedSong.collections ?? [] } : song));
  }

  async function saveActiveCollectionOnBlur() {
    if (!activeCollection) return;
    const collectionId = activeCollection.id;
    const trimmedName = editCollectionForm.name.trim();
    if (!trimmedName) {
      showToast("Bitte einen Sammlungsnamen eingeben.", "error");
      editCollectionForm = { name: activeCollection.name ?? "", notes: activeCollection.notes ?? "" };
      return;
    }

    const trimmedNotes = editCollectionForm.notes.trim();
    const nextName = trimmedName;
    const nextNotes = trimmedNotes || "";
    const currentName = activeCollection.name ?? "";
    const currentNotes = activeCollection.notes ?? "";
    if (nextName === currentName && nextNotes === currentNotes) return;

    try {
      await updateCollection(collectionId, {
        name: trimmedName,
        notes: trimmedNotes || null,
      });
      onChange();
      collections = normalizeCollections(await getCollections());
      if (activeCollection?.id === collectionId) {
        activeCollection = collections.find((collection) => collection.id === collectionId) ?? activeCollection;
        if (editCollectionForm.name.trim() === trimmedName && editCollectionForm.notes.trim() === trimmedNotes) {
          editCollectionForm = { name: activeCollection.name ?? "", notes: activeCollection.notes ?? "" };
        }
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function addSongToActiveCollection(song) {
    if (!activeCollection) return;
    try {
      const collectionIds = [
        ...(song.collections ?? []).map((collection) => collection.id).filter((id) => id !== activeCollection.id),
        activeCollection.id,
      ];
      const updatedSong = await updateSongCollections(song.id, collectionIds);
      onChange();
      updateSongInList(updatedSong);
      showToast("Stück zur Sammlung hinzugefügt.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function removeSongFromActiveCollection(song) {
    if (!activeCollection) return;
    try {
      const collectionIds = (song.collections ?? [])
        .map((collection) => collection.id)
        .filter((id) => id !== activeCollection.id);
      const updatedSong = await updateSongCollections(song.id, collectionIds);
      onChange();
      updateSongInList(updatedSong);
      showToast("Stück aus Sammlung entfernt.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function removeCollection(collection) {
    if (!confirm(`Sammlung "${collection.name}" wirklich löschen?`)) return;
    try {
      await deleteCollection(collection.id);
      onChange();
      collections = normalizeCollections(await getCollections());
      showToast("Sammlung gelöscht.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  onMount(loadAll);
</script>

<style>
  .collections-header {
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.5rem;
  }

  .collections-header h2 {
    margin: 0;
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
    width: min(760px, 100%);
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
    padding: 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }

  .modal-subgrid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    grid-template-rows: minmax(0, 1fr);
    gap: 0.75rem;
    flex: 1;
    min-height: 0;
  }

  .edit-collection-modal {
    width: min(1200px, 100%);
    height: min(840px, calc(100dvh - 2rem));
    max-height: calc(100dvh - 2rem);
    overflow-y: auto;
  }

  .edit-modal-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
  }

  .edit-modal-header h3 {
    margin: 0;
  }

  .collection-details {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.75rem;
  }

  .list-card {
    min-width: 0;
    min-height: 0;
    border: 1px solid var(--color-surface-700);
    border-radius: 0.65rem;
    background: color-mix(in oklab, var(--color-surface-800) 40%, transparent);
    padding: 0.75rem;
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }

  .list-heading {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 0.5rem;
  }

  .list-heading h4 {
    margin: 0;
    font-size: 1rem;
  }

  .list-count,
  .empty-list {
    color: var(--color-surface-400);
    font-size: var(--text-sm);
  }

  .list-count {
    white-space: nowrap;
  }

  .empty-list {
    margin: 0;
    padding: 0.5rem 0;
  }

  .song-list {
    margin: 0;
    padding: 0;
    list-style: none;
    display: flex;
    flex-direction: column;
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    scrollbar-gutter: stable;
  }

  .song-list li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    min-width: 0;
    flex-shrink: 0;
    padding: 0.3rem 0;
  }

  .song-list li + li {
    border-top: 1px solid var(--color-surface-700);
  }

  .song-list li span {
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .song-list button {
    flex-shrink: 0;
    font-size: 1.1rem;
  }

  .collection-link {
    border: none;
    background: transparent;
    color: inherit;
    font: inherit;
    text-align: left;
    padding: 0;
    cursor: pointer;
    text-decoration: underline;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }

  @media (max-width: 700px) {
    .modal-subgrid,
    .collection-details {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 700px), (max-height: 500px) {
    .edit-collection-modal {
      height: auto;
    }

    .modal-subgrid {
      flex: none;
      grid-template-rows: auto;
    }

    .song-list {
      flex: none;
      max-height: min(35dvh, 18rem);
    }
  }

</style>

{#if me && canManageCollections()}
  <MagicLinkModal bind:this={magicLinkModal} showButton={false} />
  <section class="card">
    <div class="row collections-header">
      <h2>Sammlungen verwalten</h2>
      <button
        class="sm"
        onclick={openCreateCollectionModal}
        aria-label="Neue Sammlung anlegen"
        title="Neue Sammlung anlegen"
      >
        +
      </button>
    </div>

    {#if collections.length === 0}
      <p>Noch keine Sammlungen vorhanden.</p>
    {:else}
      <div class="table-wrap" style="margin-top: 0.5rem;">
        <table class="mobile-cards">
          <thead>
            <tr>
              <th>Name</th>
              <th>Notizen</th>
              <th>Stücke</th>
              <th>Aktion</th>
            </tr>
          </thead>
          <tbody>
            {#each collections as collection}
              <tr>
                <td data-label="Name">
                  <button
                    class="collection-link"
                    onclick={() => openEditCollectionModal(collection)}
                    aria-label={`Sammlung ${collection.name} bearbeiten`}
                  >
                    {collection.name}
                  </button>
                </td>
                <td data-label="Notizen">{collection.notes || "-"}</td>
                <td data-label="Stücke">{songs.filter((song) => (song.collections ?? []).some((item) => item.id === collection.id)).length}</td>
                <td data-label="Aktion">
                  <div class="row">
                    <button
                      class="secondary"
                      onclick={() => magicLinkModal.open({ collectionIds: [collection.id] })}
                      aria-label={`Magic-Link für Sammlung ${collection.name} erstellen`}
                      title="Magic-Link erstellen"
                    >
                      <MagicLinkIcon />
                    </button>
                    <button
                      class="secondary"
                      onclick={() => openEditCollectionModal(collection)}
                      aria-label="Sammlung bearbeiten"
                      title="Sammlung bearbeiten"
                    >
                      <EditIcon />
                    </button>
                    <button
                      class="warn"
                      onclick={() => removeCollection(collection)}
                      aria-label="Sammlung löschen"
                      title="Sammlung löschen"
                    >
                      <DeleteIcon />
                    </button>
                  </div>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </section>

  {#if showCreateCollectionModal}
    <div
      class="modal-backdrop"
      role="button"
      tabindex="0"
      onclick={closeCreateCollectionModal}
      onkeydown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Escape") {
          event.preventDefault();
          closeCreateCollectionModal();
        }
      }}
    >
      <div
        class="modal form-dialog"
        role="dialog"
        tabindex="0"
        aria-modal="true"
        aria-labelledby="create-collection-modal-title"
        onclick={(event) => event.stopPropagation()}
        onkeydown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            closeCreateCollectionModal();
          }
        }}
      >
        <h3 id="create-collection-modal-title" style="margin: 0;">Neue Sammlung anlegen</h3>
        <label>
          <span>Name</span>
          <input placeholder="Neue Sammlung" bind:value={collectionForm.name} />
        </label>
        <label>
          <span>Notizen</span>
          <input placeholder="Notizen" bind:value={collectionForm.notes} />
        </label>
        <div class="modal-actions">
          <button class="secondary" onclick={closeCreateCollectionModal}>Abbrechen</button>
          <button onclick={createNewCollection}><SaveIcon /></button>
        </div>
      </div>
    </div>
  {/if}

  {#if showEditCollectionModal && activeCollection}
    <div
      class="modal-backdrop"
      role="button"
      tabindex="0"
      onclick={closeEditCollectionModal}
      onkeydown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Escape") {
          event.preventDefault();
          closeEditCollectionModal();
        }
      }}
    >
      <div
        class="modal form-dialog edit-collection-modal"
        role="dialog"
        tabindex="0"
        aria-modal="true"
        aria-labelledby="edit-collection-modal-title"
        onclick={(event) => event.stopPropagation()}
        onkeydown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            closeEditCollectionModal();
          }
        }}
      >
        <div class="edit-modal-header">
          <h3 id="edit-collection-modal-title">Sammlung bearbeiten</h3>
          <button type="button" class="secondary table-icon-button" onclick={closeEditCollectionModal} aria-label="Schließen" title="Schließen">✕</button>
        </div>

        <div class="collection-details">
          <label>
            <span>Name</span>
            <input bind:value={editCollectionForm.name} onblur={saveActiveCollectionOnBlur} />
          </label>
          <label>
            <span>Notizen</span>
            <input bind:value={editCollectionForm.notes} onblur={saveActiveCollectionOnBlur} />
          </label>
        </div>

        <div class="modal-subgrid">
          <div class="list-card">
            <div class="list-heading">
              <h4>Stücke in dieser Sammlung</h4>
              <span class="list-count">
                {#if collectionSongSearch.trim()}{filteredCollectionSongs.length} / {/if}{collectionSongs.length} {collectionSongs.length === 1 ? "Stück" : "Stücke"}
              </span>
            </div>
            <input placeholder="Sammlung durchsuchen" aria-label="Stücke in dieser Sammlung durchsuchen" bind:value={collectionSongSearch} />
            {#if collectionSongs.length === 0}
              <p class="empty-list">Noch keine Stücke in dieser Sammlung.</p>
            {:else if filteredCollectionSongs.length === 0}
              <p class="empty-list">Keine passenden Stücke gefunden.</p>
            {:else}
              <ul class="song-list" aria-label="Stücke in dieser Sammlung">
                {#each filteredCollectionSongs as song (song.id)}
                  <li>
                    <span>{songLabel(song)}</span>
                    <button
                      type="button"
                      class="secondary table-icon-button"
                      onclick={() => removeSongFromActiveCollection(song)}
                      aria-label={`${songLabel(song)} aus der Sammlung entfernen`}
                      title="Aus Sammlung entfernen"
                    >−</button>
                  </li>
                {/each}
              </ul>
            {/if}
          </div>

          <div class="list-card">
            <div class="list-heading">
              <h4>Stück hinzufügen</h4>
              <span class="list-count">{searchableSongs.length} Treffer</span>
            </div>
            <input placeholder="Nach Stück suchen" aria-label="Nach Stück suchen" bind:value={songSearch} />
            {#if searchableSongs.length === 0}
              <p class="empty-list">Keine passenden Stücke gefunden.</p>
            {:else}
              <ul class="song-list" aria-label="Verfügbare Stücke">
                {#each searchableSongs as song (song.id)}
                  <li>
                    <span>{songLabel(song)}</span>
                    <button
                      type="button"
                      class="secondary table-icon-button"
                      onclick={() => addSongToActiveCollection(song)}
                      aria-label={`${songLabel(song)} zur Sammlung hinzufügen`}
                      title="Zur Sammlung hinzufügen"
                    >＋</button>
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
        </div>
      </div>
    </div>
  {/if}
{/if}
