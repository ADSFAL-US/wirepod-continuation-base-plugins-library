<script lang="ts">
  import type { ChoiceOption } from '../lib/api';

  interface Props {
    id: string;
    options: ChoiceOption[];
    value: string;
    placeholder?: string;
    onchange: (value: string) => void;
  }

  let { id, options, value, placeholder = 'Начните вводить…', onchange }: Props = $props();

  let open = $state(false);
  let query = $state('');

  let selected = $derived(options.find((option) => option.value === value) ?? null);
  let filtered = $derived.by(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) {
      return options;
    }
    return options.filter(
      (option) =>
        option.label.toLowerCase().includes(needle) || option.value.toLowerCase().includes(needle),
    );
  });

  function openList() {
    open = true;
    query = '';
  }

  function onInput(event: Event) {
    open = true;
    query = (event.currentTarget as HTMLInputElement).value;
  }

  function choose(option: ChoiceOption) {
    query = '';
    open = false;
    onchange(option.value);
  }

  function closeSoon() {
    window.setTimeout(() => (open = false), 140);
  }
</script>

<div class="searchable-select">
  <input
    {id}
    type="text"
    autocomplete="off"
    value={open ? query : (selected?.label ?? '')}
    {placeholder}
    onfocus={openList}
    oninput={onInput}
    onblur={closeSoon}
    onkeydown={(event) => {
      if (event.key === 'Escape') {
        open = false;
      }
    }}
  />
  {#if open}
    <ul class="searchable-options" role="listbox">
      {#each filtered as option (option.value)}
        <li>
          <button
            type="button"
            class="searchable-option {option.value === value ? 'active' : ''}"
            onmousedown={(event) => {
              event.preventDefault();
              choose(option);
            }}
          >
            {option.label}
          </button>
        </li>
      {:else}
        <li class="searchable-empty">Ничего не найдено</li>
      {/each}
    </ul>
  {/if}
</div>
