<script lang="ts">
  import { api, type PluginInfo, type UpdateStatus } from '../lib/api';
  import PluginUpdateButton from './PluginUpdateButton.svelte';

  interface Props {
    plugin: PluginInfo;
    selected: boolean;
    updateStatus?: UpdateStatus | null;
    loading?: boolean;
    onSelect: () => void;
    onUpdate: () => void;
    onCheck: () => void;
  }

  let { plugin, selected, updateStatus = null, loading = false, onSelect, onUpdate, onCheck }: Props =
    $props();

  let logoFailed = $state(false);

  function handleKeydown(event: KeyboardEvent) {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onSelect();
    }
  }
</script>

<div
  class="plugin-card {selected ? 'active' : ''}"
  role="button"
  tabindex="0"
  aria-pressed={selected}
  onclick={onSelect}
  onkeydown={handleKeydown}
>
  <div class="plugin-card-logo">
    {#if !logoFailed}
      <img
        src={api.pluginLogoUrl(plugin.name)}
        alt="Логотип {plugin.name}"
        loading="lazy"
        onerror={() => (logoFailed = true)}
      />
    {:else}
      <div class="plugin-logo-placeholder" aria-label="Логотип отсутствует">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.6"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <circle cx="9" cy="10" r="1.5" />
          <path d="M21 16l-5-5-4 4-2-2-7 7" />
          <path d="M3 3l18 18" />
        </svg>
        <span>нет логотипа</span>
      </div>
    {/if}
  </div>
  <div class="plugin-card-footer">
    <div class="plugin-item-text">
      <strong>{plugin.name}</strong>
      <small><span class="dot {plugin.status}"></span>{plugin.status}</small>
    </div>
    <PluginUpdateButton status={updateStatus} {loading} onUpdate={onUpdate} onCheck={onCheck} />
  </div>
</div>
