<script lang="ts">
  interface Props {
    onDone: () => void;
  }

  let { onDone }: Props = $props();

  type GuideStep = {
    title: string;
    animation: 'recovery' | 'firmware' | 'lift' | 'wheel' | 'confirm';
    lines: string[];
    link?: { href: string; label: string };
  };

  const steps: GuideStep[] = [
    {
      title: 'Шаг 1. Режим восстановления',
      animation: 'recovery',
      lines: [
        'Поставьте Vector на зарядный док.',
        'Зажмите кнопку на спине и держите ~15 секунд: робот выключится, затем загорятся индикаторы — продолжайте держать.',
        'Дождитесь экрана anki.com/v или ddl.io/v. Это recovery-режим, пользовательские данные не стираются.',
      ],
    },
    {
      title: 'Шаг 2. Прошивка escape-pod (откат)',
      animation: 'firmware',
      lines: [
        'Откройте Chrome (с поддержкой Web Bluetooth) на устройстве с Bluetooth.',
        'Перейдите на wp.pvic.xyz и следуйте инструкциям: подключитесь к роботу и установите прошивку с суффиксом ep.',
        'Обычная стоковая прошивка (v1.8/v2.0) не подойдёт — нужна именно ep-версия. Дождитесь обновления и перезагрузки.',
      ],
      link: { href: 'https://wp.pvic.xyz/', label: 'Открыть wp.pvic.xyz' },
    },
    {
      title: 'Шаг 3. Сброс user data: начало',
      animation: 'lift',
      lines: [
        'Поставьте Vector на зарядный док.',
        'Дважды нажмите кнопку на спине.',
        'Поднимите ковш вверх, затем опустите вниз.',
      ],
    },
    {
      title: 'Шаг 4. Сброс user data: выбор RESET',
      animation: 'wheel',
      lines: [
        'Снимите Vector с дока.',
        'Прокручивайте одно из колёс, пока курсор на экране не остановится на RESET / CLEAR USER DATA.',
        'Поднимите ковш вверх и опустите вниз, чтобы выбрать пункт.',
      ],
    },
    {
      title: 'Шаг 5. Сброс user data: подтверждение',
      animation: 'confirm',
      lines: [
        'Прокрутите колесо до пункта CONFIRM.',
        'Поднимите ковш вверх и опустите вниз ещё раз.',
        'Робот сбросит пользовательские данные и перезагрузится — после этого переходим к подключению по BLE.',
      ],
    },
  ];

  let started = $state(false);
  let stepIndex = $state(0);

  let step = $derived(steps[stepIndex]);
  let isLast = $derived(stepIndex === steps.length - 1);

  function next() {
    if (isLast) {
      onDone();
      return;
    }
    stepIndex += 1;
  }

  function back() {
    if (stepIndex > 0) {
      stepIndex -= 1;
    } else {
      started = false;
    }
  }
</script>

{#if !started}
  <div class="guide-question">
    <h2 style="margin-top: 0;">Подключить нового робота</h2>
    <p class="muted">
      Сначала уточним: робот уже прошит специальной прошивкой escape-pod (<code>ep</code>)?
    </p>
    <div class="guide-choices">
      <button type="button" class="btn primary" onclick={onDone}>
        Да, уже прошит (OSKR / ep)
      </button>
      <button type="button" class="btn" onclick={() => (started = true)}>
        Нет, новый / стоковый — провести по шагам
      </button>
    </div>
    <p class="muted" style="font-size: 0.82rem; margin-bottom: 0;">
      Для OSKR/dev-роботов прошивка не требуется, сброс user data рекомендуется, если робот ранее
      был привязан к другому серверу.
    </p>
  </div>
{:else}
  <div class="guide-step">
    <div class="guide-progress">Шаг {stepIndex + 1} из {steps.length}</div>
    <h3 style="margin: 4px 0 8px;">{step.title}</h3>

    <div class="guide-animation">
      <svg viewBox="0 0 240 130" role="img" aria-label="Схема действий с роботом">
        <rect x="52" y="78" width="136" height="16" rx="8" class="dock" />
        <rect x="76" y="28" width="88" height="48" rx="14" class="body" />
        <rect x="88" y="38" width="64" height="26" rx="7" class="screen" />

        {#if step.animation === 'recovery'}
          <circle cx="120" cy="30" r="7" class="button pulse" />
          <text x="120" y="52" text-anchor="middle" class="screen-text">anki.com/v</text>
          <text x="120" y="120" text-anchor="middle" class="caption">держите ~15 сек</text>
          <circle cx="202" cy="30" r="12" class="ring" />
        {:else if step.animation === 'firmware'}
          <text x="120" y="55" text-anchor="middle" class="screen-text">ep</text>
          <path d="M120 70 v16 m-6 -6 l6 6 l6 -6" class="download" />
          <text x="120" y="120" text-anchor="middle" class="caption">загрузка прошивки</text>
        {:else if step.animation === 'lift'}
          <rect x="54" y="60" width="18" height="10" rx="3" class="lift" />
          <path d="M38 52 l0 -12 m-5 7 l5 -7 l5 7" class="arrow up" />
          <path d="M38 68 l0 12 m-5 -7 l5 7 l5 -7" class="arrow down" />
          <text x="120" y="120" text-anchor="middle" class="caption">кнопка ×2 → ковш ↑↓</text>
        {:else if step.animation === 'wheel'}
          <g class="wheel">
            <circle cx="82" cy="100" r="10" class="wheel-circle" />
            <path d="M76 100 l12 0" class="wheel-mark" />
          </g>
          <text x="120" y="52" text-anchor="middle" class="screen-text">RESET</text>
          <path d="M42 96 a40 40 0 0 1 0 8" class="arrow" />
          <text x="120" y="120" text-anchor="middle" class="caption">крутите колесо</text>
        {:else}
          <text x="120" y="52" text-anchor="middle" class="screen-text">CONFIRM</text>
          <rect x="54" y="60" width="18" height="10" rx="3" class="lift" />
          <path d="M38 52 l0 -12 m-5 7 l5 -7 l5 7" class="arrow up" />
          <path d="M38 68 l0 12 m-5 -7 l5 7 l5 -7" class="arrow down" />
          <text x="120" y="120" text-anchor="middle" class="caption">ковш ↑↓ — подтвердить</text>
        {/if}
      </svg>
    </div>

    <ol class="guide-lines">
      {#each step.lines as line (line)}
        <li>{line}</li>
      {/each}
    </ol>

    {#if step.link}
      <a class="guide-link btn" href={step.link.href} target="_blank" rel="noreferrer">
        {step.link.label}
      </a>
    {/if}

    <div class="form-footer">
      <button type="button" class="btn" onclick={back}>Назад</button>
      <button type="button" class="btn primary" onclick={next}>
        {isLast ? 'Далее → к подключению' : 'Далее'}
      </button>
    </div>
  </div>
{/if}

<style>
  .guide-question {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .guide-choices {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .guide-progress {
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }

  .guide-animation {
    display: flex;
    justify-content: center;
    padding: 10px;
    margin: 8px 0 12px;
    border: 1px solid var(--border);
    border-radius: 12px;
    background: var(--bg-soft);
  }

  .guide-animation svg {
    width: 100%;
    max-width: 300px;
    height: auto;
  }

  .guide-lines {
    margin: 0 0 10px;
    padding-left: 20px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.9rem;
  }

  .guide-link {
    display: inline-block;
    text-decoration: none;
    margin-bottom: 8px;
  }

  .dock {
    fill: #4b5568;
  }

  .body {
    fill: #dfe7f7;
    stroke: #26324f;
    stroke-width: 2;
  }

  .screen {
    fill: #0b1020;
  }

  .screen-text {
    fill: #7fe0ff;
    font-size: 9px;
    font-weight: 600;
    font-family: Consolas, monospace;
  }

  .caption {
    fill: var(--muted);
    font-size: 10px;
  }

  .button {
    fill: #f0b429;
  }

  .pulse {
    animation: pulse 1.4s ease-in-out infinite;
  }

  .ring {
    fill: none;
    stroke: #f0b429;
    stroke-width: 2;
    opacity: 0.4;
    animation: ring 1.4s ease-out infinite;
  }

  .lift {
    fill: #dfe7f7;
    stroke: #26324f;
    stroke-width: 1.5;
    animation: lift 1.6s ease-in-out infinite;
  }

  .arrow {
    fill: none;
    stroke: #4f8cff;
    stroke-width: 2;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .arrow.up {
    animation: arrow-up 1.6s ease-in-out infinite;
  }

  .arrow.down {
    animation: arrow-down 1.6s ease-in-out infinite;
  }

  .wheel {
    transform-origin: 82px 100px;
    animation: wheel-spin 1.8s linear infinite;
  }

  .wheel-circle {
    fill: #26324f;
  }

  .wheel-mark {
    stroke: #7fe0ff;
    stroke-width: 2;
  }

  .download {
    fill: none;
    stroke: #4f8cff;
    stroke-width: 2.4;
    stroke-linecap: round;
    stroke-linejoin: round;
    animation: download 1.4s ease-in-out infinite;
  }

  @keyframes pulse {
    50% {
      opacity: 0.35;
    }
  }

  @keyframes ring {
    to {
      r: 20;
      opacity: 0;
    }
  }

  @keyframes lift {
    50% {
      transform: translateY(-12px);
    }
  }

  @keyframes arrow-up {
    50% {
      transform: translateY(-5px);
    }
  }

  @keyframes arrow-down {
    50% {
      transform: translateY(5px);
    }
  }

  @keyframes wheel-spin {
    to {
      transform: rotate(360deg);
    }
  }

  @keyframes download {
    50% {
      transform: translateY(4px);
    }
  }
</style>
