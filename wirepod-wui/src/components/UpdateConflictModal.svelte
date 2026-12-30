<script lang="ts">
  import type { ConflictAction, ConflictInfo } from '../lib/api';

  interface Props {
    conflicts: ConflictInfo[];
    busy: boolean;
    onSubmit: (actions: ConflictAction[]) => void | Promise<void>;
    onDefer: () => void;
  }

  let { conflicts, busy, onSubmit, onDefer }: Props = $props();

  let choices = $state<Record<string, 'reset' | 'manual'>>({});

  function conflictKey(conflict: ConflictInfo): string {
    return `${conflict.kind}:${conflict.target}`;
  }

  $effect(() => {
    for (const conflict of conflicts) {
      const key = conflictKey(conflict);
      if (!(key in choices)) {
        choices[key] = 'reset';
      }
    }
  });

  async function apply() {
    const actions: ConflictAction[] = conflicts.map((conflict) => ({
      kind: conflict.kind,
      target: conflict.target,
      action: choices[conflictKey(conflict)] ?? 'reset',
    }));
    await onSubmit(actions);
  }

  let resetCount = $derived(
    conflicts.filter((conflict) => (choices[conflictKey(conflict)] ?? 'reset') === 'reset')
      .length,
  );
  let manualCount = $derived(conflicts.length - resetCount);
</script>

<div
  class="modal-backdrop"
  role="presentation"
  tabindex="-1"
  onkeydown={(event) => {
    if (event.key === 'Escape' && !busy) onDefer();
  }}
>
  <div
    class="modal conflicts-modal"
    role="dialog"
    aria-modal="true"
    aria-label="Конфликты при обновлении"
    tabindex="-1"
    onclick={(event) => event.stopPropagation()}
    onkeydown={(event) => event.stopPropagation()}
  >
    <div class="conflicts-head">
      <div>
        <h2 class="modal-title">Конфликты при обновлении ({conflicts.length})</h2>
        <p class="muted conflicts-subtitle">
          Выберите действие для каждого конфликта. Выбранные «Сбросить» встанут в фоновую
          очередь сборки и применятся без ожидания.
        </p>
      </div>
      <button type="button" class="btn" disabled={busy} onclick={onDefer}>Позже</button>
    </div>

    <div class="conflict-list">
      {#each conflicts as conflict (conflictKey(conflict))}
        <div class="conflict-row">
          <div class="conflict-row-main">
            <div class="conflict-row-title">
              <strong>
                {conflict.kind === 'core' ? 'Ядро' : `Плагин ${conflict.target}`}
              </strong>
              <span class="tag missing">{conflict.kind === 'core' ? 'core' : 'plugin'}</span>
            </div>
            <p class="conflict-row-message">{conflict.message}</p>
            {#if conflict.detail}
              <details class="conflict-row-details">
                <summary>Подробности</summary>
                <pre class="conflict-detail">{conflict.detail}</pre>
              </details>
            {/if}
          </div>
          <label class="conflict-choice">
            <span>Действие</span>
            <select bind:value={choices[conflictKey(conflict)]} disabled={busy}>
              <option value="reset">Сбросить изменения</option>
              <option value="manual">Решить вручную</option>
            </select>
          </label>
        </div>
      {/each}
    </div>

    <p class="muted conflicts-summary">
      Будет поставлено в очередь: <strong>{resetCount}</strong>
      {#if manualCount > 0}
        · вручную: <strong>{manualCount}</strong>
      {/if}
    </p>

    <div class="modal-actions">
      <button type="button" class="btn" disabled={busy} onclick={onDefer}>Позже</button>
      <button type="button" class="btn primary" disabled={busy} onclick={apply}>
        {busy ? 'Ставлю в очередь…' : 'Применить и поставить в очередь'}
      </button>
    </div>
  </div>
</div>
