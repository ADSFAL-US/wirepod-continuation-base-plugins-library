<script lang="ts">
  import { api, type PluginInfo } from '../lib/api';
  import { renderMarkdown } from '../lib/markdown';

  interface Props {
    plugin: PluginInfo | null;
  }

  let { plugin }: Props = $props();

  let readme = $state('');
  let loading = $state(false);
  let failed = $state(false);
  let rendered = $derived(renderMarkdown(readme));
  let pluginName = $derived(plugin?.name ?? null);
  let loadedName: string | null = null;
  const readmeCache = new Map<string, string>();

  $effect(() => {
    const name = pluginName;
    if (name === loadedName) return;
    loadedName = name;
    failed = false;
    if (!name) {
      readme = '';
      loading = false;
      return;
    }
    const cached = readmeCache.get(name);
    if (cached !== undefined) {
      readme = cached;
      loading = false;
      return;
    }
    let cancelled = false;
    loading = true;
    api
      .getPluginReadme(name)
      .then((response) => {
        if (cancelled) return;
        readmeCache.set(name, response.content);
        readme = response.content;
      })
      .catch(() => {
        if (!cancelled) failed = true;
      })
      .finally(() => {
        if (!cancelled) loading = false;
      });
    return () => {
      cancelled = true;
    };
  });
</script>

<div class="preview-card">
  {#if plugin}
    <div class="preview-head">
      <span class="dot {plugin.status}"></span>
      <h2>{plugin.name}</h2>
    </div>
    <div class="readme">
      {#if loading}
        <p class="muted">Загрузка README…</p>
      {:else if failed}
        <p class="muted">Не удалось загрузить README.</p>
      {:else if readme.trim()}
        <div class="markdown">{@html rendered}</div>
      {:else}
        <p class="muted">README не найден.</p>
      {/if}
    </div>
  {:else}
    <div class="preview-empty">
      <h2>Превью плагина</h2>
      <p class="muted">
        Выберите установленный плагин справа, чтобы увидеть его название и README.
      </p>
    </div>
  {/if}
</div>
