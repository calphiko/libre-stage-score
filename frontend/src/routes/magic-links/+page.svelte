<script>
  import { goto } from "$app/navigation";
  import { onMount } from "svelte";
  import {
    copyMagicLink,
    getCollections,
    getGroups,
    getInstruments,
    getMagicLinkAccess,
    getMagicLinks,
    getScores,
    getSongs,
    getUser,
    revokeMagicLink,
    updateMagicLink,
  } from "$lib/api.js";
  import MagicLinkModal from "$lib/components/MagicLinkModal.svelte";
  import { describeMagicLinkShares } from "$lib/magicLinkDetails.js";
  import { showToast } from "$lib/toasts.js";

  let me = null;
  let links = [];
  let accessRows = [];
  let accessLoading = false;
  let accessError = "";
  let shareNames = {};
  let namesLoading = false;
  let namesError = "";
  let detailsRequest = 0;
  let editingLink = null;
  let editForm = { recipient_name: "", recipient_email: "", recipient_comment: "" };
  let busyId = null;

  function canManageLinks() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function formatDate(value) {
    if (!value) return "-";
    return new Intl.DateTimeFormat("de-DE", {
      dateStyle: "short",
      timeStyle: "short",
    }).format(new Date(value));
  }

  function shareSummary(link) {
    const items = [];
    if (link.song_ids?.length) items.push(`${link.song_ids.length} Ganzstück-Freigabe(n)`);
    if (link.score_ids?.length) items.push(`${link.score_ids.length} Einzelstimme(n)`);
    if (link.collection_ids?.length) items.push(`${link.collection_ids.length} Sammlung(en)`);
    return items.join(", ") || "Keine Freigaben";
  }

  async function loadAll() {
    try {
      me = await getUser();
      if (!canManageLinks()) {
        goto("/songs");
        return;
      }
      links = await getMagicLinks();
    } catch (error) {
      showToast(error.message, "error");
      goto("/");
    }
  }

  async function handleCreated() {
    links = await getMagicLinks();
  }

  function closeEdit() {
    detailsRequest += 1;
    editingLink = null;
  }

  async function loadDetails(link) {
    const request = ++detailsRequest;
    accessRows = [];
    accessError = "";
    accessLoading = true;
    shareNames = {};
    namesLoading = true;
    namesError = "";

    const access = getMagicLinkAccess(link.id)
      .then((rows) => { if (request === detailsRequest) accessRows = rows; })
      .catch((error) => { if (request === detailsRequest) accessError = error.message; })
      .finally(() => { if (request === detailsRequest) accessLoading = false; });
    const names = Promise.all([getSongs(), getScores(), getCollections(), getGroups(), getInstruments("editor")])
      .then(([songs, scores, collections, groups, instruments]) => {
        if (request === detailsRequest) shareNames = { songs, scores, collections, groups, instruments };
      })
      .catch((error) => { if (request === detailsRequest) namesError = error.message; })
      .finally(() => { if (request === detailsRequest) namesLoading = false; });
    await Promise.all([access, names]);
  }

  function openEdit(link) {
    editingLink = link;
    editForm = {
      recipient_name: link.recipient_name ?? "",
      recipient_email: link.recipient_email ?? "",
      recipient_comment: link.recipient_comment ?? "",
    };
    loadDetails(link);
  }

  async function saveEdit() {
    if (!editingLink) return;
    busyId = editingLink.id;
    try {
      await updateMagicLink(editingLink.id, {
        recipient_name: editForm.recipient_name || null,
        recipient_email: editForm.recipient_email || null,
        recipient_comment: editForm.recipient_comment || null,
      });
      closeEdit();
      links = await getMagicLinks();
      showToast("Magic-Link aktualisiert.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      busyId = null;
    }
  }

  async function revoke(link) {
    if (!window.confirm(`Magic-Link ${link.id} wirklich widerrufen?`)) return;
    busyId = link.id;
    try {
      await revokeMagicLink(link.id);
      links = await getMagicLinks();
      showToast("Magic-Link widerrufen.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      busyId = null;
    }
  }

  async function copyLink(link) {
    busyId = link.id;
    try {
      const result = await copyMagicLink(link.id);
      await navigator.clipboard.writeText(result.link);
      showToast("Magic-Link in die Zwischenablage kopiert.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      busyId = null;
    }
  }

  onMount(loadAll);
</script>

<section class="card">
  <div class="header-row">
    <div>
      <h1>Magic-Link-Verwaltung</h1>
      <p>Aktive Freigabelinks erstellen, bearbeiten, einsehen und widerrufen.</p>
    </div>
    {#if me}
      <MagicLinkModal onCreated={handleCreated} />
    {/if}
  </div>

  {#if links.length === 0}
    <p>Keine aktiven Magic-Links vorhanden.</p>
  {:else}
    <div class="table-wrap">
      <table class="mobile-cards">
        <thead>
          <tr>
            <th>ID</th>
            <th>Empfänger</th>
            <th>Ersteller</th>
            <th>Freigaben</th>
            <th>Erstellt / Ablauf</th>
            <th>Letzte Nutzung</th>
            <th>Aktionen</th>
          </tr>
        </thead>
        <tbody>
          {#each links as link (link.id)}
            <tr>
              <td data-label="ID">{link.id}</td>
              <td data-label="Empfänger">
                {link.recipient_name || "Kein Empfängername"}
                {#if link.recipient_email}<br /><span>{link.recipient_email}</span>{/if}
              </td>
              <td data-label="Ersteller">{link.creator_name || link.creator_id}</td>
              <td data-label="Freigaben">{shareSummary(link)}</td>
              <td data-label="Erstellt / Ablauf">
                {formatDate(link.expires_at)}
                {#if link.revoked_at}<br />widerrufen: {formatDate(link.revoked_at)}{/if}
              </td>
              <td data-label="Letzte Nutzung">{formatDate(link.last_used_at)}</td>
              <td data-label="Aktionen">
                <div class="actions">
                  <button type="button" class="secondary" onclick={() => copyLink(link)} disabled={busyId === link.id}>Kopieren</button>
                  <button type="button" class="secondary" onclick={() => openEdit(link)} disabled={busyId === link.id}>Bearbeiten</button>
                  <button type="button" class="secondary" onclick={() => openEdit(link)}>Zugriffe & Freigaben</button>
                  <button type="button" class="danger" onclick={() => revoke(link)} disabled={busyId === link.id}>Widerrufen</button>
                </div>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

{#if editingLink}
  <div class="modal-backdrop" role="presentation" onclick={(event) => { if (event.target === event.currentTarget) closeEdit(); }}>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="edit-link-title">
      <h2 id="edit-link-title">Magic-Link {editingLink.id} bearbeiten</h2>
      <label>Name<input bind:value={editForm.recipient_name} maxlength="255" /></label>
      <label>E-Mail<input bind:value={editForm.recipient_email} type="email" /></label>
      <label>Kommentar<textarea bind:value={editForm.recipient_comment} maxlength="2000"></textarea></label>
      <section aria-labelledby="shares-title">
        <h3 id="shares-title">Freigaben</h3>
        <p>Sammlungs- und Ganzstückfreigaben gelten dynamisch für passende Änderungen.</p>
        {#if namesLoading}<p>Namen werden geladen …</p>{/if}
        {#if namesError}
          <p class="error" role="alert">Namen konnten nicht geladen werden: {namesError}</p>
          <button type="button" class="secondary" onclick={() => loadDetails(editingLink)}>Erneut laden</button>
        {/if}
        {#if describeMagicLinkShares(editingLink, shareNames).length === 0}
          <p>Keine Freigaben vorhanden.</p>
        {:else}
          <ul>
            {#each describeMagicLinkShares(editingLink, shareNames) as share}
              <li><strong>{share.type}:</strong> {share.name}
                {#if share.filters.length}<br />{share.filters.join(", ")}{/if}
              </li>
            {/each}
          </ul>
        {/if}
      </section>
      <section aria-labelledby="access-title">
      <h3 id="access-title">Zugriffe</h3>
      {#if accessLoading}
        <p>Zugriffe werden geladen …</p>
      {:else if accessError}
        <p class="error" role="alert">Zugriffe konnten nicht geladen werden: {accessError}</p>
        <button type="button" class="secondary" onclick={() => loadDetails(editingLink)}>Erneut laden</button>
      {:else if accessRows.length === 0}
        <p>Noch keine Zugriffsaggregationen vorhanden.</p>
      {:else}
        <div class="table-wrap">
          <table class="mobile-cards">
            <thead><tr><th>Tag</th><th>Ereignis</th><th>Score-ID</th><th>Anzahl</th><th>Zuletzt</th></tr></thead>
            <tbody>
              {#each accessRows as row}
                <tr>
                  <td data-label="Tag">{row.utc_day}</td>
                  <td data-label="Ereignis">{row.event_type === "redeem" ? "Einlösung" : row.event_type === "score_document" ? "PDF-Abruf" : row.event_type}</td>
                  <td data-label="Score-ID">{row.score_id ?? "-"}</td>
                  <td data-label="Anzahl">{row.access_count}</td>
                  <td data-label="Zuletzt">{formatDate(row.last_access_at)}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
      </section>
      <div class="modal-actions">
        <button type="button" class="secondary" onclick={closeEdit}>Abbrechen</button>
        <button type="button" onclick={saveEdit} disabled={busyId === editingLink.id}>Speichern</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .header-row { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 1rem; }
  .table-wrap { overflow: auto; }
  table { width: 100%; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.35rem; }
  .actions button { white-space: nowrap; }
  .modal-backdrop { position: fixed; inset: 0; background: oklch(0 0 0 / 0.72); display: flex; align-items: center; justify-content: center; z-index: 1000; padding: 1rem; }
  .modal { width: min(900px, 100%); max-height: calc(100dvh - 2rem); box-sizing: border-box; overflow: auto; background: var(--color-surface-900); border: 1px solid var(--color-surface-700); border-radius: var(--radius-container); padding: 1.25rem; display: grid; gap: 0.75rem; }
  label { display: grid; gap: 0.25rem; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.5rem; }
  .danger { border-color: var(--color-error-500, #b42318); }
  @media (max-width: 700px) { .header-row { align-items: flex-start; flex-direction: column; } }
</style>
