<script lang="ts">
  import type { SystemMetrics } from '../lib/api';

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

  let cpuPercent = $derived(clampPercent(metrics?.cpu.percent));
  let memoryPercent = $derived(clampPercent(metrics?.memory.percent));
  let memoryPeakPercent = $derived(
    Math.max(memoryPercent, clampPercent(metrics?.memory.predicted_peak_percent)),
  );
  let diskPercent = $derived(clampPercent(metrics?.disk.percent));
  let memoryPeakDelta = $derived(
    Math.max(0, (metrics?.memory.predicted_peak_bytes ?? 0) - (metrics?.memory.used_bytes ?? 0)),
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
    <div class="meter" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={cpuPercent}>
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
    <div class="meter memory" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={memoryPercent}>
      {#if metrics && memoryPeakPercent > memoryPercent}
        <div
          class="meter-peak"
          style={`width: ${memoryPeakPercent}%`}
          title={`Предполагаемый пик: ${formatBytes(metrics.memory.predicted_peak_bytes)}`}
        ></div>
      {/if}
      <div class="meter-fill memory" style={`width: ${memoryPercent}%`}></div>
    </div>
    <div class="resource-meta">
      <span>
        {metrics
          ? `${formatBytes(metrics.memory.used_bytes)} / ${formatBytes(metrics.memory.total_bytes)}`
          : 'нет данных'}
      </span>
      {#if metrics && memoryPeakDelta > 0}
        <span class="peak-note">пик +{formatBytes(memoryPeakDelta)}</span>
      {:else if metrics && metrics.active_builds > 0}
        <span class="peak-note">зарезервировано {formatBytes(metrics.reserved_build_memory_bytes)}</span>
      {:else}
        <span>{buildNote}</span>
      {/if}
    </div>
  </article>

  <article class="resource-card">
    <div class="resource-head">
      <span class="stat-label">Диск</span>
      <strong>{metrics ? `${diskPercent.toFixed(1)}%` : '—'}</strong>
    </div>
    <div class="meter" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={diskPercent}>
      <div class="meter-fill disk" style={`width: ${diskPercent}%`}></div>
    </div>
    <div class="resource-meta">
      <span>
        {metrics
          ? `${formatBytes(metrics.disk.used_bytes)} / ${formatBytes(metrics.disk.total_bytes)}`
          : 'нет данных'}
      </span>
      <span>{metrics ? `свободно ${formatBytes(metrics.disk.free_bytes)}` : ''}</span>
    </div>
  </article>
</section>
