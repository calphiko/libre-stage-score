<script>
  import { goto } from "$app/navigation";
  import { onMount } from "svelte";
  import {
    changePasswordByUser,
    getUser,
    updateUser,
  } from "$lib/api.js";
  import { showToast } from "$lib/toasts.js";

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

  let selfForm = { clear_name: "", email: "" };
  let passwordForm = { old_password: "", new_password: "" };
  async function loadAll() {
    error = "";
    ok = "";
    try {
      me = await getUser();
      selfForm = {
        clear_name: me.clear_name ?? "",
        email: me.email ?? "",
      };
    } catch (err) {
      error = err.message;
      goto("/");
    }
  }

  async function saveSelf() {
    error = "";
    ok = "";
    try {
      me = await updateUser(selfForm);
      if (me.email_warning) error = `Profil gespeichert. ${me.email_warning}`;
      else ok = "Profil aktualisiert";
    } catch (err) {
      error = err.message;
    }
  }

  async function savePassword() {
    error = "";
    ok = "";
    try {
      await changePasswordByUser({
        user_id: me.id,
        old_password: passwordForm.old_password,
        new_password: passwordForm.new_password,
      });
      passwordForm = { old_password: "", new_password: "" };
      ok = "Passwort geändert";
    } catch (err) {
      error = err.message;
    }
  }

  onMount(loadAll);
</script>

{#if me}
  <h1>Mein Profil</h1>
  <section class="card">
    <h2>Eigenes Profil</h2>
    <div class="row">
      <div style="flex: 1 1 220px">
        <label for="self-clear-name">Klarname</label>
        <input id="self-clear-name" bind:value={selfForm.clear_name} />
      </div>
      <div style="flex: 1 1 220px">
        <label for="self-email">E-Mail</label>
        <input id="self-email" type="email" bind:value={selfForm.email} />
      </div>
    </div>
    <p><button onclick={saveSelf}>Profil speichern</button></p>
  </section>

  <section class="card">
    <h2>Passwort ändern</h2>
    <div class="row">
      <div style="flex: 1 1 220px">
        <label for="old-password">Altes Passwort</label>
        <input id="old-password" type="password" bind:value={passwordForm.old_password} />
      </div>
      <div style="flex: 1 1 220px">
        <label for="new-password">Neues Passwort</label>
        <input id="new-password" type="password" bind:value={passwordForm.new_password} />
      </div>
    </div>
    <p><button onclick={savePassword}>Passwort speichern</button></p>
  </section>
{/if}
