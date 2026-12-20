<script>
  import { onMount } from "svelte";
  import {
    clearMagicLinkToken,
    getMagicLinkSession,
    getSharedScoreDocument,
    getSharedSongs,
    redeemMagicLink,
  } from "$lib/api.js";

  let error = "";
  let songs = [];
  let activeSong = null;
  let activeSongScores = [];
  let loading = true;

  function currentFragmentToken() {
    return typeof window === "undefined" ? "" : window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "";
  }

  function removeFragment() {
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }

  async function openPdf(scoreId) {
    try {
      const operationId = crypto.randomUUID();
      const response = await getSharedScoreDocument(scoreId, operationId);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (openError) {
      error = openError.message;
    }
  }

  async function loadSongs() {
    songs = await getSharedSongs();
  }

  async function selectSong(song) {
    activeSong = song;
    const { getSharedSong } = await import("$lib/api.js");
    const detail = await getSharedSong(song.id);
    activeSongScores = detail.scores ?? [];
  }

  onMount(async () => {
    const token = currentFragmentToken();
    removeFragment();
    try {
      if (token) {
        clearMagicLinkToken();
        await redeemMagicLink(token);
      } else {
        await getMagicLinkSession();
      }
      await loadSongs();
    } catch (linkError) {
      clearMagicLinkToken();
      error = token ? linkError.message : "Kein gültiger Magic-Link angegeben.";
    } finally {
      loading = false;
    }
  });

  function leaveShareMode() {
    clearMagicLinkToken();
    window.location.assign("/");
  }
</script>

<section class="card">
  <div class="share-header">
    <div>
      <h1>Freigegebene Stücke</h1>
      <p>Nur-Lese-Modus mit einem Magic-Link</p>
    </div>
    <button class="secondary" onclick={leaveShareMode}>Freigabemodus verlassen</button>
  </div>

  {#if loading}
    <p>Freigabe wird geprüft…</p>
  {:else if error}
    <p class="error" role="alert">{error}</p>
  {:else}
    {#if songs.length === 0}
      <p>Für diesen Link sind keine Stücke verfügbar.</p>
    {:else}
      <div class="share-layout">
        <aside>
          {#each songs as song}
            <button class:active={activeSong?.id === song.id} onclick={() => selectSong(song)}>{song.name}</button>
          {/each}
        </aside>
        <div>
          {#if activeSong}
            <h2>{activeSong.name}</h2>
            {#if activeSongScores.length === 0}
              <p>Keine freigegebenen Stimmen.</p>
            {:else}
              {#each activeSongScores as score}
                <button class="score-button" onclick={() => openPdf(score.id)}>
                  {score.instrument_name ?? `Stimme ${score.id}`}
                </button>
              {/each}
            {/if}
          {:else}
            <p>Wähle ein Stück aus.</p>
          {/if}
        </div>
      </div>
    {/if}
  {/if}
</section>

<style>
  .share-header { display: flex; justify-content: space-between; align-items: start; gap: 1rem; }
  .share-layout { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; }
  aside { display: flex; flex-direction: column; gap: 0.35rem; }
  aside button { text-align: left; }
  aside button.active { border-width: 2px; }
  .score-button { display: block; margin: 0.35rem 0; }
  @media (max-width: 700px) { .share-layout { grid-template-columns: 1fr; } .share-header { flex-direction: column; } }
</style>
