<script lang="ts">
  import MethodTester from './MethodTester.svelte';
  import OptionsForm from './OptionsForm.svelte';
  import type { PluginInfo } from '../lib/api';

  interface Props {
    plugin: PluginInfo;
    busy: string | null;
    onAction: (name: string, action: 'start' | 'stop' | 'restart') => void | Promise<void>;
    onOptionsChanged?: () => void | Promise<void>;
  }

  let { plugin, busy, onAction, onOptionsChanged }: Props = $props();

  let isBusy = $derived(busy === plugin.name);
  let canStop = $derived(
    ['running', 'starting', 'building', 'discovered'].includes(plugin.status),
  );
</script>

<div class="detail">
  <section class="card">
    <div class="detail-head">
      <div>
        <h2>{plugin.name}</h2>
        {#if plugin.detail}
          <p class="muted">{plugin.detail}</p>
        {/if}
      </div>
      <span class="status {plugin.status}">
        <span class="dot {plugin.status}"></span>
        {plugin.status}
      </span>
    </div>

    {#if plugin.error}
      <div class="banner error" role="alert" style="margin: 14px 0 0;">{plugin.error}</div>
    {/if}

    <div class="actions">
      <button
        type="button"
        class="btn primary"
        disabled={isBusy || plugin.status === 'running'}
        onclick={() => onAction(plugin.name, 'start')}
      >
        Запустить
      </button>
      <button
        type="button"
        class="btn"
        disabled={isBusy || !canStop || plugin.pinned}
        title={plugin.pinned ? 'Плагин закреплён и не может быть остановлен' : ''}
        onclick={() => onAction(plugin.name, 'stop')}
      >
        Остановить
      </button>
      {#if plugin.pinned}
        <span class="tag">закреплён · нельзя остановить</span>
      {/if}
      <button
        type="button"
        class="btn"
        disabled={isBusy}
        onclick={() => onAction(plugin.name, 'restart')}
      >
        Пересобрать и перезапустить
      </button>
    </div>
  </section>

  <section class="card">
    <h3 class="section-title">Зависимости и порты</h3>
    <div class="kv">
      <div class="kv-row">
        <span class="muted">Обязательные:</span>
        {#if plugin.dependencies.required.length === 0}
          <span class="muted">нет</span>
        {:else}
          {#each plugin.dependencies.required as dependency (dependency)}
            <span
              class="tag {plugin.dependencies.missing_required.includes(dependency) ? 'missing' : ''}"
            >
              {dependency}{plugin.dependencies.missing_required.includes(dependency) ? ' (нет)' : ''}
            </span>
          {/each}
        {/if}
      </div>
      <div class="kv-row">
        <span class="muted">Рекомендованные:</span>
        {#if plugin.dependencies.recommends.length === 0}
          <span class="muted">нет</span>
        {:else}
          {#each plugin.dependencies.recommends as dependency (dependency)}
            <span
              class="tag {plugin.dependencies.missing_recommends.includes(dependency)
                ? 'warn'
                : ''}"
            >
              {dependency}{plugin.dependencies.missing_recommends.includes(dependency)
                ? ' (не установлен)'
                : ''}
            </span>
          {/each}
        {/if}
      </div>
      <div class="kv-row">
        <span class="muted">Порты (хост → контейнер):</span>
        {#if plugin.ports.length === 0}
          <span class="muted">не публикуются</span>
        {:else}
          {#each plugin.ports as port (port.container)}
            <span class="tag">{port.host} → {port.container}/tcp</span>
          {/each}
        {/if}
      </div>
    </div>
  </section>

  <OptionsForm
    name={plugin.name}
    schema={plugin.options}
    methods={plugin.methods}
    onSaved={onOptionsChanged}
  />

  {#if plugin.methods.length > 0}
    <section class="card">
      <h3 class="section-title">REST-методы</h3>
      <div class="methods">
        {#each plugin.methods as method (method.id)}
          <MethodTester pluginName={plugin.name} {method} />
        {/each}
      </div>
    </section>
  {/if}
</div>
