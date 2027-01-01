<script>
  export let user;
  export let onlogout;
  export let onprofile;
  export let currentPath;
  export let mobile = false;

  let menu;
  let summary;

  function closeOnOutsideClick(event) {
    if (menu?.open && !menu.contains(event.target)) menu.open = false;
  }

  function closeOnEscape(event) {
    if (event.key === "Escape" && menu?.open) {
      menu.open = false;
      summary.focus();
    }
  }

  function requestLogout() {
    menu.open = false;
    summary.focus();
    onlogout();
  }

  function openProfile() {
    menu.open = false;
    onprofile();
  }
</script>

<svelte:window onclick={closeOnOutsideClick} onfocusin={closeOnOutsideClick} onkeydown={closeOnEscape} />

<details class:mobile bind:this={menu}>
  <summary bind:this={summary} aria-label={`Benutzermenü für ${user.user_name}, Rolle ${user.user_group}`}>
    <span class="user-name">{user.user_name}</span>
    <span class="user-group">{user.user_group}</span>
    <span class="chevron" aria-hidden="true">▾</span>
  </summary>
  <div class="menu-content">
    <a href="/users" onclick={openProfile} aria-current={currentPath === "/users" ? "page" : undefined}>Mein Profil</a>
    <button type="button" class="secondary" onclick={requestLogout}>Logout</button>
  </div>
</details>

<style>
  details {
    position: relative;
    min-width: 0;
  }

  summary {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.35rem 0.45rem;
    border: 1px solid transparent;
    border-radius: 0.5rem;
    color: var(--color-surface-300);
    font-size: var(--text-sm);
    cursor: pointer;
    list-style: none;
  }

  summary::-webkit-details-marker {
    display: none;
  }

  summary:hover,
  details[open] summary {
    border-color: var(--color-surface-600);
    background: var(--color-surface-800);
  }

  summary:focus-visible {
    outline: 2px solid var(--color-primary-400);
    outline-offset: 2px;
  }

  .user-name {
    font-weight: 600;
    color: var(--color-surface-100);
  }

  .user-group {
    padding: 0.04rem 0.4rem;
    border: 1px solid color-mix(in oklab, var(--color-surface-500) 35%, transparent);
    border-radius: 999px;
    color: var(--color-surface-300);
    font-size: 0.75rem;
  }

  .menu-content {
    position: absolute;
    z-index: 20;
    top: calc(100% + 0.35rem);
    right: 0;
    min-width: 10rem;
    padding: 0.4rem;
    border: 1px solid var(--color-surface-600);
    border-radius: 0.75rem;
    background: var(--color-surface-900);
    box-shadow: 0 12px 30px oklch(0 0 0 / 0.32);
  }

  .menu-content a,
  .menu-content button {
    display: block;
    width: 100%;
    text-align: left;
  }

  .menu-content a {
    padding: 0.4rem 0.7rem;
    border-radius: 0.5rem;
    color: var(--color-surface-100);
    text-decoration: none;
  }

  .menu-content a:hover,
  .menu-content a[aria-current="page"] {
    background: var(--color-surface-800);
  }

  .mobile .menu-content {
    position: static;
    margin: 0.25rem 0 0.5rem;
    box-shadow: none;
  }

  @media (min-width: 720px) and (max-width: 1279px) {
    .user-name {
      max-width: 90px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }
</style>
