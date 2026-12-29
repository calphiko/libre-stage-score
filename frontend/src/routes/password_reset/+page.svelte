<script>
  import { page } from "$app/stores";
  import { verifyPwResetToken, resetPassword } from "$lib/api.js";
  import { passwordRequirements } from "$lib/passwordRequirements.js";
  import PasswordVisibilityIcon from "$lib/components/icons/PasswordVisibilityIcon.svelte";
  import { showToast } from "$lib/toasts.js";
  import { onMount } from "svelte";

  let token = "";
  let userName = "";
  let newPassword = "";
  let confirmPassword = "";
  let showNewPassword = false;
  let showConfirmPassword = false;
  let submitting = false;
  let error = "";
  let ok = "";
  let tokenValid = false;

  $: requirements = passwordRequirements(newPassword);
  $: passwordsDiffer = confirmPassword !== "" && newPassword !== confirmPassword;

  $: if (error) {
    showToast(error, "error");
    error = "";
  }

  $: if (ok) {
    showToast(ok, "ok");
    ok = "";
  }

  onMount(async () => {
    token = $page.url.searchParams.get("token") ?? "";
    if (!token) {
      error = "Reset-Link ist ungültig";
      return;
    }
    try {
      const payload = await verifyPwResetToken(token);
      userName = payload.user_name;
      tokenValid = true;
    } catch (err) {
      error = err.message;
    }
  });

  async function doReset(event) {
    event.preventDefault();
    error = "";
    ok = "";
    if (submitting) return;
    if (!requirements.every((requirement) => requirement.met)) {
      error = "Bitte beachte die Passwortanforderungen.";
      return;
    }
    if (newPassword !== confirmPassword) {
      error = "Die Passwörter stimmen nicht überein.";
      return;
    }
    submitting = true;
    try {
      await resetPassword(token, newPassword);
      ok = "Passwort wurde zurückgesetzt";
      newPassword = "";
      confirmPassword = "";
      showNewPassword = false;
      showConfirmPassword = false;
    } catch (err) {
      error = err.message;
    } finally {
      submitting = false;
    }
  }
</script>

<section class="card reset-card">
  <h1>Passwort zurücksetzen</h1>

  {#if tokenValid}
    <p class="reset-user">Benutzer: <strong>{userName}</strong></p>
    <form class="reset-form" onsubmit={doReset}>
      <label for="new-password">Neues Passwort</label>
      <div class="password-field">
        <input
          id="new-password"
          type={showNewPassword ? "text" : "password"}
          bind:value={newPassword}
          autocomplete="new-password"
          aria-describedby="password-requirements"
          style="padding-right: 3.25rem;"
          required
        />
        <button
          type="button"
          class="password-toggle"
          aria-controls="new-password"
          aria-label={showNewPassword ? "Neues Passwort verbergen" : "Neues Passwort anzeigen"}
          title={showNewPassword ? "Passwort verbergen" : "Passwort anzeigen"}
          onclick={() => (showNewPassword = !showNewPassword)}
        >
          <PasswordVisibilityIcon visible={showNewPassword} />
        </button>
      </div>
      <div id="password-requirements" class="requirements">
        <p class="requirements-title">Dein Passwort benötigt</p>
        <ul class="requirements-list">
          {#each requirements as requirement}
            <li class:met={requirement.met}>
              <span class="requirement-icon" aria-hidden="true">{requirement.met ? "✓" : "○"}</span>
              <span class="sr-only">{requirement.met ? "Erfüllt:" : "Offen:"}</span>
              {requirement.label}
            </li>
          {/each}
        </ul>
      </div>
      <label for="confirm-password">Passwort wiederholen</label>
      <div class="password-field">
        <input
          id="confirm-password"
          type={showConfirmPassword ? "text" : "password"}
          bind:value={confirmPassword}
          autocomplete="new-password"
          aria-invalid={passwordsDiffer}
          aria-describedby={confirmPassword ? "password-confirmation" : undefined}
          style="padding-right: 3.25rem;"
          required
        />
        <button
          type="button"
          class="password-toggle"
          aria-controls="confirm-password"
          aria-label={showConfirmPassword ? "Passwortwiederholung verbergen" : "Passwortwiederholung anzeigen"}
          title={showConfirmPassword ? "Passwort verbergen" : "Passwort anzeigen"}
          onclick={() => (showConfirmPassword = !showConfirmPassword)}
        >
          <PasswordVisibilityIcon visible={showConfirmPassword} />
        </button>
      </div>
      {#if confirmPassword}
        <p id="password-confirmation" class="confirmation" class:met={!passwordsDiffer}>
          <span aria-hidden="true">{passwordsDiffer ? "✕" : "✓"}</span>
          {passwordsDiffer ? "Die Passwörter stimmen nicht überein." : "Die Passwörter stimmen überein."}
        </p>
      {/if}
      <div><button type="submit" disabled={submitting}>Passwort setzen</button></div>
    </form>
  {/if}
</section>

<style>
  .reset-card {
    max-width: 38rem;
    margin-inline: auto;
    padding: 1.25rem;
  }

  .reset-user {
    color: var(--color-surface-300);
    margin-bottom: 1rem;
  }

  .reset-form {
    display: grid;
    gap: 0.5rem;
  }

  .password-field {
    position: relative;
  }

  .password-toggle {
    position: absolute;
    top: 50%;
    right: 0.25rem;
    transform: translateY(-50%);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2.5rem;
    height: 2.5rem;
    min-height: 0;
    padding: 0;
    border: 0;
    background: transparent;
    box-shadow: none;
    color: var(--color-surface-300);
  }

  .password-toggle:hover {
    background: color-mix(in oklab, var(--color-surface-500) 20%, transparent);
    color: var(--color-surface-100);
  }

  .password-toggle:focus-visible {
    outline: 2px solid var(--color-primary-400);
    outline-offset: -2px;
  }

  .requirements {
    margin: 0.25rem 0 0.5rem;
    padding: 0.85rem 1rem;
    border: 1px solid var(--color-surface-700);
    border-radius: 0.5rem;
    background: color-mix(in oklab, var(--color-surface-900) 60%, transparent);
  }

  .requirements-title {
    margin: 0 0 0.5rem;
    font-weight: 600;
    color: var(--color-surface-200);
  }

  .requirements-list {
    display: grid;
    gap: 0.3rem;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .requirements-list li {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    color: var(--color-surface-300);
  }

  .requirements-list li.met,
  .confirmation.met {
    color: var(--color-success-300);
  }

  .requirement-icon {
    display: inline-flex;
    justify-content: center;
    width: 1.2rem;
    font-weight: 700;
    flex-shrink: 0;
  }

  .confirmation {
    margin: 0;
    color: var(--color-error-300);
    font-size: var(--text-sm);
  }

  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    white-space: nowrap;
    border: 0;
  }
</style>
