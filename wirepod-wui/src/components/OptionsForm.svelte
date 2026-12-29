<script lang="ts">
  import { onMount } from 'svelte';
  import SearchableSelect from './SearchableSelect.svelte';
  import { api, type ChoiceOption, type OptionField, type OptionResolution } from '../lib/api';

  interface Props {
    name: string;
    schema: OptionField[];
    onSaved?: () => void | Promise<void>;
  }

  let { name, schema, onSaved }: Props = $props();

  let values = $state<Record<string, unknown>>({});
  let fields = $state<Record<string, OptionResolution>>({});
  let loading = $state(true);
  let saving = $state(false);
  let resolving = $state(false);
  let status = $state<{ kind: 'ok' | 'error'; message: string } | null>(null);

  let visibleFields = $derived(schema.filter((field) => fields[field.key]?.visible !== false));

  function collectPayload(source: Record<string, unknown> = values): Record<string, unknown> {
    const payload: Record<string, unknown> = {};
    for (const field of schema) {
      const value = source[field.key];
      if (value !== null && value !== undefined) {
        payload[field.key] = value;
      }
    }
    return payload;
  }

  function choicesFor(field: OptionField): ChoiceOption[] {
    if (field.choices_source) {
      return fields[field.key]?.choices ?? [];
    }
    return field.choices.map((choice) => ({ value: choice, label: choice }));
  }

  function normalizeDynamicValues(
    current: Record<string, unknown>,
    resolutions: Record<string, OptionResolution>,
  ): { next: Record<string, unknown>; changed: boolean } {
    const next = { ...current };
    let changed = false;
    for (const field of schema) {
      if (field.type !== 'select' || !field.choices_source) {
        continue;
      }
      const choices = resolutions[field.key]?.choices ?? [];
      const value = next[field.key];
      if (choices.length === 0) {
        if (value !== '') {
          next[field.key] = '';
          changed = true;
        }
      } else if (!choices.some((option) => option.value === String(value ?? ''))) {
        next[field.key] = choices[0].value;
        changed = true;
      }
    }
    return { next, changed };
  }

  async function refreshResolutions(current: Record<string, unknown>) {
    resolving = true;
    try {
      const resolved = await api.resolveOptions(name, current);
      const normalized = normalizeDynamicValues(current, resolved.fields);
      if (normalized.changed) {
        const followUp = await api.resolveOptions(name, normalized.next);
        fields = followUp.fields;
        values = normalized.next;
      } else {
        fields = resolved.fields;
        values = current;
      }
    } catch (cause) {
      status = {
        kind: 'error',
        message: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      resolving = false;
    }
  }

  async function load() {
    try {
      const response = await api.getOptions(name);
      const resolved = await api.resolveOptions(name, response.values);
      const normalized = normalizeDynamicValues(response.values, resolved.fields);
      if (normalized.changed) {
        const followUp = await api.resolveOptions(name, normalized.next);
        fields = followUp.fields;
        values = normalized.next;
      } else {
        fields = resolved.fields;
        values = response.values;
      }
    } catch (cause) {
      status = {
        kind: 'error',
        message: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      loading = false;
    }
  }

  async function save() {
    saving = true;
    status = null;
    try {
      await api.saveOptions(name, collectPayload());
      const resolved = await api.resolveOptions(name, collectPayload());
      fields = resolved.fields;
      status = { kind: 'ok', message: 'Настройки сохранены' };
      if (onSaved) {
        await onSaved();
      }
    } catch (cause) {
      status = {
        kind: 'error',
        message: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      saving = false;
    }
  }

  function applyValue(key: string, value: unknown) {
    const next = { ...values, [key]: value };
    for (const field of schema) {
      if (field.key !== key && field.visible_if?.option === key) {
        next[field.key] = field.default ?? '';
      }
    }
    values = next;
    void refreshResolutions(next);
  }

  function onTextChange(event: Event, key: string) {
    applyValue(key, (event.currentTarget as HTMLInputElement).value);
  }

  function onNumberChange(event: Event, key: string) {
    const raw = (event.currentTarget as HTMLInputElement).value;
    applyValue(key, raw === '' ? null : Number(raw));
  }

  function onCheckboxChange(event: Event, key: string) {
    applyValue(key, (event.currentTarget as HTMLInputElement).checked);
  }

  onMount(load);
</script>

{#if schema.length > 0}
  <section class="card">
    <h3 class="section-title">Настройки</h3>
    {#if loading}
      <p class="muted">Загрузка настроек…</p>
    {:else}
      <div class="fields">
        {#each visibleFields as field (field.key)}
          <div class="field">
            {#if field.type === 'boolean'}
              <label class="checkbox-row">
                <input
                  type="checkbox"
                  checked={Boolean(values[field.key])}
                  onchange={(event) => onCheckboxChange(event, field.key)}
                />
                {field.label}
              </label>
            {:else}
              <label for={`${name}-${field.key}`}>{field.label}</label>
              {#if field.type === 'select'}
                {#if field.searchable}
                  <SearchableSelect
                    id={`${name}-${field.key}`}
                    options={choicesFor(field)}
                    value={String(values[field.key] ?? '')}
                    onchange={(value) => applyValue(field.key, value)}
                  />
                {:else}
                  <select
                    id={`${name}-${field.key}`}
                    value={String(values[field.key] ?? '')}
                    onchange={(event) => applyValue(field.key, event.currentTarget.value)}
                  >
                    <option value="">— выберите —</option>
                    {#each choicesFor(field) as choice (choice.value)}
                      <option value={choice.value}>{choice.label}</option>
                    {/each}
                  </select>
                {/if}
                {#if fields[field.key]?.error}
                  <small class="field-error">{fields[field.key]?.error}</small>
                {/if}
              {:else if field.type === 'number'}
                <input
                  id={`${name}-${field.key}`}
                  type="number"
                  value={values[field.key] === null || values[field.key] === undefined
                    ? ''
                    : String(values[field.key])}
                  onchange={(event) => onNumberChange(event, field.key)}
                />
              {:else}
                <input
                  id={`${name}-${field.key}`}
                  type={field.secret ? 'password' : 'text'}
                  value={String(values[field.key] ?? '')}
                  onchange={(event) => onTextChange(event, field.key)}
                />
              {/if}
            {/if}
            {#if field.description}
              <small>{field.description}</small>
            {/if}
          </div>
        {/each}
      </div>

      <div class="form-footer">
        <button type="button" class="btn primary" disabled={saving || resolving} onclick={save}>
          {saving ? 'Сохранение…' : 'Сохранить'}
        </button>
        {#if status}
          <span class="notice {status.kind === 'error' ? 'error' : ''}">{status.message}</span>
        {/if}
      </div>
    {/if}
  </section>
{/if}
