<script lang="ts">
  import type { UpdateStatus, UpdatesOverview } from '../lib/api';

  interface Props {
    overview: UpdatesOverview | null;
    busy: string | null;
    onToggleCore: (value: boolean) => void;
    onTogglePlugins: (value: boolean) => void;
    onToggleNightly: (value: boolean) => void;
    onCheckCore: () => void;
    onUpdateCore: () => void;
    onResetCore: () => void;
    onCheckPlugins: () => void;
  }

  let {
    overview,
    busy,
    onToggleCore,
    onTogglePlugins,
    onToggleNightly,
    onCheckCore,
    onUpdateCore,
    onResetCore,
    onCheckPlugins,
  }: Props = $props();

  let core = $derived(overview?.core ?? null);
  let settings = $derived(overview?.settings ?? null);
  let pluginEntries = $derived(Object.entries(overview?.plugins ?? {}));
  let availableCount = $derived(
    pluginEntries.filter(([, status]) => status.status === 'available').length,
  );
  let lastPluginCheck = $derived.by(() => {
    const values = pluginEntries
      .map(([, status]) => status.last_checked)
      .filter((value): value is string => Boolean(value));
    if (values.length === 0) return null;
    return values.sort().at(-1) ?? null;
  });

  function formatDate(value: string | null | undefined): string {
    if (!value) return 'ещё не проверялось';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString('ru-RU');
  }

  function statusLabel(status: UpdateStatus | null): string {
    if (!status) return 'нет данных';
    const labels: Record<string, string> = {
      idle: 'ожидание',
      checking: 'проверка…',
      available: 'доступно обновление',
      up_to_date: 'обновлений нет',
      updating: 'обновление…',
      updated: 'обновлено',
      conflict: 'конфликт',
      error: 'ошибка',
      unavailable: 'источник не найден',
    };
    return labels[status.status] ?? status.status;
  }
</script>

<section class="overview settings-panel">
  <div class="settings-intro">
    <h2>Настройки</h2>
    <p class="muted">
      Автоматическое обновление проверяет новые версии каждую ночь в случайное время с 03:00 до
      04:00, чтобы не нагружать GitHub.
    </p>
  </div>

  <section class="card">
    <h3 class="section-title">Канал обновлений</h3>
    <div class="channel-row">
      <label class="checkbox-row setting-toggle">
        <input
          type="checkbox"
          checked={settings?.nightly_release ?? false}
          disabled={!settings || busy !== null}
          onchange={(event) => onToggleNightly(event.currentTarget.checked)}
        />
        <span>Использовать nightly-релиз</span>
      </label>
      <button
        type="button"
        class="btn primary"
        disabled={busy !== null || !overview}
        onclick={onUpdateCore}
      >
        {busy === 'core-update' ? 'Обновление…' : 'Обновить и перезапустить'}
      </button>
    </div>
    <p class="muted setting-description">
      Ядро и плагины стандартной библиотеки будут обновляться из ветки nightly вместо стабильной
      main. Кнопка «Обновить и перезапустить» сразу применяет переключение: переводит ядро на
      выбранную ветку, пересобирает и перезапускает его.
    </p>
  </section>

  <section class="card">
    <h3 class="section-title">Автообновление ядра</h3>
    <label class="checkbox-row setting-toggle">
      <input
        type="checkbox"
        checked={settings?.core_auto_update ?? true}
        disabled={!settings || busy !== null}
        onchange={(event) => onToggleCore(event.currentTarget.checked)}
      />
      <span>Автоматически проверять и обновлять ядро</span>
    </label>
    <p class="muted setting-description">
      Если в выбранной ветке появились изменения, ядро автоматически подтянет их, пересоберёт и
      перезапустит себя. При конфликте локальных изменений обновление будет отложено до вашего
      решения.
    </p>
    <div class="update-state">
      <div class="kv-row">
        <span class="muted">Статус:</span>
        <span class="tag {core?.status === 'error' || core?.conflict ? 'missing' : ''}">
          {statusLabel(core)}
        </span>
      </div>
      {#if core?.current || core?.latest}
        <div class="kv-row">
          <span class="muted">Версия:</span>
          <span class="tag">{core.current ?? '—'}</span>
          <span class="muted">→</span>
          <span class="tag">{core.latest ?? '—'}</span>
        </div>
      {/if}
      <div class="kv-row">
        <span class="muted">Последняя проверка:</span>
        <span>{formatDate(core?.last_checked)}</span>
      </div>
      {#if core?.message}
        <p class="notice {core.conflict || core.status === 'error' ? 'error' : ''}">
          {core.message}
        </p>
      {/if}
      {#if core?.conflict_detail}
        <pre class="conflict-detail">{core.conflict_detail}</pre>
      {/if}
    </div>
    <div class="actions">
      <button
        type="button"
        class="btn"
        disabled={busy !== null || !overview}
        onclick={onCheckCore}
      >
        {busy === 'core-check' ? 'Проверка…' : 'Проверить обновления'}
      </button>
      {#if core?.status === 'available'}
        <button
          type="button"
          class="btn primary"
          disabled={busy !== null}
          onclick={onUpdateCore}
        >
          {busy === 'core-update' ? 'Обновление…' : 'Обновить ядро сейчас'}
        </button>
      {/if}
      {#if core?.conflict}
        <button type="button" class="btn danger" disabled={busy !== null} onclick={onResetCore}>
          {busy === 'core-reset' ? 'Сброс изменений…' : 'Сбросить изменения'}
        </button>
      {/if}
    </div>
  </section>

  <section class="card">
    <h3 class="section-title">Автообновление плагинов</h3>
    <label class="checkbox-row setting-toggle">
      <input
        type="checkbox"
        checked={settings?.plugins_auto_update ?? true}
        disabled={!settings || busy !== null}
        onchange={(event) => onTogglePlugins(event.currentTarget.checked)}
      />
      <span>Автоматически проверять и обновлять плагины</span>
    </label>
    <p class="muted setting-description">
      Каждую ночь проверяются обновления всех установленных плагинов. Плагины из стандартной
      библиотеки обновляются из общего репозитория, поэтому для них используется отдельная
      обработка. После обновления плагин пересобирается и перезапускается.
    </p>
    <div class="update-state">
      <div class="kv-row">
        <span class="muted">Доступно обновлений:</span>
        <span class="tag {availableCount > 0 ? 'warn' : ''}">{availableCount}</span>
      </div>
      <div class="kv-row">
        <span class="muted">Последняя проверка:</span>
        <span>{formatDate(lastPluginCheck)}</span>
      </div>
      {#if pluginEntries.length > 0}
        <div class="plugin-update-list">
          {#each pluginEntries as [name, status] (name)}
            <div class="kv-row">
              <span class="muted">{name}:</span>
              <span
                class="tag {status.conflict || status.status === 'error' ? 'missing' : ''}"
              >
                {statusLabel(status)}
              </span>
              {#if status.message}
                <small class="muted">{status.message}</small>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>
    <div class="actions">
      <button
        type="button"
        class="btn"
        disabled={busy !== null || !overview}
        onclick={onCheckPlugins}
      >
        {busy === 'plugins-check' ? 'Проверка…' : 'Проверить обновления плагинов'}
      </button>
    </div>
  </section>
</section>
