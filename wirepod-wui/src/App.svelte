<script lang="ts">
  import { onMount } from 'svelte';
  import PluginDetail from './components/PluginDetail.svelte';
  import RobotConnect from './components/RobotConnect.svelte';
  import RobotGuide from './components/RobotGuide.svelte';
  import { api, type PluginInfo, type RobotInfo } from './lib/api';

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

  let activeTab = $state<'overview' | 'plugins' | 'robots'>('overview');
  let selected = $derived(plugins.find((plugin) => plugin.name === selectedName) ?? null);
  let runningCount = $derived(plugins.filter((plugin) => plugin.status === 'running').length);
  let errorCount = $derived(plugins.filter((plugin) => plugin.status === 'error').length);
  let robots = $state<RobotInfo[]>([]);
  let robotsLoading = $state(false);
  let robotsError = $state<string | null>(null);
  let connectOpen = $state(false);
  let guideDone = $state(false);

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
    await loadRobots();
  }

  function openConnect() {
    connectOpen = true;
    guideDone = false;
  }

  function closeConnect() {
    connectOpen = false;
  }

  async function finishConnect() {
    connectOpen = false;
    await loadRobots();
  }

  async function refresh() {
    try {
      plugins = await api.listPlugins();
      error = null;
      lastUpdated = new Date().toLocaleTimeString('ru-RU');
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      loading = false;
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
    try {
      const info = await api.installPlugin(url);
      installUrl = '';
      selectedName = info.name;
      await refresh();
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
    const interval = Math.max(1, refreshInterval) * 1000;
    const timer = window.setInterval(refresh, interval);
    return () => window.clearInterval(timer);
  });

  onMount(async () => {
    await loadOwnOptions();
    await refresh();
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
        onclick={() => (activeTab = 'plugins')}
      >
        <span class="nav-icon" aria-hidden="true">⬡</span>
        Плагины
        <span class="nav-count">{plugins.length}</span>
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
            <button type="button" class="btn primary" onclick={() => (activeTab = 'plugins')}>
              Перейти к плагинам
            </button>
          </section>
        </section>
      {:else if activeTab === 'robots'}
        <section class="overview">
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
                  </div>
                {/each}
              </div>
            {/if}
          </section>
        </section>

        {#if connectOpen}
          <div
            class="modal-backdrop"
            role="presentation"
            tabindex="-1"
            onclick={closeConnect}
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
                <RobotConnect onDone={finishConnect} onClose={closeConnect} />
              {:else}
                <RobotGuide onDone={() => (guideDone = true)} />
                <div class="form-footer">
                  <button type="button" class="btn" onclick={closeConnect}>Закрыть</button>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      {:else}
        <div class="plugins-layout">
          <aside class="sidebar">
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

            <div class="list">
              {#if loading}
                <p class="muted">Загрузка…</p>
              {:else if plugins.length === 0}
                <p class="muted">Плагины не найдены</p>
              {:else}
                {#each plugins as plugin (plugin.name)}
                  <button
                    type="button"
                    class="plugin-item {plugin.name === selectedName ? 'active' : ''}"
                    onclick={() => (selectedName = plugin.name)}
                  >
                    <span class="dot {plugin.status}"></span>
                    <span class="plugin-item-text">
                      <strong>{plugin.name}</strong>
                      <small>{plugin.status}</small>
                    </span>
                  </button>
                {/each}
              {/if}
            </div>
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
                  Слева — список установленных плагинов. Настройки генерируются автоматически из
                  <code>options.json</code>.
                </p>
              </div>
            {/if}
          </section>
        </div>
      {/if}
    </main>
  </div>
</div>
