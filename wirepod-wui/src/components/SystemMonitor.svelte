<script lang="ts">
  import type { DiskMetrics, SystemMetrics } from '../lib/api';

  interface Props {
    metrics: SystemMetrics | null;
  }

  let { metrics }: Props = $props();

  const MIB = 1024 * 1024;
  const GIB = 1024 * MIB;

  function formatBytes(bytes: number): string {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 МБ';
    if (bytes >= GIB) return `${(bytes / GIB).toFixed(1)} ГБ`;
    return `${Math.round(bytes / MIB)} МБ`;
  }

  function clampPercent(value: number | undefined): number {
    if (!Number.isFinite(value ?? 0)) return 0;
    return Math.max(0, Math.min(100, value ?? 0));
  }

  function diskPercent(disk: DiskMetrics): number {
    if (disk.total_bytes > 0) return clampPercent((disk.used_bytes / disk.total_bytes) * 100);
    return clampPercent(disk.percent);
  }

  let cpuPercent = $derived(clampPercent(metrics?.cpu.percent));
  let memoryTotal = $derived(metrics?.memory.total_bytes ?? 0);
  let memoryPercent = $derived(clampPercent(metrics?.memory.percent));
  let otherPercent = $derived(
    memoryTotal > 0
      ? clampPercent(((metrics?.memory.other_bytes ?? 0) / memoryTotal) * 100)
      : 0,
  );
  let wirepodPercent = $derived(
    memoryTotal > 0
      ? clampPercent(((metrics?.memory.wirepod_bytes ?? 0) / memoryTotal) * 100)
      : 0,
  );
  let peakPercent = $derived(
    memoryTotal > 0
      ? clampPercent(((metrics?.memory.predicted_peak_bytes ?? 0) / memoryTotal) * 100)
      : clampPercent(metrics?.memory.predicted_peak_percent),
  );
  let peakExtraPercent = $derived(
    Math.max(0, peakPercent - Math.min(100, otherPercent + wirepodPercent)),
  );
  let peakExtraBytes = $derived(
    Math.max(0, (metrics?.memory.predicted_peak_bytes ?? 0) - (metrics?.memory.used_bytes ?? 0)),
  );
  let pluginEstimate = $derived(metrics?.memory.plugin_estimated_bytes ?? 0);
  let swapPercent = $derived(clampPercent(metrics?.memory.swap_percent));
  let disks = $derived<DiskMetrics[]>(
    metrics?.disks && metrics.disks.length > 0
      ? metrics.disks
      : metrics?.disk
        ? [metrics.disk]
        : [],
  );
  let buildNote = $derived(
    metrics
      ? `${metrics.active_builds} собирается${metrics.queued_builds > 0 ? ` · ${metrics.queued_builds} в очереди` : ''}`
      : '',
  );
</script>

<section class="resource-monitor" aria-label="Загрузка ресурсов сервера">
  <article class="resource-card">
    <div class="resource-head">
      <span class="stat-label">Процессор</span>
      <strong>{metrics ? `${cpuPercent.toFixed(1)}%` : '—'}</strong>
    </div>
    <div
      class="meter"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={cpuPercent}
    >
      <div class="meter-fill cpu" style={`width: ${cpuPercent}%`}></div>
    </div>
    <div class="resource-meta">
      <span>{metrics ? `${metrics.cpu.cores} ядер` : 'нет данных'}</span>
      <span>{metrics?.active_builds ? 'идёт сборка' : 'нагрузка'}</span>
    </div>
  </article>

  <article class="resource-card">
    <div class="resource-head">
      <span class="stat-label">Оперативная память</span>
      <strong>{metrics ? `${memoryPercent.toFixed(1)}%` : '—'}</strong>
    </div>
    <div
      class="meter segmented"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={memoryPercent}
      title={metrics
        ? `Прочее: ${formatBytes(metrics.memory.other_bytes)} · wirepod: ${formatBytes(metrics.memory.wirepod_bytes)} · потенциал плагинов: ${formatBytes(metrics.memory.predicted_peak_bytes)}`
        : undefined}
    >
      <div class="meter-segment other" style={`width: ${otherPercent}%`}></div>
      <div class="meter-segment wirepod" style={`width: ${wirepodPercent}%`}></div>
      <div class="meter-segment peak" style={`width: ${peakExtraPercent}%`}></div>
    </div>
    <div class="memory-legend">
      <span class="legend-item">
        <span class="legend-dot other"></span>
        прочее {metrics ? formatBytes(metrics.memory.other_bytes) : '—'}
      </span>
      <span class="legend-item">
        <span class="legend-dot wirepod"></span>
        wirepod {metrics ? formatBytes(metrics.memory.wirepod_bytes) : '—'}
      </span>
      <span class="legend-item">
        <span class="legend-dot peak"></span>
        потенциал
        {metrics ? formatBytes(metrics.memory.predicted_peak_bytes) : '—'}
        {#if peakExtraBytes > 0}
          <em>+{formatBytes(peakExtraBytes)}</em>
        {/if}
      </span>
    </div>
    <div class="resource-meta">
      <span>
        {metrics
          ? `${formatBytes(metrics.memory.used_bytes)} / ${formatBytes(metrics.memory.total_bytes)}`
          : 'нет данных'}
      </span>
      {#if metrics && pluginEstimate > 0}
        <span class="peak-note">плагины по манифестам: {formatBytes(pluginEstimate)}</span>
      {:else if metrics && metrics.active_builds > 0}
        <span class="peak-note">сборки: {formatBytes(metrics.reserved_build_memory_bytes)}</span>
      {:else}
        <span>{buildNote}</span>
      {/if}
    </div>
    <div class="swap-row">
      <div class="resource-meta">
        <span>Swap</span>
        <span>
          {#if metrics && metrics.memory.swap_total_bytes > 0}
            {formatBytes(metrics.memory.swap_used_bytes)} / {formatBytes(metrics.memory.swap_total_bytes)}
          {:else}
            не настроен
          {/if}
        </span>
      </div>
      <div class="meter small" aria-hidden="true">
        <div class="meter-fill swap" style={`width: ${swapPercent}%`}></div>
      </div>
    </div>
  </article>

  <article class="resource-card disks-card">
    <div class="resource-head">
      <span class="stat-label">Диски</span>
      <strong>{metrics ? `${disks.length}` : '—'}</strong>
    </div>
    {#if !metrics}
      <p class="muted resource-empty">нет данных</p>
    {:else if disks.length === 0}
      <p class="muted resource-empty">разделы не найдены</p>
    {:else}
      <div class="disk-list">
        {#each disks as disk (disk.mountpoint || `${disk.device}:${disk.total_bytes}`)}
          <div class="disk-row">
            <div class="resource-meta">
              <span class="disk-name" title={disk.device || disk.mountpoint || ''}>
                {disk.mountpoint || '/'}
                {#if disk.fstype}<small>{disk.fstype}</small>{/if}
              </span>
              <span>{diskPercent(disk).toFixed(1)}%</span>
            </div>
            <div class="meter small" aria-hidden="true">
              <div class="meter-fill disk" style={`width: ${diskPercent(disk)}%`}></div>
            </div>
            <div class="resource-meta">
              <span>{formatBytes(disk.used_bytes)} / {formatBytes(disk.total_bytes)}</span>
              <span>свободно {formatBytes(disk.free_bytes)}</span>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </article>
</section>
