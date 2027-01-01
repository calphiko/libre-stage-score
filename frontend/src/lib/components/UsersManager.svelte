<script>
  import { onMount } from "svelte";
  import {
    adminActivateUser,
    adminCreateUser,
    adminDeactivateUser,
    adminGetAllUsers,
    adminUpdateUser,
    triggerSendPwResetToken,
  } from "$lib/api.js";
  import SaveIcon from "$lib/components/icons/SaveIcon.svelte";
  import { showToast } from "$lib/toasts.js";
  import { createFieldAutosave } from "$lib/fieldAutosave.js";

  export let onUsersChanged;

  function emptyUser() {
    return {
      user_name: "",
      clear_name: "",
      email: "",
      user_group: "user",
      musician: false,
      is_singer: false,
      mm_username: "",
      status: "active",
    };
  }

  let allUsers = [];
  let savedStatuses = {};
  let statusChanging = {};
  let createForm = emptyUser();
  let showCreateModal = false;

  const userAutosave = createFieldAutosave(async (_id, user) => adminUpdateUser(user));

  function closeCreateModal() {
    showCreateModal = false;
    createForm = emptyUser();
  }

  async function loadUsers() {
    allUsers = await adminGetAllUsers();
    allUsers.forEach((user) => userAutosave.register(user.id, user));
    savedStatuses = Object.fromEntries(allUsers.map((user) => [user.id, user.status]));
  }

  async function createUser() {
    try {
      const created = await adminCreateUser(createForm);
      closeCreateModal();
      userAutosave.register(created.id, created);
      allUsers = [...allUsers, created];
      savedStatuses = { ...savedStatuses, [created.id]: created.status };
      showToast(created.email_warning ? `Benutzer angelegt. ${created.email_warning}` : "Benutzer angelegt und E-Mail versendet", created.email_warning ? "error" : "ok");
      await onUsersChanged();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function saveUserField(user, field, value) {
    let result;
    try {
      result = await userAutosave.saveField(user.id, field, value);
    } catch (error) {
      showToast(`Änderung nicht gespeichert: ${error.message} Bitte das Feld erneut verlassen.`, "error");
      return;
    }
    if (!result.changed) return;
    if (result.saved.email_warning) showToast(`Benutzer gespeichert. ${result.saved.email_warning}`, "error");
    const current = allUsers.find((item) => item.id === user.id);
    if (current && current[field] === value) {
      current[field] = result.saved[field];
      allUsers = [...allUsers];
    }
    if (field === "status") {
      savedStatuses = { ...savedStatuses, [user.id]: result.saved.status };
    }
    if (["user_name", "clear_name", "status"].includes(field)) {
      try {
        await onUsersChanged();
      } catch (error) {
        showToast(`Benutzer gespeichert, Zuordnungen konnten nicht aktualisiert werden: ${error.message}`, "error");
      }
    }
  }

  async function toggleActive(user) {
    statusChanging = { ...statusChanging, [user.id]: true };
    try {
      await Promise.allSettled([userAutosave.wait(user.id)]);
      const wasActive = savedStatuses[user.id] === "active";
      const result = wasActive ? await adminDeactivateUser(user.id) : await adminActivateUser(user.id);
      if (result.email_warning) showToast(`Benutzer gespeichert. ${result.email_warning}`, "error");
      const status = wasActive ? "deactivated" : "active";
      userAutosave.updateSaved(user.id, { status });
      savedStatuses = { ...savedStatuses, [user.id]: status };
      user.status = status;
      allUsers = [...allUsers];
      await onUsersChanged();
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      statusChanging = { ...statusChanging, [user.id]: false };
    }
  }

  async function triggerReset(user) {
    try {
      await triggerSendPwResetToken(user.id);
      showToast(`Passwort-Reset für ${user.user_name} ausgelöst`, "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  onMount(() => {
    loadUsers().catch((error) => showToast(error.message, "error"));
  });
</script>

<div class="users-header">
  <h2>Alle Benutzer</h2>
  <button
    type="button"
    class="table-icon-button"
    aria-label="Benutzer anlegen"
    title="Benutzer anlegen"
    onclick={() => (showCreateModal = true)}
  >＋</button>
</div>

<div class="table-wrap">
  <table class="users-table mobile-cards">
    <thead>
      <tr>
        <th>ID</th>
        <th>Username</th>
        <th>Klarname</th>
        <th>E-Mail</th>
        <th>Rolle</th>
        <th>Status</th>
        <th>Aktion</th>
      </tr>
    </thead>
    <tbody>
      {#each allUsers as user (user.id)}
        <tr>
          <td data-label="ID">{user.id}</td>
          <td data-label="Username"><input aria-label={`Username von ${user.user_name}`} bind:value={user.user_name} disabled={statusChanging[user.id]} onblur={(event) => saveUserField(user, "user_name", event.currentTarget.value)} /></td>
          <td data-label="Klarname"><input aria-label={`Klarname von ${user.user_name}`} bind:value={user.clear_name} disabled={statusChanging[user.id]} onblur={(event) => saveUserField(user, "clear_name", event.currentTarget.value)} /></td>
          <td data-label="E-Mail"><input aria-label={`E-Mail von ${user.user_name}`} bind:value={user.email} disabled={statusChanging[user.id]} onblur={(event) => saveUserField(user, "email", event.currentTarget.value)} /></td>
          <td data-label="Rolle">
            <select aria-label={`Rolle von ${user.user_name}`} bind:value={user.user_group} disabled={statusChanging[user.id]} onblur={(event) => saveUserField(user, "user_group", event.currentTarget.value)}>
              <option value="user">user</option>
              <option value="editor">editor</option>
              <option value="admin">admin</option>
            </select>
          </td>
          <td data-label="Status">
            <select aria-label={`Status von ${user.user_name}`} bind:value={user.status} disabled={statusChanging[user.id]} onblur={(event) => saveUserField(user, "status", event.currentTarget.value)}>
              <option value="active">active</option>
              <option value="deactivated">deactivated</option>
            </select>
          </td>
          <td data-label="Aktion">
            <div class="user-actions">
              <button
                type="button"
                class="secondary reset-action"
                onclick={() => triggerReset(user)}
                aria-label={`Passwort-Reset für ${user.user_name} auslösen`}
                title="Passwort-Reset auslösen"
              >
                Passwort zurücksetzen
              </button>
              <button
                type="button"
                class={savedStatuses[user.id] === "active" ? "warn table-icon-button" : "secondary table-icon-button"}
                onclick={() => toggleActive(user)}
                disabled={statusChanging[user.id]}
                aria-label={`Benutzer ${user.user_name} ${savedStatuses[user.id] === "active" ? "deaktivieren" : "aktivieren"}`}
                title={savedStatuses[user.id] === "active" ? "Benutzer deaktivieren" : "Benutzer aktivieren"}
              >
                <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  {#if savedStatuses[user.id] === "active"}
                    <circle cx="12" cy="12" r="9" />
                    <path d="M5.6 5.6l12.8 12.8" />
                  {:else}
                    <circle cx="12" cy="12" r="9" />
                    <path d="m8 12 2.5 2.5L16 9" />
                  {/if}
                </svg>
              </button>
            </div>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>

{#if showCreateModal}
  <div
    class="modal-backdrop"
    role="button"
    tabindex="0"
    onclick={closeCreateModal}
    onkeydown={(event) => {
      if (event.target === event.currentTarget && event.key === "Escape") {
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
      aria-labelledby="create-user-title"
      onclick={(event) => event.stopPropagation()}
      onkeydown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          closeCreateModal();
        }
      }}
    >
      <h3 id="create-user-title">Neuer Benutzer</h3>
      <form onsubmit={(event) => { event.preventDefault(); createUser(); }}>
        <label>Username <input bind:value={createForm.user_name} /></label>
        <label>Klarname <input bind:value={createForm.clear_name} /></label>
        <label>E-Mail <input type="email" bind:value={createForm.email} /></label>
        <p>Der Benutzer erhält einen Link, um sein Passwort festzulegen.</p>
        <label>
          Rolle
          <select bind:value={createForm.user_group}>
            <option value="user">user</option>
            <option value="editor">editor</option>
            <option value="admin">admin</option>
          </select>
        </label>
        <label>
          Status
          <select bind:value={createForm.status}>
            <option value="active">active</option>
            <option value="deactivated">deactivated</option>
          </select>
        </label>
        <div class="modal-actions">
          <button type="button" class="secondary" onclick={closeCreateModal}>Abbrechen</button>
          <button type="submit" aria-label="Benutzer anlegen" title="Benutzer anlegen"><SaveIcon /></button>
        </div>
      </form>
    </div>
  </div>
{/if}

<style>
  .users-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
    margin-bottom: 0.5rem;
  }

  .users-header h2 {
    margin: 0;
  }

  .table-wrap {
    max-height: max(420px, calc(100dvh - 18rem));
    overflow: auto;
  }

  .users-table {
    min-width: 1050px;
  }

  .users-table th {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--color-surface-900);
    white-space: nowrap;
  }

  .users-table th,
  .users-table td {
    padding: 0.3rem 0.45rem;
    vertical-align: middle;
  }

  .users-table input,
  .users-table select {
    width: 100%;
    min-width: 0;
  }

  .user-actions {
    display: flex;
    align-items: center;
    gap: 0.3rem;
    flex-wrap: wrap;
  }

  .reset-action {
    min-height: 2rem;
    padding-inline: 0.55rem;
  }

  @media (max-width: 700px) {
    .users-table {
      min-width: 0;
    }

    .table-wrap {
      max-height: none;
    }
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

  .modal form {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }
</style>
