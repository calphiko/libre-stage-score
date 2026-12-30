<script>
  import { onMount } from "svelte";
  import { pairSpoke, waitForApp } from "$lib/api.js";

  let hubUrl = "";
  let code = "";
  let busy = false;
  let error = "";
  let input;

  async function submit(event) {
    event.preventDefault();
    error = "";
    busy = true;
    try {
      await pairSpoke(hubUrl.trim(), code.trim());
      await waitForApp();
      window.location.assign("/");
    } catch (err) {
      error = err.message;
      busy = false;
    }
  }

  onMount(() => input.focus());
</script>

<section class="card">
  <h1>Mit Hub verbinden</h1>
  <p>Den Kopplungscode erzeugt ein Admin auf dem Hub unter <em>Systemeinstellungen → Synchronisation</em>.</p>
  <form onsubmit={submit}>
    <label for="hub-url">Hub-Adresse
      <input id="hub-url" bind:this={input} bind:value={hubUrl} placeholder="musik.example.org" required />
    </label>
    <label for="pairing-code">Kopplungscode
      <input id="pairing-code" bind:value={code} placeholder="XXXX-XXXX-XXXX" autocomplete="off" required />
    </label>
    {#if error}<p class="message error" role="alert">{error}</p>{/if}
    <button type="submit" disabled={busy}>{busy ? "Verbinde…" : "Verbinden"}</button>
  </form>
</section>

<style>
  section {
    max-width: 28rem;
    margin: 2rem auto;
  }

  form {
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
  }
</style>
