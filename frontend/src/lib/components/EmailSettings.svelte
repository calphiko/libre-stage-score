<script>
  import { onMount } from "svelte";
  import { getEmailSettings, saveEmailSettings, testEmailSettings } from "$lib/api.js";
  import { showToast } from "$lib/toasts.js";

  let settings = null;
  let password = "";
  let clearPassword = false;
  let recipient = "";
  let busy = false;

  onMount(async () => {
    try {
      settings = await getEmailSettings();
    } catch (error) {
      showToast(error.message, "error");
    }
  });

  async function save() {
    busy = true;
    try {
      settings = await saveEmailSettings({
        host: settings.host,
        port: Number(settings.port),
        security: settings.security,
        username: settings.username,
        sender: settings.sender,
        password: clearPassword ? "" : password || null,
      });
      password = "";
      clearPassword = false;
      showToast("E-Mail-Einstellungen gespeichert.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      busy = false;
    }
  }

  async function test() {
    busy = true;
    try {
      await testEmailSettings(recipient);
      showToast("Test-E-Mail versendet.", "ok");
    } catch (error) {
      showToast(error.message, "error");
    } finally {
      busy = false;
    }
  }
</script>

<h2>E-Mail-Einstellungen</h2>
{#if settings}
  <p>Der Test verwendet die gespeicherten Einstellungen. Das SMTP-Passwort wird in der lokalen Datenbank gespeichert.</p>
  <form onsubmit={(event) => { event.preventDefault(); save(); }}>
    <div class="row">
      <label>SMTP-Server <input bind:value={settings.host} required maxlength="255" /></label>
      <label>Port <input type="number" bind:value={settings.port} min="1" max="65535" required /></label>
      <label>Verschlüsselung
        <select bind:value={settings.security}>
          <option value="starttls">STARTTLS</option>
          <option value="tls">TLS</option>
        </select>
      </label>
    </div>
    <div class="row">
      <label>Absenderadresse <input type="email" bind:value={settings.sender} required /></label>
      <label>Benutzername <input bind:value={settings.username} autocomplete="off" /></label>
      <label>Passwort <input type="password" bind:value={password} disabled={clearPassword} autocomplete="new-password" placeholder={settings.has_password ? "Unverändert lassen" : ""} /></label>
    </div>
    {#if settings.has_password}
      <label><input type="checkbox" bind:checked={clearPassword} /> Gespeichertes Passwort löschen</label>
    {/if}
    <p><button disabled={busy}>Speichern</button></p>
  </form>
  <form onsubmit={(event) => { event.preventDefault(); test(); }}>
    <label>Test-Empfänger <input type="email" bind:value={recipient} required /></label>
    <p><button class="secondary" disabled={busy || !settings.configured}>Test-E-Mail senden</button></p>
  </form>
{/if}
