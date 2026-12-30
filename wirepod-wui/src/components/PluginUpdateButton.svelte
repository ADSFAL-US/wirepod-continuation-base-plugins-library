<script lang="ts">
  import type { UpdateStatus } from '../lib/api';

  interface Props {
    status?: UpdateStatus | null;
    loading?: boolean;
    onUpdate?: () => void;
    onCheck?: () => void;
  }

  let { status = null, loading = false, onUpdate, onCheck }: Props = $props();

  let statusValue = $derived(status?.status ?? 'idle');
  let isLoading = $derived(
    loading || statusValue === 'checking' || statusValue === 'updating',
  );
  let isAvailable = $derived(statusValue === 'available' || statusValue === 'conflict');
  let isError = $derived(statusValue === 'error' || statusValue === 'unavailable');
  let isUpToDate = $derived(statusValue === 'up_to_date' || statusValue === 'updated');
  let disabled = $derived(isLoading || isUpToDate);
  let mode = $derived(
    isLoading ? 'loading' : isAvailable ? 'available' : 'current',
  );

  let title = $derived(
    isLoading
      ? statusValue === 'updating'
        ? 'Установка обновления…'
        : 'Проверка обновлений…'
      : isAvailable
        ? statusValue === 'conflict'
          ? 'Конфликт обновлений — нажмите, чтобы повторить'
          : 'Доступно обновление — нажмите, чтобы установить'
        : isError
          ? status?.message || 'Ошибка обновления — нажмите, чтобы повторить'
          : isUpToDate
            ? 'Обновлений нет'
            : 'Проверить обновления',
  );

  let stateClass = $derived(
    statusValue === 'conflict' ? 'conflict' : isError ? 'error' : '',
  );

  function handleClick(event: MouseEvent) {
    event.stopPropagation();
    if (disabled) return;
    if (isAvailable || isError) {
      onUpdate?.();
    } else {
      onCheck?.();
    }
  }
</script>

<button
  type="button"
  class="update-btn {mode} {stateClass}"
  title={title}
  aria-label={title}
  {disabled}
  onclick={handleClick}
>
  {#if mode === 'loading'}
    <svg class="update-icon spin" viewBox="0 0 24 24" aria-hidden="true">
      <circle
        cx="12"
        cy="12"
        r="8"
        fill="none"
        stroke="currentColor"
        stroke-width="2.4"
        stroke-linecap="round"
        stroke-dasharray="34 18"
      />
    </svg>
  {:else if mode === 'available'}
    <svg
      class="update-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2.2"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3v11" />
      <path d="M8.5 6.5L12 3l3.5 3.5" />
      <path d="M6.5 15h11" />
      <path d="M5.5 18h13" />
      <path d="M4.5 21h15" />
    </svg>
  {:else}
    <svg
      class="update-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2.4"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      <path d="M4.5 12.5l5 5L19.5 7" />
    </svg>
  {/if}
</button>
