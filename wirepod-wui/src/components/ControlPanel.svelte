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

  let steering = $derived(plugins.find((plugin) => plugin.name === 'wirepod-steering-wheel') ?? null);
  let adapter = $derived(plugins.find((plugin) => plugin.name === 'wirepod-grpc-adapter') ?? null);
  let steeringRunning = $derived(steering?.status === 'running');
  let adapterRunning = $derived(adapter?.status === 'running');
  let ready = $derived(steeringRunning && adapterRunning);
  let selectedRobot = $derived(robots.find((robot) => robot.esn === selectedEsn) ?? null);

  let groups = $derived.by(() => {
    const map = new Map<string, SteeringAction[]>();
    for (const action of catalog?.actions ?? []) {
      if (action.documented) continue;
      const list = map.get(action.group) ?? [];
      list.push(action);
      map.set(action.group, list);
    }
    return [...map.entries()].map(([name, actions]) => ({ name, actions }));
  });

  let displayedVolume = $derived(volumeDragValue ?? volume);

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
</script>

<section class="overview control-panel">
  <section class="card">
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
    <section class="card">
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

    <section class="card">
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
