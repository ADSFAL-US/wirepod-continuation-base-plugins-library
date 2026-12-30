<script lang="ts">
  import { onMount } from 'svelte';
  import PluginCard from './components/PluginCard.svelte';
  import PluginDetail from './components/PluginDetail.svelte';
  import PluginPreview from './components/PluginPreview.svelte';
  import ControlPanel from './components/ControlPanel.svelte';
  import LibraryPanel from './components/LibraryPanel.svelte';
  import RobotConnect from './components/RobotConnect.svelte';
  import RobotGuide from './components/RobotGuide.svelte';
  import SettingsPanel from './components/SettingsPanel.svelte';
  import SshPanel from './components/SshPanel.svelte';
  import SystemMonitor from './components/SystemMonitor.svelte';
  import UpdateAllModal from './components/UpdateAllModal.svelte';
  import UpdateConflictModal from './components/UpdateConflictModal.svelte';
  import {
    api,
    type LibraryPluginInfo,
    type PluginInfo,
    type ResourcesInfo,
    type RobotInfo,
    type SystemMetrics,
    type UpdatesOverview,
  } from './lib/api';
  import {
    clearRobotSetupSession,
    loadRobotSetupSession,
    saveRobotSetupSession,
    type RobotSetupSession,
  } from './lib/robotSession';

  let plugins = $state<PluginInfo[]>([]);
  let selectedName = $state<string | null>(null);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let busy = $state<string | null>(null);
  let lastUpdated = $state('');
  let refreshInterval = $state(5);
  let theme = $state('dark');
  let installUrl = $state('');
  let installing = $state(false);

  let activeTab = $state<
    'overview' | 'plugins' | 'library' | 'robots' | 'ssh' | 'control' | 'settings'
  >('overview');
  let libraryPlugins = $state<LibraryPluginInfo[]>([]);
  let libraryLoading = $state(false);
  let libraryError = $state<string | null>(null);
  let libraryBusy = $state<Record<string, boolean>>({});
  let libraryErrors = $state<Record<string, string>>({});
  let selected = $derived(plugins.find((plugin) => plugin.name === selectedName) ?? null);
  let runningCount = $derived(plugins.filter((plugin) => plugin.status === 'running').length);
  let errorCount = $derived(plugins.filter((plugin) => plugin.status === 'error').length);
  let robots = $state<RobotInfo[]>([]);
  let robotsLoading = $state(false);
  let robotsError = $state<string | null>(null);
  let robotActionError = $state<string | null>(null);
  let disconnectingEsn = $state<string | null>(null);
  let connectOpen = $state(false);
  let guideDone = $state(false);
  let closingConnect = $state(false);
  let setupSession = $state<RobotSetupSession | null>(null);
  let updates = $state<UpdatesOverview | null>(null);
  let checkingPlugins = $state(false);
  let pluginBusy = $state<Record<string, boolean>>({});
  let settingsBusy = $state<string | null>(null);
  let conflictBusy = $state(false);
  let conflictsDismissed = $state(false);
  let lastPluginCheck = 0;
  let metrics = $state<SystemMetrics | null>(null);
  let updateAllOpen = $state(false);
  let installWarning = $state<string | null>(null);

  let selectedConflict = $derived(!conflictsDismissed ? updates?.conflicts?.[0] ?? null : null);
  let outdatedPlugins = $derived(
    plugins
      .filter((plugin) => updates?.plugins?.[plugin.name]?.status === 'available')
      .map((plugin) => plugin.name),
  );
  let updateAllCount = $derived(outdatedPlugins.length);

  const MIB = 1024 * 1024;
  const MEMORY_RESERVE_BYTES = 500 * MIB;

  function formatMb(bytes: number): string {
    return `${Math.round(bytes / MIB)} МБ`;
  }

  function memoryWarning(resources: ResourcesInfo | null | undefined): string | null {
    if (!resources || !metrics || metrics.memory.available_bytes <= 0) return null;
    const runtimeBytes = Math.max(0, resources.runtime?.memory_mb ?? 0) * MIB;
    const buildBytes = Math.max(0, resources.build?.memory_mb ?? 0) * MIB;
    const needed = runtimeBytes + buildBytes;
    if (needed <= 0) return null;
    if (metrics.memory.available_bytes - needed >= MEMORY_RESERVE_BYTES) return null;
    return (
      `Плагину может не хватить памяти: требуется ~${formatMb(needed)} ` +
      `(запуск ${formatMb(runtimeBytes)} + сборка ${formatMb(buildBytes)}), ` +
      `свободно ${formatMb(metrics.memory.available_bytes)} с резервом 500 МБ.`
    );
  }

  async function loadMetrics() {
    try {
      metrics = await api.getSystemMetrics();
    } catch {
      // Monitoring must not block or spam errors when the core is restarting.
    }
  }

  function openPlugin(name: string) {
    selectedName = name;
    activeTab = 'plugins';
  }

  async function loadRobots() {
    robotsLoading = true;
    robotsError = null;
    try {
      robots = await api.listRobots();
    } catch (cause) {
      robotsError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      robotsLoading = false;
    }
  }

  async function openRobotsTab() {
    activeTab = 'robots';
    robotActionError = null;
    await loadRobots();
  }

  async function disconnectRobot(robot: RobotInfo) {
    if (disconnectingEsn) return;
    const label = robot.name ? `${robot.name} (${robot.esn})` : robot.esn;
    const confirmed = window.confirm(
      `Отключить робота ${label} от сервера?\n\n` +
        'Робот будет удалён из списка и потеряет привязку к серверу. ' +
        'Чтобы подключить его снова, потребуется повторная настройка (onboarding).',
    );
    if (!confirmed) return;
    disconnectingEsn = robot.esn;
    robotActionError = null;
    try {
      await api.disconnectRobot(robot.esn);
      await loadRobots();
    } catch (cause) {
      robotActionError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      disconnectingEsn = null;
    }
  }

  async function openSshTab() {
    activeTab = 'ssh';
    await loadRobots();
  }

  async function openControlTab() {
    activeTab = 'control';
    await loadRobots();
  }

  function openConnect() {
    if (closingConnect) return;
    if (!setupSession) {
      // No active setup session — drop any leftover BLE connection before starting a new one.
      void api.bleDisconnect().catch(() => {
        // chipper may not be ready yet; BLE init will handle it later
      });
    }
    connectOpen = true;
    guideDone = false;
  }

  function resumeConnect() {
    if (!setupSession || closingConnect) return;
    connectOpen = true;
    guideDone = true;
  }

  function handleSessionChange(session: RobotSetupSession) {
    setupSession = session;
    saveRobotSetupSession(session);
  }

  function sessionDeviceLabel(session: RobotSetupSession): string {
    const device = session.devices.find((item) => item.id === session.selectedDeviceId);
    return device ? `${device.name} (${device.address})` : 'робот пока не выбран';
  }

  function closeConnect() {
    // Minimize the modal: keep the setup session alive so it can be resumed from the Robots tab.
    connectOpen = false;
    guideDone = false;
  }

  async function cancelConnect() {
    connectOpen = false;
    guideDone = false;
    setupSession = null;
    clearRobotSetupSession();
    if (closingConnect) return;
    closingConnect = true;
    try {
      await api.bleDisconnect();
    } catch {
      // chipper may be unavailable; cancel must not hang on BLE cleanup
    } finally {
      closingConnect = false;
    }
  }

  async function finishConnect() {
    connectOpen = false;
    guideDone = false;
    setupSession = null;
    clearRobotSetupSession();
    await loadRobots();
  }

  async function refresh() {
    try {
      const next = await api.listPlugins();
      if (JSON.stringify(next) !== JSON.stringify(plugins)) {
        plugins = next;
      }
      error = null;
      lastUpdated = new Date().toLocaleTimeString('ru-RU');
      if (activeTab === 'plugins' && !selectedName && plugins.length > 0) {
        selectedName = plugins[0].name;
      }
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      loading = false;
    }
  }

  async function loadUpdates(silent = false) {
    try {
      const next = await api.getUpdates();
      if (JSON.stringify(next) !== JSON.stringify(updates)) {
        updates = next;
      }
    } catch (cause) {
      if (!silent) {
        error = cause instanceof Error ? cause.message : String(cause);
      }
    }
  }

  async function checkPluginUpdates() {
    if (checkingPlugins) return;
    checkingPlugins = true;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 40000);
    try {
      await api.checkPluginUpdates(controller.signal);
      await loadUpdates();
      error = null;
    } catch (cause) {
      error =
        cause instanceof Error && cause.name === 'AbortError'
          ? 'Проверка обновлений плагинов заняла слишком долго'
          : cause instanceof Error
            ? cause.message
            : String(cause);
    } finally {
      window.clearTimeout(timeout);
      checkingPlugins = false;
    }
  }

  function openPluginsTab() {
    activeTab = 'plugins';
    if (!selectedName && plugins.length > 0) {
      selectedName = plugins[0].name;
    }
    if (Date.now() - lastPluginCheck > 30000) {
      lastPluginCheck = Date.now();
      void checkPluginUpdates();
    }
  }

  async function loadLibrary() {
    libraryLoading = true;
    libraryError = null;
    try {
      libraryPlugins = await api.listLibrary();
    } catch (cause) {
      libraryError = cause instanceof Error ? cause.message : String(cause);
    } finally {
      libraryLoading = false;
    }
  }

  function openLibraryTab() {
    activeTab = 'library';
    void loadLibrary();
  }

  async function installFromLibrary(name: string) {
    if (libraryBusy[name]) return;
    const item = libraryPlugins.find((plugin) => plugin.name === name);
    const warning = memoryWarning(item?.resources);
    if (
      warning &&
      !window.confirm(`${warning}\n\nВсё равно установить плагин ${name}?`)
    ) {
      return;
    }
    installWarning = null;
    libraryBusy = { ...libraryBusy, [name]: true };
    libraryErrors = { ...libraryErrors, [name]: '' };
    try {
      const info = await api.installLibraryPlugin(name);
      libraryPlugins = libraryPlugins.map((item) =>
        item.name === name ? { ...item, installed: true } : item,
      );
      selectedName = info.name;
      error = null;
      await refresh();
      await loadUpdates();
    } catch (cause) {
      libraryErrors = {
        ...libraryErrors,
        [name]: cause instanceof Error ? cause.message : String(cause),
      };
    } finally {
      libraryBusy = { ...libraryBusy, [name]: false };
    }
  }

  async function waitForRestart(onDone: () => void) {
    for (let attempt = 0; attempt < 12; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 2500));
      try {
        const [overview, list] = await Promise.all([api.getUpdates(), api.listPlugins()]);
        updates = overview;
        plugins = list;
        error = null;
        onDone();
        return;
      } catch {
        // container is still rebuilding/restarting
      }
    }
    onDone();
    await Promise.all([loadUpdates(), refresh()]);
  }

  async function updatePlugin(name: string) {
    pluginBusy = { ...pluginBusy, [name]: true };
    try {
      await api.updatePlugin(name);
      await Promise.all([loadUpdates(), refresh()]);
      error = null;
      pluginBusy = { ...pluginBusy, [name]: false };
    } catch (cause) {
      if (name === 'wirepod-wui') {
        // WUI restarts during its own update, so the connection may drop for a few seconds.
        void waitForRestart(() => {
          pluginBusy = { ...pluginBusy, [name]: false };
        });
      } else {
        error = cause instanceof Error ? cause.message : String(cause);
        pluginBusy = { ...pluginBusy, [name]: false };
      }
    }
  }

  async function saveUpdateSettings(patch: {
    core_auto_update?: boolean;
    plugins_auto_update?: boolean;
    nightly_release?: boolean;
  }) {
    if (!updates) return;
    const previous = updates;
    updates = { ...updates, settings: { ...updates.settings, ...patch } };
    try {
      await api.saveUpdateSettings(patch);
      await loadUpdates();
      error = null;
    } catch (cause) {
      updates = previous;
      error = cause instanceof Error ? cause.message : String(cause);
    }
  }

  async function runCoreAction(kind: 'check' | 'update' | 'reset') {
    settingsBusy = `core-${kind}`;
    try {
      if (kind === 'check') {
        await api.checkCoreUpdate();
      } else if (kind === 'update') {
        await api.updateCore();
      } else {
        await api.resetCoreUpdate();
      }
      await loadUpdates();
      error = null;
      settingsBusy = null;
    } catch (cause) {
      if (kind === 'check') {
        error = cause instanceof Error ? cause.message : String(cause);
        settingsBusy = null;
      } else {
        // The core container is recreated after an update/reset.
        void waitForRestart(() => {
          settingsBusy = null;
        });
      }
    }
  }

  async function resetConflict() {
    const conflict = updates?.conflicts?.[0];
    if (!conflict) return;
    conflictBusy = true;
    try {
      if (conflict.kind === 'core') {
        await api.resetCoreUpdate();
      } else {
        await api.resetPluginUpdate(conflict.target);
      }
      await Promise.all([loadUpdates(), refresh()]);
      error = null;
      conflictBusy = false;
    } catch (cause) {
      if (conflict.kind === 'core') {
        void waitForRestart(() => {
          conflictBusy = false;
        });
      } else {
        error = cause instanceof Error ? cause.message : String(cause);
        conflictBusy = false;
      }
    }
  }

  async function loadOwnOptions() {
    try {
      const { values } = await api.getOptions('wirepod-wui');
      theme = values.theme === 'light' ? 'light' : 'dark';
      const interval = Number(values.refresh_interval);
      refreshInterval = Number.isFinite(interval) && interval >= 1 ? interval : 5;
    } catch {
      // core may not be ready yet — keep defaults
    }
  }

  async function runAction(name: string, action: 'start' | 'stop' | 'restart') {
    busy = name;
    try {
      const updated =
        action === 'start'
          ? await api.startPlugin(name)
          : action === 'stop'
            ? await api.stopPlugin(name)
            : await api.restartPlugin(name);
      plugins = plugins.map((plugin) => (plugin.name === name ? updated : plugin));
      error = null;
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
      await refresh();
    } finally {
      busy = null;
    }
  }

  async function install() {
    const url = installUrl.trim();
    if (!url) return;
    installing = true;
    installWarning = null;
    try {
      const info = await api.installPlugin(url);
      installUrl = '';
      selectedName = info.name;
      installWarning = memoryWarning(info.resources);
      await refresh();
      await loadUpdates();
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      installing = false;
    }
  }

  $effect(() => {
    document.documentElement.dataset.theme = theme;
  });

  $effect(() => {
    void loadMetrics();
    const timer = window.setInterval(() => {
      void loadMetrics();
    }, 2000);
    return () => window.clearInterval(timer);
  });

  $effect(() => {
    const interval = Math.max(1, refreshInterval) * 1000;
    const pluginUpdateBusy = Object.values(pluginBusy).some(Boolean);
    if (checkingPlugins || settingsBusy !== null || conflictBusy || pluginUpdateBusy) {
      return;
    }
    const timer = window.setInterval(() => {
      void refresh();
      void loadUpdates(true);
    }, interval);
    return () => window.clearInterval(timer);
  });

  onMount(async () => {
    setupSession = loadRobotSetupSession();
    await loadOwnOptions();
    await refresh();
    await loadUpdates(true);
  });
</script>

<div class="shell">
  <header class="topbar">
    <div class="brand">
      <img src="/favicon.svg" alt="" width="34" height="34" />
      <div>
        <h1>wirepod <span>continuation</span></h1>
        <p class="subtitle">Панель управления ядром и плагинами</p>
      </div>
    </div>
    <div class="summary">
      <span class="chip running">{runningCount} запущено</span>
      <span class="chip">{plugins.length} плагинов</span>
      {#if lastUpdated}
        <span class="updated">обновлено {lastUpdated}</span>
      {/if}
    </div>
  </header>

  {#if error}
    <div class="banner error" role="alert">{error}</div>
  {/if}
  {#if installWarning}
    <div class="banner warn" role="status">
      <span>{installWarning}</span>
      <button type="button" class="btn" onclick={() => (installWarning = null)}>Понятно</button>
    </div>
  {/if}

  <div class="workspace">
    <nav class="nav" aria-label="Разделы WUI">
      <button
        type="button"
        class="nav-item {activeTab === 'overview' ? 'active' : ''}"
        onclick={() => (activeTab = 'overview')}
      >
        <span class="nav-icon" aria-hidden="true">◈</span>
        Обзор
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'plugins' ? 'active' : ''}"
        onclick={openPluginsTab}
      >
        <span class="nav-icon" aria-hidden="true">⬡</span>
        Плагины
        <span class="nav-count">{plugins.length}</span>
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'library' ? 'active' : ''}"
        onclick={openLibraryTab}
      >
        <span class="nav-icon" aria-hidden="true">▤</span>
        Базовая библиотека
        {#if libraryPlugins.length > 0}
          <span class="nav-count">{libraryPlugins.length}</span>
        {/if}
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'robots' ? 'active' : ''}"
        onclick={openRobotsTab}
      >
        <span class="nav-icon" aria-hidden="true">◎</span>
        Роботы
        <span class="nav-count">{robots.length}</span>
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'ssh' ? 'active' : ''}"
        onclick={openSshTab}
      >
        <span class="nav-icon" aria-hidden="true">⌘</span>
        SSH
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'control' ? 'active' : ''}"
        onclick={openControlTab}
      >
        <span class="nav-icon" aria-hidden="true">▶</span>
        Управление
      </button>
      <button
        type="button"
        class="nav-item {activeTab === 'settings' ? 'active' : ''}"
        onclick={() => (activeTab = 'settings')}
      >
        <span class="nav-icon" aria-hidden="true">⚙</span>
        Настройки
      </button>
    </nav>

    <main class="content">
      {#if activeTab === 'overview'}
        <section class="overview">
          <div class="cards">
            <article class="stat-card">
              <span class="stat-label">Плагинов установлено</span>
              <strong>{plugins.length}</strong>
            </article>
            <article class="stat-card">
              <span class="stat-label">Запущено</span>
              <strong class="ok">{runningCount}</strong>
            </article>
            <article class="stat-card">
              <span class="stat-label">С ошибками</span>
              <strong class="bad">{errorCount}</strong>
            </article>
          </div>

          <SystemMonitor {metrics} />

          <section class="card">
            <h3 class="section-title">Состояние плагинов</h3>
            {#if loading}
              <p class="muted">Загрузка…</p>
            {:else if plugins.length === 0}
              <p class="muted">Установленные плагины отсутствуют.</p>
            {:else}
              <div class="overview-list">
                {#each plugins as plugin (plugin.name)}
                  <button
                    type="button"
                    class="overview-row"
                    onclick={() => openPlugin(plugin.name)}
                  >
                    <span class="dot {plugin.status}"></span>
                    <strong>{plugin.name}</strong>
                    <span class="muted">{plugin.status}</span>
                    <span class="overview-arrow" aria-hidden="true">→</span>
                  </button>
                {/each}
              </div>
            {/if}
          </section>

          <section class="card">
            <h3 class="section-title">Управление плагинами</h3>
            <p class="muted" style="margin-top: 0;">
              Установка, настройки и перезапуск плагинов находятся во вкладке «Плагины».
            </p>
            <button type="button" class="btn primary" onclick={openPluginsTab}>
              Перейти к плагинам
            </button>
          </section>
        </section>
      {:else if activeTab === 'library'}
        <LibraryPanel
          items={libraryPlugins}
          {plugins}
          loading={libraryLoading}
          busy={libraryBusy}
          errors={libraryErrors}
          error={libraryError}
          onRefresh={loadLibrary}
          onInstall={installFromLibrary}
          onOpen={openPlugin}
        />
      {:else if activeTab === 'robots'}
        <section class="overview">
          {#if setupSession}
            <section class="card active-session-card">
              <div class="detail-head">
                <div>
                  <h2>Активная сессия настройки</h2>
                  <p class="muted">
                    Шаг {setupSession.stepNumber} из {setupSession.totalSteps}:
                    {setupSession.stepTitle}
                  </p>
                </div>
                <div class="actions" style="margin-top: 0;">
                  <button type="button" class="btn primary" onclick={resumeConnect}>
                    Продолжить
                  </button>
                  <button
                    type="button"
                    class="btn danger"
                    disabled={closingConnect}
                    onclick={cancelConnect}
                  >
                    {closingConnect ? 'Отключение…' : 'Отменить'}
                  </button>
                </div>
              </div>
              <div class="kv" style="margin-top: 14px;">
                <div class="kv-row">
                  <span class="muted">Робот:</span>
                  <span>{sessionDeviceLabel(setupSession)}</span>
                </div>
                {#if setupSession.wifiSsid}
                  <div class="kv-row">
                    <span class="muted">Wi-Fi:</span>
                    <span class="tag">{setupSession.wifiSsid}</span>
                  </div>
                {/if}
              </div>
            </section>
          {:else}
            <section class="card">
              <div class="detail-head">
                <div>
                  <h2>Активные роботы</h2>
                  <p class="muted">Подключённые к системе роботы Vector</p>
                </div>
                <button type="button" class="btn primary" onclick={openConnect}>
                  Подключить нового
                </button>
              </div>
              {#if robotActionError}
                <div class="banner error" role="alert" style="margin: 14px 0 0;">{robotActionError}</div>
              {/if}
              {#if robotsError}
                <div class="banner error" role="alert" style="margin: 14px 0 0;">{robotsError}</div>
              {:else if robotsLoading}
                <p class="muted">Загрузка…</p>
              {:else if robots.length === 0}
                <p class="muted" style="margin-bottom: 0;">
                  Активных роботов нет. Нажмите «Подключить нового», чтобы начать настройку.
                </p>
              {:else}
                <div class="overview-list" style="margin-top: 14px;">
                  {#each robots as robot (robot.esn)}
                    <div class="overview-row">
                      <span class="dot running"></span>
                      <div class="plugin-item-text">
                        <strong>{robot.name || robot.esn}</strong>
                        <small>{robot.esn}{robot.ip ? ` · ${robot.ip}` : ''}</small>
                      </div>
                      <span class="tag">{robot.status}</span>
                      <button
                        type="button"
                        class="btn danger"
                        style="padding: 6px 10px;"
                        disabled={disconnectingEsn !== null}
                        onclick={() => disconnectRobot(robot)}
                      >
                        {disconnectingEsn === robot.esn ? 'Отключение…' : 'Отключить'}
                      </button>
                    </div>
                  {/each}
                </div>
              {/if}
            </section>
          {/if}
        </section>

        {#if connectOpen}
          <div
            class="modal-backdrop"
            role="presentation"
            tabindex="-1"
            onkeydown={(event) => {
              if (event.key === 'Escape') {
                closeConnect();
              }
            }}
          >
            <div
              class="modal"
              role="dialog"
              aria-modal="true"
              aria-label="Подключение нового робота"
              tabindex="-1"
              onclick={(event) => event.stopPropagation()}
              onkeydown={(event) => event.stopPropagation()}
            >
              {#if guideDone}
                <RobotConnect
                  initialSession={setupSession}
                  onSessionChange={handleSessionChange}
                  onSessionEnd={() => {
                    setupSession = null;
                    clearRobotSetupSession();
                  }}
                  onDone={finishConnect}
                  onClose={closeConnect}
                />
              {:else}
                <RobotGuide onDone={() => (guideDone = true)} />
                <div class="form-footer">
                  <button type="button" class="btn" onclick={closeConnect}>Закрыть</button>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      {:else if activeTab === 'ssh'}
        <SshPanel
          {robots}
          {robotsLoading}
          {robotsError}
          {plugins}
          onRefreshRobots={loadRobots}
          onOpenPlugin={openPlugin}
        />
      {:else if activeTab === 'control'}
        <ControlPanel
          {robots}
          {robotsLoading}
          {robotsError}
          {plugins}
          onRefreshRobots={loadRobots}
        />
      {:else if activeTab === 'settings'}
        <SettingsPanel
          overview={updates}
          busy={settingsBusy ?? (checkingPlugins ? 'plugins-check' : null)}
          onToggleCore={(value) => saveUpdateSettings({ core_auto_update: value })}
          onTogglePlugins={(value) => saveUpdateSettings({ plugins_auto_update: value })}
          onToggleNightly={(value) => saveUpdateSettings({ nightly_release: value })}
          onCheckCore={() => runCoreAction('check')}
          onUpdateCore={() => runCoreAction('update')}
          onResetCore={() => runCoreAction('reset')}
          onCheckPlugins={checkPluginUpdates}
        />
      {:else}
        <div class="plugins-layout">
          <aside class="preview-pane">
            <PluginPreview plugin={selected} />
            <form
              class="install"
              onsubmit={(event) => {
                event.preventDefault();
                install();
              }}
            >
              <input
                bind:value={installUrl}
                placeholder="https://github.com/.../plugin.git"
                aria-label="URL репозитория плагина"
              />
              <button type="submit" disabled={installing || !installUrl.trim()}>
                {installing ? 'Установка…' : 'Установить плагин'}
              </button>
            </form>
          </aside>

          <section class="detail-pane">
            {#if selected}
              {#key selected.name}
                <PluginDetail
                  plugin={selected}
                  {busy}
                  onAction={runAction}
                  onOptionsChanged={loadOwnOptions}
                />
              {/key}
            {:else}
              <div class="empty">
                <h2>Выберите плагин</h2>
                <p class="muted">
                  Справа — список установленных плагинов. Настройки генерируются автоматически из
                  <code>options.json</code>.
                </p>
              </div>
            {/if}
          </section>

          <aside class="installed-pane">
            <div class="installed-head">
              <span>Установленные</span>
              <span class="nav-count">{plugins.length}</span>
            </div>
            {#if updateAllCount > 0}
              <button
                type="button"
                class="btn primary update-all-open"
                onclick={() => (updateAllOpen = true)}
              >
                Обновить все ({updateAllCount})
              </button>
            {/if}
            <div class="plugin-cards">
              {#if loading}
                <p class="muted">Загрузка…</p>
              {:else if plugins.length === 0}
                <p class="muted">Плагины не найдены</p>
              {:else}
                {#each plugins as plugin (plugin.name)}
                  <PluginCard
                    {plugin}
                    selected={plugin.name === selectedName}
                    updateStatus={updates?.plugins?.[plugin.name] ?? null}
                    loading={checkingPlugins || !!pluginBusy[plugin.name]}
                    onSelect={() => (selectedName = plugin.name)}
                    onUpdate={() => updatePlugin(plugin.name)}
                    onCheck={() => checkPluginUpdates()}
                  />
                {/each}
              {/if}
            </div>
          </aside>
        </div>
      {/if}
    </main>
  </div>
</div>

{#if selectedConflict}
  <UpdateConflictModal
    conflict={selectedConflict}
    busy={conflictBusy}
    onManual={() => (conflictsDismissed = true)}
    onReset={resetConflict}
  />
{/if}

{#if updateAllOpen}
  <UpdateAllModal
    onClose={() => (updateAllOpen = false)}
    onFinished={async () => {
      await Promise.all([loadUpdates(), refresh(), loadMetrics()]);
    }}
  />
{/if}
