<script lang="ts">
  import type { ConflictInfo } from '../lib/api';

  interface Props {
    conflict: ConflictInfo;
    busy: boolean;
    onManual: () => void;
    onReset: () => void;
  }

  let { conflict, busy, onManual, onReset }: Props = $props();
</script>

<div
  class="modal-backdrop"
  role="presentation"
  tabindex="-1"
  onkeydown={(event) => {
    if (event.key === 'Escape') onManual();
  }}
>
  <div
    class="modal"
    role="dialog"
    aria-modal="true"
    aria-label="Конфликт при обновлении"
    tabindex="-1"
    onkeydown={(event) => event.stopPropagation()}
  >
    <h2 class="modal-title">Конфликт при обновлении</h2>
    <p class="conflict-target">
      {conflict.kind === 'core' ? 'Ядро' : `Плагин ${conflict.target}`}
    </p>
    <p>{conflict.message}</p>
    {#if conflict.detail}
      <pre class="conflict-detail">{conflict.detail}</pre>
    {/if}
    <p class="muted">
      Автоматическое обновление не применено. Вы можете решить конфликт вручную (например, через
      SSH и git), либо сбросить локальные изменения и применить обновление заново.
    </p>
    {#if conflict.kind === 'core' && busy}
      <p class="muted">Ядро пересобирается и перезапускается — панель может быть недоступна несколько секунд…</p>
    {/if}
    <div class="modal-actions">
      <button type="button" class="btn" disabled={busy} onclick={onManual}>
        Решить вручную
      </button>
      <button type="button" class="btn danger" disabled={busy} onclick={onReset}>
        {busy ? 'Сброс изменений…' : 'Сбросить изменения'}
      </button>
    </div>
  </div>
</div>
