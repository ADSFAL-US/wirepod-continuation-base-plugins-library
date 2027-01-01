<script lang="ts">
  import {
    api,
    type PluginInfo,
    type RobotInfo,
    type SteeringAction,
    type SteeringCatalog,
  } from '../lib/api';

  interface Props {
    robots: RobotInfo[];
    robotsLoading: boolean;
    robotsError: string | null;
    plugins: PluginInfo[];
    onRefreshRobots: () => void;
  }

  let { robots, robotsLoading, robotsError, plugins, onRefreshRobots }: Props = $props();

  let catalog = $state<SteeringCatalog | null>(null);
  let catalogLoading = $state(false);
  let catalogError = $state<string | null>(null);
  let catalogRequested = $state(false);
  let selectedEsn = $state('');
  let sendingId = $state<string | null>(null);
  let notice = $state<{ kind: 'ok' | 'error'; text: string } | null>(null);
  let volume = $state<number | null>(null);
  let volumeDragValue = $state<number | null>(null);
  let volumeLoading = $state(false);
  let volumeSaving = $state(false);
  let volumeError = $state<string | null>(null);
  let volumeRequestSeq = 0;
  let eyeHue = $state(0);
  let eyeSaturation = $state(0);
  let eyeSelected = $state(false);
  let eyeLoading = $state(false);
  let eyeSaving = $state(false);
  let eyeError = $state<string | null>(null);
  let eyeRequestSeq = 0;
  let paletteEl = $state<HTMLDivElement | null>(null);
  let palettePointerId: number | null = null;

  const EYE_PRESET_SWATCHES: Record<string, string> = {
    eyecolor_blue: '#2563eb',
    eyecolor_green: '#16a34a',
    eyecolor_lime: '#84cc16',
    eyecolor_orange: '#f97316',
    eyecolor_purple: '#9333ea',
    eyecolor_teal: '#0d9488',
    eyecolor_yellow: '#eab308',
  };

  function hsvToHex(h: number, s: number, v = 1): string {
    const hue = (((h % 1) + 1) % 1) * 6;
    const i = Math.floor(hue);
    const f = hue - i;
    const p = v * (1 - s);
    const q = v * (1 - f * s);
    const t = v * (1 - (1 - f) * s);
    const channels = [
      [v, t, p],
      [q, v, p],
      [p, v, t],
      [p, q, v],
      [t, p, v],
      [v, p, q],
    ][i % 6];
    const toHex = (x: number) => Math.round(x * 255).toString(16).padStart(2, '0');
    return `#${toHex(channels[0])}${toHex(channels[1])}${toHex(channels[2])}`;
  }

  let steering = $derived(plugins.find((plugin) => plugin.name === 'wirepod-steering-wheel') ?? null);
  let adapter = $derived(plugins.find((plugin) => plugin.name === 'wirepod-grpc-adapter') ?? null);
  let steeringRunning = $derived(steering?.status === 'running');
  let adapterRunning = $derived(adapter?.status === 'running');
  let ready = $derived(steeringRunning && adapterRunning);
  let selectedRobot = $derived(robots.find((robot) => robot.esn === selectedEsn) ?? null);

  let groups = $derived.by(() => {
    const map = new Map<string, SteeringAction[]>();
    for (const action of catalog?.actions ?? []) {
      if (action.documented || action.quick) continue;
      const list = map.get(action.group) ?? [];
      list.push(action);
      map.set(action.group, list);
    }
    return [...map.entries()].map(([name, actions]) => ({ name, actions }));
  });

  let displayedVolume = $derived(volumeDragValue ?? volume);

  let eyeColorActions = $derived(
    (catalog?.actions ?? []).filter(
      (action) => action.documented && action.intent.includes('eyecolor'),
    ),
  );

  let quickActions = $derived.by(() => {
    const order = ['sleep', 'charger', 'explore'];
    return (catalog?.actions ?? [])
      .filter((action) => action.quick)
      .sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
  });

  let paletteMarkerStyle = $derived.by(() => {
    const angle = eyeHue * Math.PI * 2;
    const radius = eyeSaturation * 50;
    const x = 50 + Math.sin(angle) * radius;
    const y = 50 - Math.cos(angle) * radius;
    return `left:${x}%;top:${y}%;background:${hsvToHex(eyeHue, eyeSaturation)}`;
  });

  $effect(() => {
    if (robots.length === 0) {
      if (selectedEsn) selectedEsn = '';
      return;
    }
    if (!robots.some((robot) => robot.esn === selectedEsn)) {
      const active = robots.find((robot) => robot.status === 'active');
      selectedEsn = (active ?? robots[0]).esn;
    }
  });

  async function loadCatalog() {
    if (!steeringRunning) return;
    catalogLoading = true;
    catalogError = null;
    try {
      catalog = await api.getSteeringCatalog();
    } catch (cause) {
      catalogError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      catalogLoading = false;
    }
  }

  async function loadVolume() {
    const esn = selectedEsn;
    if (!ready || !esn) {
      volume = null;
      volumeLoading = false;
      return;
    }
    const seq = ++volumeRequestSeq;
    volumeLoading = true;
    volumeError = null;
    try {
      const result = await api.getRobotVolume(esn);
      if (seq !== volumeRequestSeq) return;
      if (typeof result.volume === 'number') {
        volume = result.volume;
      }
    } catch (cause) {
      if (seq !== volumeRequestSeq) return;
      volumeError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      if (seq === volumeRequestSeq) volumeLoading = false;
    }
  }

  function handleVolumeInput(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    volumeDragValue = Number(input.value);
  }

  async function commitVolume(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const value = Number(input.value);
    if (!selectedEsn || Number.isNaN(value) || volumeSaving) {
      volumeDragValue = null;
      return;
    }
    volumeSaving = true;
    notice = null;
    volumeError = null;
    const intent =
      value === 0 ? 'intent_system_noaudio' : 'intent_imperative_volumelevel_extend';
    const param = value === 0 ? '' : JSON.stringify({ volume_level: `VOLUME_${value}` });
    try {
      await api.sendRobotIntent(selectedEsn, intent, param);
      volume = value;
      const robotLabel = selectedRobot?.name || selectedEsn;
      notice = { kind: 'ok', text: `Громкость ${value} → ${robotLabel}` };
      await loadVolume();
    } catch (cause) {
      const text = cause instanceof Error ? cause.message : String(cause);
      volumeError = text;
      notice = { kind: 'error', text };
    } finally {
      volumeDragValue = null;
      volumeSaving = false;
    }
  }

  function updatePaletteFromPointer(event: PointerEvent) {
    const el = paletteEl;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const radius = Math.min(rect.width, rect.height) / 2;
    if (radius <= 0) return;
    const dx = event.clientX - (rect.left + rect.width / 2);
    const dy = event.clientY - (rect.top + rect.height / 2);
    eyeSaturation = Math.min(1, Math.hypot(dx, dy) / radius);
    let angle = Math.atan2(dx, -dy);
    if (angle < 0) angle += Math.PI * 2;
    eyeHue = angle / (Math.PI * 2);
    eyeSelected = true;
  }

  function handlePalettePointerDown(event: PointerEvent) {
    if (!selectedEsn || eyeSaving || eyeLoading) return;
    palettePointerId = event.pointerId;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    updatePaletteFromPointer(event);
  }

  function handlePalettePointerMove(event: PointerEvent) {
    if (palettePointerId !== event.pointerId) return;
    updatePaletteFromPointer(event);
  }

  function handlePalettePointerUp(event: PointerEvent) {
    if (palettePointerId !== event.pointerId) return;
    palettePointerId = null;
    const target = event.currentTarget as HTMLElement;
    if (target.hasPointerCapture(event.pointerId)) {
      target.releasePointerCapture(event.pointerId);
    }
    updatePaletteFromPointer(event);
    void commitEyeColor();
  }

  function handlePalettePointerCancel(event: PointerEvent) {
    if (palettePointerId === event.pointerId) {
      palettePointerId = null;
    }
  }

  async function loadEyeColor() {
    const esn = selectedEsn;
    if (!ready || !esn) {
      eyeLoading = false;
      return;
    }
    const seq = ++eyeRequestSeq;
    eyeLoading = true;
    eyeError = null;
    try {
      const result = await api.getRobotEyeColor(esn);
      if (seq !== eyeRequestSeq) return;
      if (typeof result.hue === 'number' && typeof result.saturation === 'number') {
        eyeHue = Math.min(1, Math.max(0, result.hue));
        eyeSaturation = Math.min(1, Math.max(0, result.saturation));
        eyeSelected = true;
      }
    } catch (cause) {
      if (seq !== eyeRequestSeq) return;
      eyeHue = 0;
      eyeSaturation = 0;
      eyeSelected = false;
      eyeError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      if (seq === eyeRequestSeq) eyeLoading = false;
    }
  }

  async function commitEyeColor() {
    if (!selectedEsn || !eyeSelected || eyeSaving || eyeLoading) return;
    eyeSaving = true;
    eyeError = null;
    notice = null;
    try {
      await api.setRobotEyeColor(selectedEsn, eyeHue, eyeSaturation);
      const robotLabel = selectedRobot?.name || selectedEsn;
      notice = { kind: 'ok', text: `Цвет глаз обновлён → ${robotLabel}` };
    } catch (cause) {
      const text = cause instanceof Error ? cause.message : String(cause);
      eyeError = text;
      notice = { kind: 'error', text };
    } finally {
      eyeSaving = false;
    }
  }

  async function sendEyePreset(action: SteeringAction) {
    if (eyeSaving) return;
    eyeSelected = false;
    eyeError = null;
    await sendAction(action);
  }

  async function sendAction(action: SteeringAction) {
    if (!selectedEsn || sendingId) return;
    sendingId = action.id;
    notice = null;
    try {
      await api.sendRobotIntent(selectedEsn, action.intent, action.param);
      const robotLabel = selectedRobot?.name || selectedEsn;
      notice = { kind: 'ok', text: `Отправлено: ${action.label} → ${robotLabel}` };
    } catch (cause) {
      notice = {
        kind: 'error',
        text: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      sendingId = null;
    }
  }

  $effect(() => {
    if (steeringRunning && !catalogRequested) {
      catalogRequested = true;
      void loadCatalog();
    }
  });

  $effect(() => {
    if (ready && selectedEsn) {
      volumeDragValue = null;
      void loadVolume();
    } else {
      volumeRequestSeq += 1;
      volume = null;
      volumeDragValue = null;
      volumeLoading = false;
      volumeError = null;
    }
  });

  $effect(() => {
    if (ready && selectedEsn) {
      eyeSelected = false;
      eyeHue = 0;
      eyeSaturation = 0;
      eyeError = null;
      eyeSaving = false;
      palettePointerId = null;
      void loadEyeColor();
    } else {
      eyeRequestSeq += 1;
      eyeSelected = false;
      eyeHue = 0;
      eyeSaturation = 0;
      eyeLoading = false;
      eyeError = null;
      eyeSaving = false;
      palettePointerId = null;
    }
  });
</script>

<section class="overview control-panel">
  <section class="card control-robot-card">
    <div class="detail-head">
      <div>
        <h2>Управление роботом</h2>
        <p class="muted" style="margin: 4px 0 0;">
          Выберите Vector и отправляйте ему интенты кнопками
        </p>
      </div>
      <div class="actions" style="margin-top: 0;">
        <button
          type="button"
          class="btn"
          disabled={robotsLoading || sendingId !== null}
          onclick={onRefreshRobots}
        >
          {robotsLoading ? 'Обновление…' : 'Обновить роботов'}
        </button>
        <button
          type="button"
          class="btn"
          disabled={!steeringRunning || catalogLoading || sendingId !== null}
          onclick={loadCatalog}
        >
          {catalogLoading ? 'Загрузка…' : 'Обновить интенты'}
        </button>
      </div>
    </div>

    {#if !steering}
      <div class="banner error control-banner" role="alert">
        Плагин <code>wirepod-steering-wheel</code> не установлен. Установите его во вкладке
        «Плагины», чтобы управлять роботом.
      </div>
    {:else if steering.status !== 'running'}
      <div class="banner error control-banner" role="alert">
        Плагин <code>wirepod-steering-wheel</code> не запущен (статус: {steering.status}).
      </div>
    {:else if !adapter}
      <div class="banner error control-banner" role="alert">
        Плагин <code>wirepod-grpc-adapter</code> не установлен — без него интенты не дойдут до
        робота.
      </div>
    {:else if adapter.status !== 'running'}
      <div class="banner error control-banner" role="alert">
        Плагин <code>wirepod-grpc-adapter</code> не запущен (статус: {adapter.status}).
      </div>
    {/if}

    {#if robotsError}
      <div class="banner error control-banner" role="alert">{robotsError}</div>
    {:else if robotsLoading && robots.length === 0}
      <p class="muted">Загрузка роботов…</p>
    {:else if robots.length === 0}
      <p class="muted" style="margin-bottom: 0;">
        Подключённых роботов нет. Подключите Vector во вкладке «Роботы».
      </p>
    {:else}
      <div class="control-robot-row">
        <label class="field control-robot-select">
          <span>Робот</span>
          <select bind:value={selectedEsn} disabled={sendingId !== null}>
            {#each robots as robot (robot.esn)}
              <option value={robot.esn}>
                {robot.name || robot.esn}{robot.ip ? ` · ${robot.ip}` : ''}{robot.status === 'active'
                  ? ''
                  : ' (неактивен)'}
              </option>
            {/each}
          </select>
        </label>
        {#if selectedRobot}
          <div class="control-robot-meta">
            <span class="dot {selectedRobot.status === 'active' ? 'running' : ''}"></span>
            <div class="plugin-item-text">
              <strong>{selectedRobot.name || selectedRobot.esn}</strong>
              <small>{selectedRobot.esn}{selectedRobot.ip ? ` · ${selectedRobot.ip}` : ''}</small>
            </div>
            <span class="tag">{selectedRobot.status}</span>
          </div>
        {/if}
      </div>
    {/if}

    {#if notice}
      <p class="notice {notice.kind === 'error' ? 'error' : ''} control-notice" role="status">
        {notice.text}
      </p>
    {/if}
  </section>

  {#if ready}
    <section class="card control-quick-card">
      <h3 class="section-title">Быстрые действия</h3>
      {#if quickActions.length > 0}
        <div class="control-quick-grid">
          {#each quickActions as action (action.id)}
            <button
              type="button"
              class="btn control-quick-action"
              disabled={!selectedEsn || sendingId !== null}
              title={action.intent}
              onclick={() => sendAction(action)}
            >
              {sendingId === action.id ? 'Отправка…' : action.label}
            </button>
          {/each}
        </div>
      {:else if catalogLoading}
        <p class="muted">Загрузка каталога…</p>
      {:else}
        <p class="muted">Каталог интентов не загружен.</p>
      {/if}
    </section>

    <div class="control-side-col">
    <section class="card control-volume-card">
      <h3 class="section-title">Громкость</h3>
      {#if volumeError}
        <div class="banner error control-banner" role="alert">{volumeError}</div>
      {/if}
      <div class="volume-control">
        <div class="volume-ticks" aria-hidden="true">
          {#each [5, 4, 3, 2, 1, 0] as tick (tick)}
            <span class={displayedVolume === tick ? 'active' : ''}>{tick}</span>
          {/each}
        </div>
        <input
          type="range"
          class="volume-slider"
          orient="vertical"
          min="0"
          max="5"
          step="1"
          value={displayedVolume ?? 0}
          aria-label="Громкость робота"
          disabled={!selectedEsn || volumeLoading || volumeSaving}
          oninput={handleVolumeInput}
          onchange={commitVolume}
        />
        <div class="volume-readout">
          <strong>{displayedVolume ?? '—'}</strong>
          <span class="muted">
            {#if volumeLoading}
              Чтение текущей громкости…
            {:else if volumeSaving}
              Сохранение…
            {:else if displayedVolume === 0}
              Без звука
            {:else}
              из 5
            {/if}
          </span>
          <small class="muted">0 — без звука, 5 — максимум</small>
        </div>
      </div>
    </section>

    <section class="card control-eyecolor-card">
      <h3 class="section-title">Цвет глаз</h3>
      {#if eyeError}
        <div class="banner error control-banner" role="alert">{eyeError}</div>
      {/if}
      <div class="eye-color-layout">
        <div class="eye-color-palette-wrap">
          <div
            bind:this={paletteEl}
            class="eye-palette"
            role="application"
            aria-label="Палитра цвета глаз"
            onpointerdown={handlePalettePointerDown}
            onpointermove={handlePalettePointerMove}
            onpointerup={handlePalettePointerUp}
            onpointercancel={handlePalettePointerCancel}
          >
            {#if eyeSelected}
              <span class="eye-palette-marker" style={paletteMarkerStyle}></span>
            {/if}
          </div>
          <p class="muted eye-color-hint">Белый — в центре, спектр — по краю</p>
        </div>
        <div class="eye-color-info">
          <div
            class="eye-color-preview"
            style={`background:${eyeSelected ? hsvToHex(eyeHue, eyeSaturation) : 'transparent'}`}
          ></div>
          <span class="muted">
            {#if eyeLoading}
              Чтение текущего цвета…
            {:else if eyeSaving}
              Сохранение…
            {:else if eyeSelected}
              Оттенок {Math.round(eyeHue * 360)}°, насыщенность {Math.round(eyeSaturation * 100)}%
            {:else}
              Выберите цвет на палитре
            {/if}
          </span>
          <small class="muted">Отпустите курсор, чтобы применить цвет</small>
        </div>
      </div>
      {#if eyeColorActions.length > 0}
        <div class="eye-presets">
          <h4>Готовые цвета</h4>
          <div class="eye-preset-buttons">
            {#each eyeColorActions as action (action.id)}
              <button
                type="button"
                class="btn eye-preset"
                disabled={!selectedEsn || sendingId !== null || eyeSaving || eyeLoading}
                onclick={() => sendEyePreset(action)}
              >
                <span
                  class="eye-preset-swatch"
                  style={`background:${EYE_PRESET_SWATCHES[action.id] ?? '#888888'}`}
                ></span>
                <span>{action.label.replace('Глаза: ', '')}</span>
              </button>
            {/each}
          </div>
        </div>
      {/if}
    </section>
    </div>

    <section class="card control-intents-card">
      <h3 class="section-title">Интенты</h3>
      {#if catalogError}
        <div class="banner error control-banner" role="alert">{catalogError}</div>
      {:else if catalogLoading && !catalog}
        <p class="muted">Загрузка каталога интентов…</p>
      {:else if !catalog}
        <p class="muted" style="margin-bottom: 0;">Каталог интентов не загружен.</p>
      {:else}
        <div class="control-groups">
          {#each groups as group (group.name)}
            <div class="control-group">
              <h4>{group.name}</h4>
              <div class="control-grid">
                {#each group.actions as action (action.id)}
                  <button
                    type="button"
                    class="btn control-action"
                    disabled={!selectedEsn || sendingId !== null}
                    title={action.intent}
                    onclick={() => sendAction(action)}
                  >
                    <span>{sendingId === action.id ? 'Отправка…' : action.label}</span>
                    <small>{action.intent}</small>
                  </button>
                {/each}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </section>
  {/if}
</section>
