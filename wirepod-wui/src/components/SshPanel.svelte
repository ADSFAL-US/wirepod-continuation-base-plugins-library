<script lang="ts">
  import { untrack } from 'svelte';
  import {
    api,
    type PluginInfo,
    type RobotInfo,
    type SshCommandResult,
    type SshStatus,
  } from '../lib/api';

  interface Props {
    robots: RobotInfo[];
    robotsLoading: boolean;
    robotsError: string | null;
    plugins: PluginInfo[];
    onRefreshRobots: () => void | Promise<void>;
    onOpenPlugin: (name: string) => void;
  }

  let {
    robots,
    robotsLoading,
    robotsError,
    plugins,
    onRefreshRobots,
    onOpenPlugin,
  }: Props = $props();

  const PLUGIN = 'wirepod-robot-ssh';
  const quickCommands = ['uname -a', 'df -h', 'ls -la /data/data', 'ps'];

  let selectedEsn = $state('');
  let command = $state('uname -a');
  let status = $state<SshStatus | null>(null);
  let statusLoading = $state(false);
  let result = $state<SshCommandResult | null>(null);
  let error = $state<string | null>(null);
  let running = $state(false);
  let testing = $state(false);

  let plugin = $derived(plugins.find((item) => item.name === PLUGIN) ?? null);
  let pluginRunning = $derived(plugin?.status === 'running');
  let busy = $derived(running || testing);
  let selectedRobot = $derived(robots.find((robot) => robot.esn === selectedEsn) ?? null);

  $effect(() => {
    if (!pluginRunning) {
      status = null;
      return;
    }
    untrack(() => {
      void refreshStatus();
    });
  });

  $effect(() => {
    if (robots.length === 0) {
      if (selectedEsn) selectedEsn = '';
      return;
    }
    if (selectedEsn && robots.some((robot) => robot.esn === selectedEsn)) {
      return;
    }
    const preferred = status?.default_robot
      ? robots.find((robot) => robot.esn === status?.default_robot)
      : null;
    const fallback =
      preferred ??
      robots.find((robot) => robot.status === 'active') ??
      robots[0];
    selectedEsn = fallback.esn;
  });

  async function refreshStatus() {
    if (statusLoading) return;
    statusLoading = true;
    try {
      status = await api.sshStatus();
      error = null;
    } catch (cause) {
      status = null;
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      statusLoading = false;
    }
  }

  async function testConnection() {
    if (!pluginRunning || busy) return;
    testing = true;
    error = null;
    result = null;
    try {
      result = await api.sshTest(selectedEsn);
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      testing = false;
    }
  }

  async function runCommand(text = command) {
    if (!pluginRunning || busy) return;
    const value = text.trim();
    if (!value) return;
    running = true;
    error = null;
    result = null;
    try {
      result = await api.sshExec(selectedEsn, value);
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      running = false;
    }
  }

  function runQuick(text: string) {
    command = text;
    void runCommand(text);
  }
</script>

<section class="overview ssh-panel">
  <section class="card">
    <div class="detail-head">
      <div>
        <h2>SSH-доступ к роботу</h2>
        <p class="muted" style="margin: 4px 0 0;">
          Подключение по SSH через плагин <code>{PLUGIN}</code>. IP робота берётся из ядра по ESN.
        </p>
      </div>
      <div class="actions" style="margin-top: 0;">
        <button
          type="button"
          class="btn"
          disabled={robotsLoading || busy}
          onclick={onRefreshRobots}
        >
          {robotsLoading ? 'Обновление…' : 'Обновить роботов'}
        </button>
        <button
          type="button"
          class="btn"
          disabled={!pluginRunning || statusLoading}
          onclick={refreshStatus}
        >
          {statusLoading ? 'Проверка…' : 'Обновить статус'}
        </button>
      </div>
    </div>

    {#if !plugin}
      <div class="banner error" role="alert" style="margin: 14px 0 0;">
        Плагин {PLUGIN} не установлен. Установите его из базовой библиотеки.
      </div>
    {:else if !pluginRunning}
      <div class="banner error" role="alert" style="margin: 14px 0 0;">
        Плагин {PLUGIN} не запущен (статус: {plugin.status}).
        <button
          type="button"
          class="btn"
          style="margin-left: 10px; padding: 5px 10px;"
          onclick={() => onOpenPlugin(PLUGIN)}
        >
          Открыть плагин
        </button>
      </div>
    {:else if status && !status.key_configured}
      <div class="banner error" role="alert" style="margin: 14px 0 0;">
        SSH-ключ не задан. Откройте настройки плагина {PLUGIN} и вставьте приватный ключ.
        <button
          type="button"
          class="btn"
          style="margin-left: 10px; padding: 5px 10px;"
          onclick={() => onOpenPlugin(PLUGIN)}
        >
          Открыть настройки
        </button>
      </div>
    {/if}

    {#if status}
      <div class="kv ssh-kv">
        <div class="kv-row">
          <span class="muted">Ключ:</span>
          <span class="tag {status.key_configured ? '' : 'missing'}">
            {status.key_configured ? 'задан' : 'не задан'}
          </span>
        </div>
        <div class="kv-row">
          <span class="muted">Пользователь и порт:</span>
          <span>{status.username}@{status.port}</span>
        </div>
        <div class="kv-row">
          <span class="muted">Робот по умолчанию:</span>
          <span>{status.default_robot || 'первый активный'}</span>
        </div>
        <div class="kv-row">
          <span class="muted">Таймауты:</span>
          <span>
            подключение {status.connect_timeout} с · команда {status.command_timeout} с
          </span>
        </div>
      </div>
    {/if}
  </section>

  <section class="card">
    <h3 class="section-title">Команда</h3>
    {#if robotsError}
      <div class="banner error" role="alert" style="margin: 0 0 12px;">{robotsError}</div>
    {/if}
    <div class="ssh-form">
      <div class="field">
        <label for="ssh-robot">Робот</label>
        {#if robotsLoading}
          <p class="muted" style="margin: 0;">Загрузка роботов…</p>
        {:else if robots.length === 0}
          <p class="muted" style="margin: 0;">
            Роботы не найдены. Сначала подключите робота во вкладке «Роботы».
          </p>
        {:else}
          <select
            id="ssh-robot"
            value={selectedEsn}
            onchange={(event) => (selectedEsn = event.currentTarget.value)}
          >
            {#each robots as robot (robot.esn)}
              <option value={robot.esn}>
                {robot.name || robot.esn} ({robot.esn}){robot.ip ? ` · ${robot.ip}` : ''} · {robot.status}
              </option>
            {/each}
          </select>
        {/if}
      </div>

      <div class="field">
        <label for="ssh-command">Команда на роботе</label>
        <textarea
          id="ssh-command"
          class="ssh-command"
          rows="4"
          spellcheck="false"
          bind:value={command}
          onkeydown={(event) => {
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
              event.preventDefault();
              void runCommand();
            }
          }}
        ></textarea>
        <small>Ctrl+Enter — выполнить. Вывод ограничен 256 КБ на поток.</small>
      </div>

      <div class="ssh-quick">
        {#each quickCommands as item (item)}
          <button
            type="button"
            class="btn"
            disabled={!pluginRunning || busy || robots.length === 0}
            onclick={() => runQuick(item)}
          >
            {item}
          </button>
        {/each}
      </div>

      <div class="actions" style="margin-top: 0;">
        <button
          type="button"
          class="btn"
          disabled={!pluginRunning || busy || !selectedEsn}
          onclick={testConnection}
        >
          {testing ? 'Проверка…' : 'Проверить подключение'}
        </button>
        <button
          type="button"
          class="btn primary"
          disabled={!pluginRunning || busy || !selectedEsn || !command.trim()}
          onclick={() => runCommand()}
        >
          {running ? 'Выполнение…' : 'Выполнить'}
        </button>
        {#if selectedRobot}
          <span class="muted ssh-target">
            {selectedRobot.name || selectedRobot.esn} · {selectedRobot.esn}
            {selectedRobot.ip ? ` · ${selectedRobot.ip}` : ''}
          </span>
        {/if}
      </div>

      {#if error}
        <div class="banner error" role="alert" style="margin: 12px 0 0;">{error}</div>
      {/if}
    </div>

    {#if result}
      <div class="ssh-result">
        <div class="ssh-result-head">
          <strong>{result.command}</strong>
          <span class="tag {result.ok ? '' : 'missing'}">
            exit {result.exit_code}
          </span>
          <span class="muted">
            {result.username}@{result.ip}:{result.port} · {result.esn} · {result.duration_ms} мс
          </span>
          {#if result.truncated}
            <span class="tag warn">вывод обрезан</span>
          {/if}
        </div>
        {#if result.stdout}
          <pre class="ssh-output">{result.stdout}</pre>
        {/if}
        {#if result.stderr}
          <pre class="ssh-output ssh-stderr">{result.stderr}</pre>
        {/if}
        {#if !result.stdout && !result.stderr}
          <p class="muted" style="margin: 0;">Команда не вернула вывод.</p>
        {/if}
      </div>
    {/if}
  </section>
</section>

<style>
  .ssh-kv {
    margin-top: 14px;
  }

  .ssh-form {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .ssh-command {
    width: 100%;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-soft);
    padding: 9px 11px;
    outline: none;
    min-height: 96px;
    resize: vertical;
    font-family: Consolas, Menlo, monospace;
    font-size: 0.88rem;
  }

  .ssh-command:focus {
    border-color: var(--accent);
  }

  .ssh-quick {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .ssh-quick .btn {
    padding: 6px 10px;
    font-family: Consolas, Menlo, monospace;
    font-size: 0.82rem;
  }

  .ssh-target {
    margin-left: auto;
    font-size: 0.85rem;
  }

  .ssh-result {
    margin-top: 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .ssh-result-head {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }

  .ssh-result-head .muted {
    font-size: 0.82rem;
  }

  .ssh-output {
    margin: 0;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-soft);
    max-height: 420px;
    overflow: auto;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-family: Consolas, Menlo, monospace;
    font-size: 0.85rem;
  }

  .ssh-stderr {
    border-color: color-mix(in srgb, var(--err) 55%, var(--border));
    color: var(--err);
  }
</style>
