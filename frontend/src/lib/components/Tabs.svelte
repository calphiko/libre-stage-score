<script>
  export let tabs;
  export let activeTab;
  export let idPrefix;
  export let label;
  export let onSelect = () => {};

  function selectTab(id) {
    activeTab = id;
    onSelect(id);
  }

  function handleKeydown(event, index) {
    let nextIndex;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") nextIndex = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    else return;

    event.preventDefault();
    selectTab(tabs[nextIndex].id);
    document.getElementById(`${idPrefix}-tab-${activeTab}`)?.focus();
  }
</script>

<div class="tabs" role="tablist" aria-label={label}>
  {#each tabs as tab, index (tab.id)}
    <button
      type="button"
      class="tab"
      id={`${idPrefix}-tab-${tab.id}`}
      role="tab"
      aria-selected={activeTab === tab.id}
      aria-controls={`${idPrefix}-panel-${tab.id}`}
      tabindex={activeTab === tab.id ? 0 : -1}
      onclick={() => selectTab(tab.id)}
      onkeydown={(event) => handleKeydown(event, index)}
    >{tab.label}</button>
  {/each}
</div>

<style>
  .tabs {
    display: flex;
    gap: 0.35rem;
    overflow-x: auto;
    margin-bottom: 0.65rem;
    padding-bottom: 0.25rem;
    border-bottom: 1px solid var(--color-surface-700);
  }

  .tab {
    flex-shrink: 0;
    border: 1px solid transparent;
    border-radius: 0.5rem;
    background: transparent;
    color: var(--color-surface-300);
  }

  .tab:hover {
    background: color-mix(in oklab, var(--color-primary-500) 12%, transparent);
    color: var(--color-surface-100);
  }

  .tab[aria-selected="true"] {
    border-color: color-mix(in oklab, var(--color-primary-500) 45%, transparent);
    background: color-mix(in oklab, var(--color-primary-500) 18%, var(--color-surface-900));
    color: var(--color-surface-100);
  }

  .tab:focus-visible {
    outline: 2px solid var(--color-primary-400);
    outline-offset: -2px;
  }
</style>
