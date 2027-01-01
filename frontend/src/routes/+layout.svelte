<script>
  import "../app.css";
  import packageInfo from "../../package.json";
  import { goto } from "$app/navigation";
  import { page } from "$app/stores";
  import { onMount } from "svelte";
  import { getUser, isSetupRequired, logout } from "$lib/api.js";
  import SpokeSetup from "$lib/components/SpokeSetup.svelte";
  import { showToast, toasts } from "$lib/toasts.js";
  import { applyTheme, getDefaultTheme } from "$lib/theme";

  let user = null;
  let isMenuOpen = false;
  // Only the desktop app has a pairing step before login.
  let setupState = import.meta.env.VITE_DESKTOP === "1" ? "checking" : "done";

  $: currentPath = $page.url.pathname.replace(/\/+$/, "") || "/";

  async function refreshUser() {
    try {
      user = await getUser();
    } catch (_err) {
      user = null;
    }
  }

  function closeMenu() {
    isMenuOpen = false;
  }

  async function doLogout() {
    try {
      await logout();
      user = null;
      closeMenu();
      goto("/");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function checkSetup() {
    if (setupState === "checking") {
      setupState = (await isSetupRequired().catch(() => false)) ? "required" : "done";
    }
    if (setupState === "done") refreshUser();
  }

  onMount(() => {
    checkSetup();
    applyTheme(getDefaultTheme());
    const onAuthChanged = () => {
      closeMenu();
      refreshUser();
    };
    window.addEventListener("auth:changed", onAuthChanged);
    return () => {
      window.removeEventListener("auth:changed", onAuthChanged);
    };
  });
</script>

<header class="app-header">
  <div class="app-header__inner">
    <a href="/" class="app-header__brand" onclick={closeMenu} aria-label="Zur Startseite">
      <span class="app-header__logo" aria-hidden="true"><img src="logo_klein.png" alt="libreStage score" /></span>
    </a>
    <nav
      id="primary-navigation"
      class:app-header__menu--open={isMenuOpen}
      class="app-header__menu"
      aria-label="Hauptnavigation"
    >
      {#if user}
        <span class="app-header__meta app-header__mobile-meta">
          <span class="app-header__user-name">{user.user_name}</span>
          <span class="app-header__user-group">{user.user_group}</span>
        </span>
        <a
          class="app-header__link app-header__link--user"
          href="/songs"
          onclick={closeMenu}
          aria-current={currentPath === "/songs" ? "page" : undefined}
          aria-label="Stücke & Stimmen"
          aria-describedby="tooltip-songs"
        >
          <svg aria-hidden="true" viewBox="0 0 24 24">
            <path d="M5 3.5h10l4 4V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1z" />
            <path d="M15 3.5V8h4M8 12h8M8 16h4m4-1v5m0-5.5a2 2 0 1 0 2 2" />
          </svg>
          <span class="app-header__tooltip" id="tooltip-songs" role="tooltip">
            <span class="app-header__tooltip-heading">
              <strong>Stücke & Stimmen</strong>
              <span class="app-header__role-badge app-header__role-badge--user">User</span>
            </span>
            <span>Stücke durchsuchen; Editoren verwalten auch Sammlungen.</span>
          </span>
        </a>
        <a
          class="app-header__link app-header__link--user"
          href="/users"
          onclick={closeMenu}
          aria-current={currentPath === "/users" ? "page" : undefined}
          aria-label="Mein Profil"
          aria-describedby="tooltip-profile"
        >
          <svg aria-hidden="true" viewBox="0 0 24 24">
            <circle cx="12" cy="8" r="3" />
            <path d="M5 20c0-3.5 2.8-5.5 7-5.5s7 2 7 5.5" />
          </svg>
          <span class="app-header__tooltip" id="tooltip-profile" role="tooltip">
            <span class="app-header__tooltip-heading">
              <strong>Mein Profil</strong>
              <span class="app-header__role-badge app-header__role-badge--user">User</span>
            </span>
            <span>Profil und Passwort ändern.</span>
          </span>
        </a>
        {#if user.user_group === "admin" || user.user_group === "editor"}
          <a
            class="app-header__link app-header__link--editor"
            href="/groups"
            onclick={closeMenu}
            aria-current={currentPath === "/groups" ? "page" : undefined}
            aria-label="Benutzer und Gruppen"
            aria-describedby="tooltip-groups"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <circle cx="9" cy="8" r="3" />
              <path d="M3 20c0-3.1 2.5-5 6-5s6 1.9 6 5M16 5.5a3 3 0 0 1 0 5.8M18 15c1.9.7 3 2.3 3 5" />
            </svg>
            <span class="app-header__tooltip" id="tooltip-groups" role="tooltip">
              <span class="app-header__tooltip-heading">
                <strong>Benutzer und Gruppen</strong>
                <span class="app-header__role-badge app-header__role-badge--editor">Editor</span>
              </span>
              <span>Gruppen und Zuordnungen verwalten; Admins auch Benutzerkonten.</span>
            </span>
          </a>
          <a
            class="app-header__link app-header__link--editor"
            href="/song-metadata"
            onclick={closeMenu}
            aria-current={currentPath === "/song-metadata" ? "page" : undefined}
            aria-label="Stammdaten"
            aria-describedby="tooltip-metadata"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 1 4 17.5zM4 5.5v12M8 7h8M8 11h8M8 15h6" />
            </svg>
            <span class="app-header__tooltip" id="tooltip-metadata" role="tooltip">
              <span class="app-header__tooltip-heading">
                <strong>Stammdaten</strong>
                <span class="app-header__role-badge app-header__role-badge--editor">Editor</span>
              </span>
              <span>Instrumente und Stammdaten für Stücke verwalten.</span>
            </span>
          </a>
          <a
            class="app-header__link app-header__link--editor"
            href="/magic-links"
            onclick={closeMenu}
            aria-current={currentPath === "/magic-links" ? "page" : undefined}
            aria-label="Magic-Link-Verwaltung"
            aria-describedby="tooltip-magic-links"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d="M10 13a5 5 0 0 0 7.1 0l2-2a5 5 0 0 0-7.1-7.1l-1.2 1.2M14 11a5 5 0 0 0-7.1 0l-2 2A5 5 0 0 0 12 20l1.2-1.2" />
            </svg>
            <span class="app-header__tooltip" id="tooltip-magic-links" role="tooltip">
              <span class="app-header__tooltip-heading">
                <strong>Magic-Link-Verwaltung</strong>
                <span class="app-header__role-badge app-header__role-badge--editor">Editor</span>
              </span>
              <span>Freigabelinks erstellen und verwalten.</span>
            </span>
          </a>
        {/if}
        {#if user.user_group === "admin"}
          <a
            class="app-header__link app-header__link--admin"
            href="/sync"
            onclick={closeMenu}
            aria-current={currentPath === "/sync" ? "page" : undefined}
            aria-label="Systemeinstellungen"
            aria-describedby="tooltip-sync"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d="M20 7v5h-5M4 17v-5h5" />
              <path d="M5.6 9A7 7 0 0 1 18 6l2 2M4 16l2 2a7 7 0 0 0 12.4-3" />
            </svg>
            <span class="app-header__tooltip" id="tooltip-sync" role="tooltip">
              <span class="app-header__tooltip-heading">
                <strong>Systemeinstellungen</strong>
                <span class="app-header__role-badge app-header__role-badge--admin">Admin</span>
              </span>
              <span>Synchronisation und E-Mail-Versand verwalten.</span>
            </span>
          </a>
        {/if}
        <button
          class="secondary app-header__link app-header__link--logout"
          onclick={doLogout}
          aria-label="Logout"
          aria-describedby="tooltip-logout"
        >
          <svg aria-hidden="true" viewBox="0 0 24 24">
            <path d="M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M16 16l4-4-4-4m4 4H9" />
          </svg>
          <span class="app-header__tooltip" id="tooltip-logout" role="tooltip">
            <strong>Logout</strong>
            <span>Die Sitzung sicher beenden.</span>
          </span>
        </button>
      {:else}
        <a
          class="app-header__link app-header__link--user"
          href="/"
          onclick={closeMenu}
          aria-current={currentPath === "/" ? "page" : undefined}
          aria-label="Login"
          aria-describedby="tooltip-login"
        >
          <svg aria-hidden="true" viewBox="0 0 24 24">
            <circle cx="10" cy="8" r="3" />
            <path d="M4 20c0-3.2 2.5-5 6-5s6 1.8 6 5M18 12V4m-3 3 3-3 3 3" />
          </svg>
          <span class="app-header__tooltip" id="tooltip-login" role="tooltip">
            <span class="app-header__tooltip-heading">
              <strong>Login</strong>
              <span class="app-header__role-badge app-header__role-badge--user">User</span>
            </span>
            <span>Mit deinem Konto anmelden.</span>
          </span>
        </a>
      {/if}
    </nav>
    <div class="app-header__actions">
      {#if user}
        <span class="app-header__meta">
          <span class="app-header__user-name">{user.user_name}</span>
          <span class="app-header__user-group">{user.user_group}</span>
        </span>
      {/if}
      <button
        class="secondary app-header__burger"
        onclick={() => (isMenuOpen = !isMenuOpen)}
        aria-label={isMenuOpen ? "Menü schließen" : "Menü öffnen"}
        title={isMenuOpen ? "Menü schließen" : "Menü öffnen"}
        aria-expanded={isMenuOpen}
        aria-controls="primary-navigation"
      >
        {isMenuOpen ? "✕" : "☰"}
      </button>
    </div>
  </div>
</header>

<main>
  {#if setupState === "done"}
    <slot />
  {:else if setupState === "required"}
    <SpokeSetup />
  {/if}
</main>

{#if $toasts.length > 0}
  <div class="toast-stack" aria-live="polite" aria-atomic="true">
    {#each $toasts as toast (toast.id)}
      <div class={`toast ${toast.type === "error" ? "toast-error" : "toast-ok"}`}>
        {toast.message}
      </div>
    {/each}
  </div>
{/if}

<footer class="app-footer">
  <small>
    Version {packageInfo.version} ·
    <a href="https://pakleds-patentoffice.de" target="_blank" rel="noopener noreferrer">
      pakleds-patentoffice.de
    </a>
  </small>
</footer>

<style>
  .app-footer {
    padding: 0.35rem 0.65rem;
    color: var(--color-surface-400);
    font-size: 0.65rem;
    text-align: center;
  }

  .app-footer a {
    color: inherit;
  }

  .app-header__brand {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    flex-shrink: 0;
    transform: translateY(-2px);
    color: inherit;
    text-decoration: none;
  }

  .app-header__logo {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 2.2rem;
    box-sizing: border-box;
    height: 50px;
    padding: 0 0.35rem;
    isolation: isolate;
    font-size: 0.72rem;
    font-weight: 600;
    line-height: 1;
  }

  .app-header__logo::before {
    position: absolute;
    z-index: -1;
    inset: -0.6rem 0;
    content: "";
  }

  .app-header__logo img {
    position: relative;
    z-index: 1;
    width: auto;
    height: 100%;
  }

  .app-header__burger {
    min-width: 2rem;
    min-height: 2.4rem;
    padding: 0.25rem 0.55rem;
    line-height: 1;
    font-size: 1.15rem;
    border-radius: 0.7rem;
  }

  .app-header__actions {
    display: inline-flex;
    align-items: center;
    gap: 0.75rem;
    margin-left: auto;
    flex-shrink: 0;
  }

  .app-header__menu {
    display: none;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.15rem 0.35rem;
    width: 100%;
    min-width: 0;
    order: 3;
    margin: 0;
    padding: 0 0 0.25rem;
  }

  .app-header__meta {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    color: var(--color-surface-300);
    font-size: var(--text-sm);
  }

  .app-header__mobile-meta {
    display: none;
  }

  .app-header__user-name {
    font-weight: 600;
    color: var(--color-surface-100);
  }

  .app-header__user-group {
    padding: 0.04rem 0.4rem;
    border: 1px solid color-mix(in oklab, var(--color-surface-500) 35%, transparent);
    border-radius: 999px;
    color: var(--color-surface-300);
    font-size: 0.75rem;
  }

  .app-header__link {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2.55rem;
    height: 2.55rem;
    padding: 0;
    border: 1px solid color-mix(in oklab, var(--page-role-color) 36%, transparent);
    border-radius: 0.75rem;
    background: color-mix(in oklab, var(--page-role-color) 8%, transparent);
    color: var(--page-role-color);
    text-decoration: none;
    cursor: pointer;
    transition: background-color 140ms ease, border-color 140ms ease, transform 140ms ease;
  }

  .app-header__link:hover {
    background: color-mix(in oklab, var(--page-role-color) 18%, transparent);
    border-color: color-mix(in oklab, var(--page-role-color) 64%, transparent);
    color: var(--page-role-color);
    transform: translateY(-1px);
  }

  .app-header__link[aria-current="page"] {
    border-color: color-mix(in oklab, var(--page-role-color) 85%, transparent);
    background: color-mix(in oklab, var(--page-role-color) 24%, transparent);
    box-shadow: inset 0 -3px var(--page-role-color);
  }

  .app-header__link svg {
    width: 1.25rem;
    height: 1.25rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.7;
    stroke-linecap: round;
    stroke-linejoin: round;
    flex-shrink: 0;
  }

  .app-header__tooltip {
    position: absolute;
    z-index: 20;
    top: calc(100% + 0.55rem);
    left: 50%;
    display: none;
    flex-direction: column;
    gap: 0.2rem;
    width: 13.5rem;
    padding: 0.7rem 0.8rem;
    transform: translateX(-50%);
    border: 1px solid color-mix(in oklab, var(--color-surface-600) 70%, transparent);
    border-radius: 0.75rem;
    background: var(--color-surface-900);
    box-shadow: 0 12px 30px oklch(0 0 0 / 0.32);
    color: var(--color-surface-300);
    font-size: 0.8rem;
    font-weight: 400;
    line-height: 1.4;
    text-align: left;
    white-space: normal;
    pointer-events: none;
  }

  .app-header__tooltip strong {
    color: var(--color-surface-100);
    font-size: 0.88rem;
    font-weight: 650;
  }

  .app-header__tooltip-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }

  .app-header__role-badge {
    flex-shrink: 0;
    padding: 0.08rem 0.4rem;
    border-radius: 999px;
    font-size: 0.66rem;
    font-weight: 650;
    line-height: 1.4;
  }

  .app-header__role-badge--user {
    background: color-mix(in oklab, #38bdf8 14%, transparent);
    color: #38bdf8;
  }

  .app-header__role-badge--editor {
    background: color-mix(in oklab, #a78bfa 14%, transparent);
    color: #a78bfa;
  }

  .app-header__role-badge--admin {
    background: color-mix(in oklab, #fb923c 14%, transparent);
    color: #fb923c;
  }

  .app-header__link:hover .app-header__tooltip,
  .app-header__link:focus-visible .app-header__tooltip {
    display: flex;
  }

  .app-header__link--user {
    --page-role-color: #38bdf8;
  }

  .app-header__link--editor {
    --page-role-color: #a78bfa;
  }

  .app-header__link--admin {
    --page-role-color: #fb923c;
  }

  .app-header__link--logout {
    --page-role-color: var(--color-surface-300);
  }

  .app-header__burger:focus-visible,
  .app-header__link:focus-visible {
    outline: 2px solid var(--color-primary-400);
    outline-offset: 2px;
  }

  .app-header__menu--open {
    display: flex;
  }

  @media (min-width: 720px) {
    .app-header__burger {
      display: none;
    }

    .app-header__menu {
      position: absolute;
      left: 50%;
      display: flex;
      flex: none;
      flex-wrap: nowrap;
      justify-content: center;
      width: min(720px, calc(100% - 360px));
      max-width: 720px;
      order: 0;
      padding: 0;
      transform: translateX(-50%);
    }

    .app-header__link {
      flex: 1 1 0;
      width: auto;
    }

    .app-header__mobile-meta {
      display: none;
    }
  }

  @media (min-width: 720px) and (max-width: 1279px) {
    .app-header__logo img {
      max-width: 150px;
      height: auto;
    }

    .app-header__user-name {
      max-width: 90px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  @media (max-width: 719px) {
    .app-header__actions .app-header__meta {
      display: none;
    }

    .app-header__menu {
      flex-direction: column;
      align-items: stretch;
    }

    .app-header__mobile-meta {
      display: inline-flex;
      padding: 0.25rem 0.4rem;
    }

    .app-header__link {
      width: 100%;
      height: auto;
      min-height: 3.2rem;
      justify-content: flex-start;
      gap: 0.8rem;
      padding: 0.5rem 0.7rem;
      text-align: left;
    }

    .app-header__link[aria-current="page"] {
      box-shadow: inset 3px 0 var(--page-role-color);
    }

    .app-header__tooltip {
      position: static;
      display: flex;
      width: auto;
      padding: 0;
      transform: none;
      border: 0;
      border-radius: 0;
      background: transparent;
      box-shadow: none;
      font-size: 0.78rem;
    }

    .app-header__tooltip strong {
      font-size: 0.86rem;
    }
  }

  .toast-stack {
    position: fixed;
    top: 0.75rem;
    right: 0.75rem;
    z-index: 1200;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    pointer-events: none;
  }

  .toast {
    padding: 0.45rem 0.6rem;
    border-radius: 0.5rem;
    border: 1px solid;
    box-shadow: 0 10px 28px oklch(0 0 0 / 0.28);
    font-size: 0.86rem;
    line-height: 1.25;
    max-width: min(90vw, 360px);
  }

  .toast-ok {
    background: color-mix(in oklab, var(--color-success-900) 78%, var(--color-surface-950));
    border-color: color-mix(in oklab, var(--color-success-500) 55%, transparent);
    color: var(--color-success-200);
  }

  .toast-error {
    background: color-mix(in oklab, var(--color-error-900) 78%, var(--color-surface-950));
    border-color: color-mix(in oklab, var(--color-error-500) 55%, transparent);
    color: var(--color-error-200);
  }
</style>
