<script lang="ts">
  import LibraryCard from './LibraryCard.svelte';
  import type { LibraryPluginInfo, PluginInfo } from '../lib/api';

  interface Props {
    items: LibraryPluginInfo[];
    plugins: PluginInfo[];
    loading: boolean;
    busy: Record<string, boolean>;
    errors: Record<string, string>;
    error: string | null;
    onRefresh: () => void | Promise<void>;
    onInstall: (name: string) => void | Promise<void>;
    onOpen: (name: string) => void;
  }

  let { items, plugins, loading, busy, errors, error, onRefresh, onInstall, onOpen }: Props =
    $props();

  let installedNames = $derived(new Set(plugins.map((plugin) => plugin.name)));
  let installedCount = $derived(
    items.filter((item) => item.installed || installedNames.has(item.name)).length,
  );
</script>

<section class="library">
  <div class="library-head">
    <div>
      <h2>Базовая библиотека плагинов</h2>
      <p class="muted">
        Стандартные плагины wirepod continuation — установка в один клик. Установлено:
        {installedCount} из {items.length}.
      </p>
    </div>
    <button type="button" class="btn" disabled={loading} onclick={onRefresh}>
      {loading ? 'Обновление…' : 'Обновить'}
    </button>
  </div>

  {#if error}
    <div class="banner error" role="alert">{error}</div>
  {/if}

  {#if loading && items.length === 0}
    <p class="muted">Загрузка библиотеки…</p>
  {:else if items.length === 0 && !error}
    <div class="empty">
      <h2>Библиотека пуста</h2>
      <p class="muted">В базовой библиотеке не найдено ни одного плагина.</p>
    </div>
  {:else}
    <div class="library-grid">
      {#each items as item (item.name)}
        <LibraryCard
          {item}
          installed={item.installed || installedNames.has(item.name)}
          busy={Boolean(busy[item.name])}
          error={errors[item.name] || null}
          onInstall={() => onInstall(item.name)}
          onOpen={() => onOpen(item.name)}
        />
      {/each}
    </div>
  {/if}
</section>
