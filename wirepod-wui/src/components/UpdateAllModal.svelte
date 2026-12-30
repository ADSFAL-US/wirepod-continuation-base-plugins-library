<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type BulkUpdateStatus } from '../lib/api';

  interface Props {
    onClose: () => void;
    onFinished: () => void;
  }

  let { onClose, onFinished }: Props = $props();

  const MIB = 1024 * 1024;
  const GIB = 1024 * MIB;

  let status = $state<BulkUpdateStatus | null>(null);
  let error = $state<string | null>(null);
  let pollTimer: number | undefined;
  let cancelled = false;
  let finishedNotified = false;

  function formatBytes(bytes: number): string {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 Б';
    if (bytes >= GIB) return `${(bytes / GIB).toFixed(2)} ГБ`;
    if (bytes >= MIB) return `${(bytes / MIB).toFixed(2)} МБ`;
    if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
    return `${Math.round(bytes)} Б`;
  }

  function formatDuration(seconds: number | null): string {
    if (seconds === null || !Number.isFinite(seconds) || seconds <= 0) return '—';
    const total = Math.round(seconds);
    if (total < 60) return `${total} с`;
    const minutes = Math.floor(total / 60);
    const rest = total % 60;
    return `${minutes} мин ${rest} с`;
  }

  function isFinished(value: string): boolean {
    return value !== 'running' && value !== 'idle';
  }

  function notifyFinished() {
    if (finishedNotified) return;
    finishedNotified = true;
    onFinished();
  }

  async function poll() {
    if (cancelled) return;
    try {
      const next = await api.getUpdateAllStatus();
      if (cancelled) return;
      status = next;
      if (isFinished(next.status)) {
        notifyFinished();
        return;
      }
    } catch (cause) {
      if (!cancelled) {
        error = cause instanceof Error ? cause.message : String(cause);
        notifyFinished();
        return;
      }
    }
    pollTimer = window.setTimeout(poll, 500);
  }

  onMount(() => {
    (async () => {
      try {
        const started = await api.startUpdateAllPlugins();
        if (cancelled) return;
        status = started;
        if (started.status === 'running') {
          pollTimer = window.setTimeout(poll, 500);
        } else {
          notifyFinished();
        }
      } catch (cause) {
        if (!cancelled) {
          error = cause instanceof Error ? cause.message : String(cause);
          notifyFinished();
        }
      }
    })();
    return () => {
      cancelled = true;
      if (pollTimer !== undefined) window.clearTimeout(pollTimer);
    };
  });

  let layersPercent = $derived(
    status && status.layers_total > 0
      ? Math.max(0, Math.min(100, (status.layers_done / status.layers_total) * 100))
      : 0,
  );
  let bytesPercent = $derived(
    status && status.bytes_total > 0
      ? Math.max(0, Math.min(100, (status.bytes_done / status.bytes_total) * 100))
      : 0,
  );
  let running = $derived(status?.status === 'running' || status?.status === 'idle' || !status);
  let failed = $derived(status?.failed ?? 0);
  let title = $derived(
    status?.status === 'done'
      ? 'Обновление завершено'
      : status?.status === 'error'
        ? 'Обновление завершено с ошибками'
        : 'Обновление всех плагинов',
  );
</script>

<svelte:window
  onkeydown={(event) => {
    if (event.key === 'Escape') onClose();
  }}
/>

<div
  class="modal-backdrop"
  role="presentation"
  tabindex="-1"
  onclick={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}
>
  <div
    class="modal update-all-modal"
    role="dialog"
    aria-modal="true"
    aria-label="Обновление всех плагинов"
    tabindex="-1"
    onclick={(event) => event.stopPropagation()}
    onkeydown={(event) => event.stopPropagation()}
  >
    <div class="update-all-head">
      <div>
        <h2 class="modal-title">{title}</h2>
        <p class="muted update-all-subtitle">
          {#if status}
            {status.completed} из {status.total} обновлено
            {#if failed > 0} · ошибок: {failed}{/if}
            {#if status.active_plugins.length > 0}
              · сейчас: {status.active_plugins.join(', ')}
            {/if}
          {:else}
            Подготовка…
          {/if}
        </p>
      </div>
      <button type="button" class="btn" onclick={onClose}>Закрыть</button>
    </div>

    {#if error}
      <div class="banner error" role="alert" style="margin: 12px 0 0;">{error}</div>
    {/if}
    {#if status?.message && !running}
      <div class="notice {status.status === 'error' ? 'error' : ''}" style="margin-top: 10px;">
        {status.message}
      </div>
    {/if}

    <div class="update-all-grid">
      <section class="update-half">
        <span class="stat-label">Слои образа</span>
        <strong class="update-half-value">
          {status?.layers_total ?? 0} / {status?.layers_left ?? 0}
        </strong>
        <div class="update-half-caption">
          всего слоёв / осталось собрать
          {#if status}
            · готово {status.layers_done}
          {/if}
        </div>
        <div class="meter" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={layersPercent}>
          <div class="meter-fill layers" style={`width: ${layersPercent}%`}></div>
        </div>
        <div class="update-half-hint">
          {#if status && status.layers_total === 0}
            Манифест не содержит оценки слоёв
          {:else}
            {layersPercent.toFixed(0)}% готово
          {/if}
        </div>
      </section>

      <section class="update-half">
        <span class="stat-label">Сеть и сборка</span>
        <strong class="update-half-value update-network-line">
          {formatBytes(status?.bytes_total ?? 0)} / {formatBytes(status?.bytes_left ?? 0)}
          <span class="update-speed">| {(status?.speed_mbps ?? 0).toFixed(2)} МБ/с</span>
        </strong>
        <div class="update-half-caption">
          всего скачать / осталось
          {#if status && status.bytes_done > 0}
            · загружено {formatBytes(status.bytes_done)}
          {/if}
        </div>
        <div class="meter" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={bytesPercent}>
          <div class="meter-fill network" style={`width: ${bytesPercent}%`}></div>
        </div>
        <div class="update-half-hint">
          {#if status && status.bytes_total === 0}
            Манифест не содержит оценки трафика
          {:else}
            Осталось примерно: {formatDuration(status?.eta_seconds ?? null)}
          {/if}
        </div>
      </section>
    </div>

    {#if status && status.failed_plugins.length > 0}
      <div class="update-all-failures">
        <span class="stat-label">Не удалось обновить</span>
        <div class="plugin-update-list">
          {#each status.failed_plugins as name (name)}
            <span class="tag missing">{name}</span>
          {/each}
        </div>
      </div>
    {/if}
  </div>
</div>
