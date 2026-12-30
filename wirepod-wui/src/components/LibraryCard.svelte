<script lang="ts">
  import { api, type LibraryPluginInfo } from '../lib/api';

  interface Props {
    item: LibraryPluginInfo;
    installed: boolean;
    busy: boolean;
    error: string | null;
    onInstall: () => void | Promise<void>;
    onOpen: () => void;
  }

  let { item, installed, busy, error, onInstall, onOpen }: Props = $props();
  let logoFailed = $state(false);
</script>

<article class="library-card">
  <div class="library-card-logo">
    {#if item.has_logo && !logoFailed}
      <img
        src={api.libraryLogoUrl(item.name)}
        alt="Логотип {item.name}"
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

  <div class="library-card-body">
    <div class="library-card-title">
      <strong>{item.name}</strong>
      {#if installed}
        <span class="tag">установлен</span>
      {/if}
    </div>
    <p class="library-card-desc">{item.description || 'Описание отсутствует.'}</p>
    {#if item.dependencies.length > 0}
      <div class="library-card-deps">
        <span class="muted">Зависимости:</span>
        {#each item.dependencies as dependency (dependency)}
          <span class="tag">{dependency}</span>
        {/each}
      </div>
    {/if}
  </div>

  <div class="library-card-actions">
    {#if installed}
      <button type="button" class="btn" onclick={onOpen}>Открыть</button>
    {:else}
      <button type="button" class="btn primary" disabled={busy} onclick={onInstall}>
        {busy ? 'Установка…' : 'Установить'}
      </button>
    {/if}
  </div>

  {#if error}
    <div class="library-card-error" role="alert">{error}</div>
  {/if}
</article>
