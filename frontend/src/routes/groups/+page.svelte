<script>
  import { goto } from "$app/navigation";
  import { onMount } from "svelte";
  import {
    createGroup,
    deleteGroup,
    deleteInstrument,
    getAssignableUsers,
    getGroupInstruments,
    getGroups,
    getInstruments,
    getUser,
    getUserGroups,
    updateGroup,
    updateGroupInstruments,
    updateUserGroups,
  } from "$lib/api.js";
  import DeleteIcon from "$lib/components/icons/DeleteIcon.svelte";
  import Tabs from "$lib/components/Tabs.svelte";
  import UsersManager from "$lib/components/UsersManager.svelte";
  import { showToast } from "$lib/toasts.js";
  import { createFieldAutosave } from "$lib/fieldAutosave.js";

  let me = null;
  let error = "";
  let ok = "";

  $: if (error) {
    showToast(error, "error");
    error = "";
  }

  $: if (ok) {
    showToast(ok, "ok");
    ok = "";
  }

  let groups = [];
  let instruments = [];
  let users = [];
  let userGroupAssignments = {};
  let groupInstrumentAssignments = {};
  let userFilter = "";
  let instrumentFilter = "";
  let assignableUsersRefresh = Promise.resolve();

  $: tabs = [
    { id: "groups", label: "Gruppen verwalten" },
    { id: "instruments", label: "Gruppen-Stimmen zuordnen" },
    { id: "users", label: "Benutzer-Gruppen zuordnen" },
    ...(me?.user_group === "admin" ? [{ id: "all-users", label: "Alle Benutzer" }] : []),
  ];
  let activeTab = "groups";

  let createGroupForm = { name: "", notes: "" };
  let showCreateGroupModal = false;

  const groupAutosave = createFieldAutosave(async (id, value) => {
    if (!value.name.trim()) throw new Error("Bitte einen Gruppennamen eingeben.");
    const saved = await updateGroup(id, {
      name: value.name.trim(),
      notes: value.notes.trim() || null,
    });
    return { ...saved, notes: saved.notes ?? "" };
  });

  function canManageGroups() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function resetCreateGroupModal() {
    showCreateGroupModal = false;
    createGroupForm = { name: "", notes: "" };
  }

  function openCreateGroupModal() {
    createGroupForm = { name: "", notes: "" };
    showCreateGroupModal = true;
    error = "";
    ok = "";
  }

  function normalizeGroups(items) {
    return items.map((group) => {
      const normalized = { ...group, notes: group.notes ?? "" };
      groupAutosave.register(group.id, normalized);
      return normalized;
    });
  }

  async function loadGroupInstrumentAssignments() {
    const assignments = {};
    for (const group of groups) {
      const groupInstruments = await getGroupInstruments(Number(group.id));
      assignments[Number(group.id)] = groupInstruments.map((item) => Number(item.instrument_id));
    }
    groupInstrumentAssignments = assignments;
  }

  async function loadUserGroupAssignments() {
    const assignments = {};
    for (const user of users) {
      const userGroups = await getUserGroups(Number(user.id));
      assignments[Number(user.id)] = userGroups.map((group) => Number(group.id));
    }
    userGroupAssignments = assignments;
  }

  async function refreshAssignableUsers() {
    const refresh = assignableUsersRefresh.catch(() => {}).then(async () => {
      users = await getAssignableUsers();
      await loadUserGroupAssignments();
    });
    assignableUsersRefresh = refresh;
    await refresh;
  }

  async function loadAll() {
    error = "";
    ok = "";
    try {
      me = await getUser();
      if (!canManageGroups()) {
        goto("/songs");
        return;
      }

      const [loadedGroups, loadedInstruments, loadedUsers] = await Promise.all([
        getGroups(),
        getInstruments("editor"),
        getAssignableUsers(),
      ]);

      groups = normalizeGroups(loadedGroups);
      instruments = loadedInstruments;
      users = loadedUsers;

      await Promise.all([loadGroupInstrumentAssignments(), loadUserGroupAssignments()]);
    } catch (err) {
      error = err.message;
      goto("/");
    }
  }

  async function createNewGroup() {
    error = "";
    ok = "";
    if (!createGroupForm.name.trim()) {
      error = "Bitte einen Gruppennamen eingeben.";
      return;
    }
    try {
      const created = await createGroup({
        name: createGroupForm.name.trim(),
        notes: createGroupForm.notes.trim() || null,
      });
      resetCreateGroupModal();
      groups = [...groups, ...normalizeGroups([created])].sort((a, b) => a.name.localeCompare(b.name));
      ok = "Gruppe angelegt.";
    } catch (err) {
      error = err.message;
    }
  }

  async function saveGroupField(group, field, value) {
    const normalized = value.trim();
    try {
      const result = await groupAutosave.saveField(group.id, field, normalized);
      const current = groups.find((item) => item.id === group.id);
      if (current && current[field].trim() === normalized) {
        current[field] = result.saved[field];
        groups = [...groups];
      }
    } catch (err) {
      error = `Änderung nicht gespeichert: ${err.message} Bitte das Feld erneut verlassen.`;
    }
  }

  async function removeGroup(group) {
    error = "";
    ok = "";
    if (!confirm(`Gruppe "${group.name}" wirklich löschen?`)) return;
    try {
      await Promise.allSettled([groupAutosave.wait(group.id)]);
      await deleteGroup(group.id);
      groupAutosave.remove(group.id);
      groups = groups.filter((item) => item.id !== group.id);
      const { [group.id]: _removed, ...remainingAssignments } = groupInstrumentAssignments;
      groupInstrumentAssignments = remainingAssignments;
      userGroupAssignments = Object.fromEntries(
        Object.entries(userGroupAssignments).map(([id, ids]) => [id, ids.filter((groupId) => groupId !== Number(group.id))])
      );
      ok = "Gruppe gelöscht.";
    } catch (err) {
      error = err.message;
    }
  }

  async function toggleGroupInstrumentAssignment(instrumentId, groupId, checked) {
    error = "";
    ok = "";
    const key = Number(groupId);
    const current = new Set(groupInstrumentAssignments[key] ?? []);
    if (checked) {
      current.add(Number(instrumentId));
    } else {
      current.delete(Number(instrumentId));
    }

    const nextInstrumentIds = Array.from(current).sort((a, b) => a - b);
    groupInstrumentAssignments = { ...groupInstrumentAssignments, [key]: nextInstrumentIds };

    try {
      await updateGroupInstruments(key, nextInstrumentIds);
      ok = "Gruppen-Stimmen gespeichert.";
    } catch (err) {
      error = err.message;
      await loadGroupInstrumentAssignments();
    }
  }

  async function toggleUserGroupAssignment(userId, groupId, checked) {
    error = "";
    ok = "";
    const key = Number(userId);
    const groupKey = Number(groupId);
    const current = new Set(userGroupAssignments[key] ?? []);
    if (checked) {
      current.add(groupKey);
    } else {
      current.delete(groupKey);
    }

    const nextGroupIds = Array.from(current).sort((a, b) => a - b);
    userGroupAssignments = { ...userGroupAssignments, [key]: nextGroupIds };

    try {
      await updateUserGroups(key, nextGroupIds);
      ok = "Zuordnung gespeichert.";
    } catch (err) {
      error = err.message;
      await loadUserGroupAssignments();
    }
  }

  onMount(loadAll);
</script>

<style>
  :global(main:has(#group-tab-groups)) {
    width: 100%;
    max-width: none;
  }

  [role="tabpanel"] {
    min-height: max(420px, calc(100dvh - 14rem));
  }

  [role="tabpanel"][hidden] {
    display: none;
  }

  .table-wrap {
    max-height: max(420px, calc(100dvh - 18rem));
    overflow: auto;
  }

  .table-wrap th {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--color-surface-900);
    white-space: nowrap;
  }

  .assignment-table th,
  .assignment-table td {
    padding: 0.3rem 0.45rem;
    vertical-align: middle;
  }

  .filter-header {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 0.4rem;
    min-width: 180px;
  }

  .filter-header input {
    width: 100%;
    min-width: 120px;
    font-size: 0.8rem;
    padding: 0.35rem 0.45rem;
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
    width: min(520px, 100%);
    max-height: calc(100dvh - 2rem);
    overflow: auto;
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
    border-radius: var(--radius-container);
    box-shadow: 0 24px 70px oklch(0 0 0 / 0.4);
    padding: 1.25rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }

  .field-row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1rem;
  }

  .modal label {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    font-weight: 600;
  }

  .modal label span {
    font-size: 0.85rem;
    color: var(--color-surface-200);
  }

  .modal input {
    width: 100%;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.75rem;
    margin-top: 0.25rem;
  }

  @media (max-width: 700px) {
    .field-row {
      grid-template-columns: 1fr;
    }

    .scroll-hint {
      display: none;
    }

    @media (max-width: 700px) {
      .scroll-hint {
        display: block;
        color: var(--color-surface-400);
        font-size: var(--text-sm);
      }
    }

    .assignment-table th:first-child,
    .assignment-table td:first-child {
      position: sticky;
      left: 0;
      background: var(--color-surface-900);
    }

    .assignment-table th:first-child {
      z-index: 2;
    }
  }
</style>

{#if me && canManageGroups()}
  {#if showCreateGroupModal}
    <div
      class="modal-backdrop"
      role="button"
      tabindex="0"
      onclick={resetCreateGroupModal}
      onkeydown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Escape") {
          event.preventDefault();
          resetCreateGroupModal();
        }
      }}
    >
      <div
        class="modal form-dialog"
        role="dialog"
        tabindex="0"
        aria-modal="true"
        aria-labelledby="create-group-modal-title"
        onclick={(event) => event.stopPropagation()}
        onkeydown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            resetCreateGroupModal();
          }
        }}
      >
        <h3 id="create-group-modal-title">Gruppe anlegen</h3>
        <div class="field-row">
          <label>
            <span>Gruppenname</span>
            <input bind:value={createGroupForm.name} placeholder="z. B. Bläser" />
          </label>
          <label>
            <span>Notizen</span>
            <input bind:value={createGroupForm.notes} placeholder="optional" />
          </label>
        </div>
        <div class="modal-actions">
          <button class="secondary" onclick={resetCreateGroupModal}>Abbrechen</button>
          <button class="primary" onclick={createNewGroup}>Anlegen</button>
        </div>
      </div>
    </div>
  {/if}

  <h1>Benutzer und Gruppen</h1>
  <Tabs {tabs} bind:activeTab idPrefix="group" label="Benutzer und Gruppen" />

  <div
    class="card"
    id="group-panel-groups"
    role="tabpanel"
    aria-labelledby="group-tab-groups"
    tabindex="0"
    hidden={activeTab !== "groups"}
  >
    <div class="row" style="justify-content: space-between; align-items: center;">
      <h2 style="margin: 0;">Gruppen verwalten</h2>
      <button class="primary table-icon-button" aria-label="Gruppe anlegen" title="Gruppe anlegen" onclick={openCreateGroupModal}>＋</button>
    </div>
    {#if groups.length === 0}
      <p>Noch keine Gruppen vorhanden.</p>
    {:else}
      <div class="table-wrap">
        <table class="editable-table mobile-cards">
          <colgroup>
            <col class="editable-table__name" />
            <col />
            <col class="editable-table__actions-column" />
          </colgroup>
          <thead>
            <tr>
              <th>Name</th>
              <th>Notizen</th>
              <th>Aktion</th>
            </tr>
          </thead>
          <tbody>
            {#each groups as group}
              <tr>
                <td data-label="Name"><input aria-label={`Name der Gruppe ${group.name || group.id}`} bind:value={group.name} onblur={(event) => saveGroupField(group, "name", event.currentTarget.value)} /></td>
                <td data-label="Notizen"><input aria-label={`Notizen für ${group.name || group.id}`} bind:value={group.notes} onblur={(event) => saveGroupField(group, "notes", event.currentTarget.value)} /></td>
                <td data-label="Aktion">
                  <div class="editable-table__actions">
                    <button
                      class="warn table-icon-button"
                      aria-label={`Gruppe ${group.name || group.id} löschen`}
                      title="Gruppe löschen"
                      onclick={() => removeGroup(group)}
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
  </div>

  <div
    class="card"
    id="group-panel-instruments"
    role="tabpanel"
    aria-labelledby="group-tab-instruments"
    tabindex="0"
    hidden={activeTab !== "instruments"}
  >
    <h2>Gruppen-Stimmen zuordnen</h2>
    {#if groups.length === 0 && instruments.length === 0}
      <p>Bitte zuerst eine Gruppe und ein Instrument anlegen.</p>
    {:else if groups.length === 0}
      <p>Bitte zuerst eine Gruppe anlegen.</p>
    {:else if instruments.length === 0}
      <p>Keine Instrumente vorhanden.</p>
    {:else}
      <p class="scroll-hint">Für weitere Gruppen horizontal scrollen.</p>
      <div class="table-wrap" role="region" aria-label="Instrumente und Gruppen, horizontal scrollbar">
        <table class="assignment-table">
          <thead>
            <tr>
              <th>
                <div class="filter-header">
                  <input bind:value={instrumentFilter} placeholder="Instrument" aria-label="Instrumente filtern" />
                </div>
              </th>
              {#each groups as group}
                <th>{group.name}</th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each instruments.filter((instrument) => {
              const haystack = `${instrument.instrument_name} ${instrument.instrument_tuning}`.toLowerCase();
              return haystack.includes(instrumentFilter.trim().toLowerCase());
            }) as instrument}
              <tr>
                <td>{instrument.instrument_name} ({instrument.instrument_tuning})</td>
                {#each groups as group}
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`${instrument.instrument_name} (${instrument.instrument_tuning}) der Gruppe ${group.name} zuordnen`}
                      checked={groupInstrumentAssignments[Number(group.id)]?.includes(Number(instrument.id)) ?? false}
                      onchange={(event) => toggleGroupInstrumentAssignment(instrument.id, group.id, event.currentTarget.checked)}
                    />
                  </td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </div>

  <div
    class="card"
    id="group-panel-users"
    role="tabpanel"
    aria-labelledby="group-tab-users"
    tabindex="0"
    hidden={activeTab !== "users"}
  >
    <h2>Benutzer-Gruppen zuordnen</h2>
    {#if users.length === 0 && groups.length === 0}
      <p>Bitte zuerst Gruppen und Benutzer anlegen.</p>
    {:else if users.length === 0}
      <p>Keine zuweisbaren Benutzer gefunden.</p>
    {:else if groups.length === 0}
      <p>Bitte zuerst Gruppen anlegen.</p>
    {:else}
      <p class="scroll-hint">Für weitere Gruppen horizontal scrollen.</p>
      <div class="table-wrap" role="region" aria-label="Benutzer und Gruppen, horizontal scrollbar">
        <table class="assignment-table">
          <thead>
            <tr>
              <th>
                <div class="filter-header">
                  <input bind:value={userFilter} placeholder="Benutzer" aria-label="Benutzer filtern" />
                </div>
              </th>
              {#each groups as group}
                <th>{group.name}</th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each users.filter((user) => {
              const haystack = `${user.clear_name} ${user.user_name}`.toLowerCase();
              return haystack.includes(userFilter.trim().toLowerCase());
            }) as user}
              <tr>
                <td>{user.clear_name} ({user.user_name})</td>
                {#each groups as group}
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`${user.clear_name} (${user.user_name}) der Gruppe ${group.name} zuordnen`}
                      checked={userGroupAssignments[Number(user.id)]?.includes(Number(group.id)) ?? false}
                      onchange={(event) => toggleUserGroupAssignment(user.id, group.id, event.currentTarget.checked)}
                    />
                  </td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </div>

  {#if me.user_group === "admin"}
    <div
      class="card"
      id="group-panel-all-users"
      role="tabpanel"
      aria-labelledby="group-tab-all-users"
      tabindex="0"
      hidden={activeTab !== "all-users"}
    >
      <UsersManager onUsersChanged={refreshAssignableUsers} />
    </div>
  {/if}
{/if}
