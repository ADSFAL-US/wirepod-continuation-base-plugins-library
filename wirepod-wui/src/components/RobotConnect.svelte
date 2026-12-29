<script lang="ts">
  import { untrack } from 'svelte';
  import {
    api,
    type BleDevice,
    type RobotNetworkStatus,
    type WifiNetwork,
  } from '../lib/api';
  import type { RobotSetupSession } from '../lib/robotSession';

  interface Props {
    onDone: () => void;
    onClose: () => void;
    initialSession?: RobotSetupSession | null;
    onSessionChange?: (session: RobotSetupSession) => void;
    onSessionEnd?: () => void;
  }

  let {
    onDone,
    onClose,
    initialSession = null,
    onSessionChange,
    onSessionEnd,
  }: Props = $props();

  type StepId =
    | 'init'
    | 'scan'
    | 'connect'
    | 'pin'
    | 'wifi_scan'
    | 'wifi_connect'
    | 'auth'
    | 'onboard';

  const steps: { id: StepId; title: string; hint: string }[] = [
    {
      id: 'init',
      title: 'Инициализация BLE',
      hint: 'Сервер включит Bluetooth-адаптер и подготовится к поиску робота. Робот должен быть включён и находиться рядом.',
    },
    {
      id: 'scan',
      title: 'Поиск робота',
      hint: 'Запустите сканирование и выберите Vector из списка найденных устройств.',
    },
    {
      id: 'connect',
      title: 'Подключение по BLE',
      hint: 'Установите соединение с выбранным роботом.',
    },
    {
      id: 'pin',
      title: 'PIN с экрана робота',
      hint: 'Робот покажет PIN на экране — введите его и отправьте.',
    },
    {
      id: 'wifi_scan',
      title: 'Поиск сетей Wi-Fi',
      hint: 'Робот просканирует сети вокруг себя. Выберите вашу сеть.',
    },
    {
      id: 'wifi_connect',
      title: 'Подключение к Wi-Fi',
      hint: 'Введите пароль от выбранной сети, и робот подключится к ней.',
    },
    {
      id: 'auth',
      title: 'Авторизация робота',
      hint: 'Робот получит сертификаты и будет привязан к этому серверу.',
    },
    {
      id: 'onboard',
      title: 'Завершение onboarding',
      hint: 'Финальный шаг: робот завершит первичную настройку и перейдёт на сервер.',
    },
  ];

  const initial = untrack(() => initialSession);
  let stepIndex = $state(
    Math.min(Math.max(0, initial?.stepIndex ?? 0), steps.length - 1),
  );
  let busy = $state(false);
  let error = $state<string | null>(null);
  let finished = $state(false);

  let devices = $state<BleDevice[]>(initial?.devices ?? []);
  let selectedDeviceId = $state<number | null>(initial?.selectedDeviceId ?? null);
  let pin = $state('');
  let networks = $state<WifiNetwork[]>(initial?.networks ?? []);
  let wifiSsid = $state(initial?.wifiSsid ?? '');
  let wifiPassword = $state('');
  let wifiAuthType = $state(initial?.wifiAuthType ?? 0);
  let wifiScanned = $state(false);
  let networkStatus = $state<RobotNetworkStatus | null>(null);
  let networkStatusChecked = $state(false);

  function formatContactTime(value: string): string {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString('ru-RU');
  }

  $effect(() => {
    let cancelled = false;
    const refreshStatus = async () => {
      try {
        const status = await api.bleNetworkStatus();
        if (!cancelled) {
          networkStatus = status;
          networkStatusChecked = true;
        }
      } catch {
        if (!cancelled) networkStatusChecked = true;
      }
    };
    void refreshStatus();
    const timer = window.setInterval(() => {
      void refreshStatus();
    }, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  });

  let step = $derived(steps[stepIndex]);
  let progress = $derived(Math.min(100, Math.round(((stepIndex + 1) / steps.length) * 100)));
  let selectedDevice = $derived(
    devices.find((device) => device.id === selectedDeviceId) ?? null,
  );

  $effect(() => {
    if (finished) return;
    const session: RobotSetupSession = {
      stepIndex,
      stepTitle: step.title,
      stepNumber: stepIndex + 1,
      totalSteps: steps.length,
      devices: [...devices],
      selectedDeviceId,
      networks: [...networks],
      wifiSsid,
      wifiAuthType,
      updatedAt: Date.now(),
    };
    untrack(() => onSessionChange?.(session));
  });

  async function run(action: () => Promise<string>, advance = true): Promise<void> {
    busy = true;
    error = null;
    try {
      await action();
      if (advance) {
        stepIndex = Math.min(stepIndex + 1, steps.length - 1);
      }
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      busy = false;
    }
  }

  function scanDevices() {
    return run(async () => {
      const response = await api.bleScan();
      devices = response.devices;
      if (devices.length > 0 && selectedDeviceId === null) {
        selectedDeviceId = devices[0].id;
      }
      return `найдено ${devices.length}`;
    }, false);
  }

  async function resetWizardToScan() {
    await api.bleDisconnect();
    await api.bleInit();
    devices = [];
    selectedDeviceId = null;
    pin = '';
    networks = [];
    wifiSsid = '';
    wifiPassword = '';
    wifiAuthType = 0;
    wifiScanned = false;
    stepIndex = steps.findIndex((item) => item.id === 'scan');
  }

  async function startOver() {
    busy = true;
    error = null;
    try {
      await resetWizardToScan();
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      busy = false;
    }
  }

  async function initializeBle() {
    busy = true;
    error = null;
    try {
      // Drop any stale BLE client/connection left from a previous setup or browser tab.
      await api.bleDisconnect();
      await api.bleInit();
      stepIndex = Math.min(stepIndex + 1, steps.length - 1);
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      busy = false;
    }
  }

  async function connectDevice() {
    if (selectedDeviceId === null) return;
    busy = true;
    error = null;
    try {
      await api.bleConnect(selectedDeviceId);
      stepIndex = Math.min(stepIndex + 1, steps.length - 1);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause);
      try {
        await resetWizardToScan();
      } catch {
        // keep the original connect error below
      }
      error = `Не удалось подключиться к роботу: ${message}. BLE сброшен — найдите робота заново.`;
    } finally {
      busy = false;
    }
  }

  async function resetRobotOnboarding() {
    if (
      !window.confirm(
        'Сбросить onboarding робота и начать привязку заново? Пользовательские данные не стираются.',
      )
    ) {
      return;
    }
    busy = true;
    error = null;
    try {
      await api.bleResetOnboarding();
      await resetWizardToScan();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause);
      error = message.includes('authorized bluetooth connection')
        ? 'Сброс onboarding по BLE доступен только после успешной авторизации робота. Если авторизация не проходит, верните робота в onboarding вручную через меню REONBOARD на роботе или сбросьте user data.'
        : message;
    } finally {
      busy = false;
    }
  }

  async function scanWifi() {
    busy = true;
    error = null;
    try {
      const response = await api.bleWifiScan();
      const seen = new Set<string>();
      networks = (response.networks ?? []).filter((item) => {
        if (!item.ssid || seen.has(item.ssid)) return false;
        seen.add(item.ssid);
        return true;
      });
      wifiScanned = true;
      if (networks.length > 0 && !networks.some((item) => item.ssid === wifiSsid)) {
        wifiSsid = networks[0].ssid;
        wifiAuthType = networks[0].authtype;
      }
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause);
      try {
        await resetWizardToScan();
      } catch {
        // keep the original Wi-Fi scan error below
      }
      error = `Ошибка сканирования Wi-Fi: ${message}. BLE-соединение сброшено — подключитесь к роботу заново.`;
    } finally {
      busy = false;
    }
  }

  async function submitPin() {
    busy = true;
    error = null;
    try {
      const response = await api.bleSendPin(pin.trim());
      if (
        response.result.includes('incorrect pin') ||
        response.result.includes('length of pin')
      ) {
        await resetWizardToScan();
        error = 'Неверный PIN. Подключитесь к роботу заново.';
        return;
      }
      let wifiConnected = false;
      try {
        const wifiStatus = await api.bleWifiStatus();
        wifiConnected = wifiStatus.result.trim() === '1';
      } catch (cause) {
        const message = cause instanceof Error ? cause.message : String(cause);
        await resetWizardToScan();
        error = `Не удалось получить статус Wi-Fi: ${message}. BLE сброшен — подключитесь к роботу заново.`;
        return;
      }
      const nextStep = wifiConnected ? 'auth' : 'wifi_scan';
      stepIndex = steps.findIndex((item) => item.id === nextStep);
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      busy = false;
    }
  }

  function authErrorMessage(message: string): string {
    const normalized = message.toLowerCase();
    if (
      normalized.includes('authenticat') ||
      normalized.includes('authorization failed') ||
      normalized.includes('authorized bluetooth connection')
    ) {
      return 'Робот не смог авторизоваться через wirepod. Проверьте: 1) на роботе прошивка escape-pod (ep), а не стоковая; 2) робот и сервер в одной сети 2.4 ГГц без AP isolation; 3) escapepod.local резолвится в сервер и открывается с телефона/ПК; 4) включены mDNS/multicast и работает плагин wirepod-mdns. Если не помогает — верните робота в onboarding через REONBOARD в меню на роботе.';
    }
    return message;
  }

  async function authorizeRobot() {
    busy = true;
    error = null;
    try {
      const result = await api.bleAuth();
      if (result.result.toLowerCase().includes('error')) {
        error = authErrorMessage(result.result);
        return;
      }
      stepIndex = Math.min(stepIndex + 1, steps.length - 1);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause);
      error = authErrorMessage(message);
    } finally {
      busy = false;
    }
  }

  async function connectWifi() {
    busy = true;
    error = null;
    try {
      const response = await api.bleWifiConnect(wifiSsid, wifiPassword, wifiAuthType);
      const result = response.result.trim();
      const normalized = result.toLowerCase();
      if (
        normalized.includes('255') ||
        normalized.includes('success') ||
        normalized.includes('done')
      ) {
        stepIndex = Math.min(stepIndex + 1, steps.length - 1);
      } else {
        error = `Не удалось подключиться к Wi-Fi: ${result || 'неизвестный ответ робота'}. Проверьте пароль и повторите.`;
      }
    } catch (cause) {
      error = cause instanceof Error ? cause.message : String(cause);
    } finally {
      busy = false;
    }
  }

  function onWifiSelect(event: Event) {
    wifiSsid = event.currentTarget.value;
    const network = networks.find((item) => item.ssid === wifiSsid);
    wifiAuthType = network?.authtype ?? 0;
  }

  function next() {
    error = null;
    stepIndex = Math.min(stepIndex + 1, steps.length - 1);
  }

  function back() {
    error = null;
    if (stepIndex > 0) {
      stepIndex -= 1;
    }
  }
</script>

{#if finished}
  <div class="wizard-done">
    <div class="wizard-badge" aria-hidden="true">✓</div>
    <h2 style="margin: 8px 0 4px;">Робот подключён</h2>
    <p class="muted" style="margin-top: 0;">
      Робот завершил onboarding и должен появиться в списке активных роботов.
    </p>
    <div class="form-footer">
      <button type="button" class="btn primary" onclick={onDone}>Готово</button>
    </div>
  </div>
{:else}
  <div class="wizard-head">
    <span class="wizard-progress">Шаг {stepIndex + 1} из {steps.length}</span>
    <div class="wizard-bar" aria-hidden="true">
      <span style="width: {progress}%"></span>
    </div>
  </div>

  <h2 style="margin: 6px 0 4px;">{step.title}</h2>
  <p class="muted" style="margin-top: 0;">{step.hint}</p>

  {#if error}
    <div class="banner error" role="alert" style="margin: 12px 0;">{error}</div>
  {/if}

  <div class="wizard-body">
    {#if step.id === 'init'}
      <button type="button" class="btn primary" disabled={busy} onclick={initializeBle}>
        {busy ? 'Инициализация…' : 'Инициализировать BLE'}
      </button>
    {:else if step.id === 'scan'}
      {#if devices.length === 0}
        <button type="button" class="btn primary" disabled={busy} onclick={scanDevices}>
          {busy ? 'Поиск…' : 'Найти роботов'}
        </button>
      {:else}
        <label class="wizard-label" for="ble-device">Найденные роботы</label>
        <select
          id="ble-device"
          value={selectedDeviceId === null ? '' : String(selectedDeviceId)}
          onchange={(event) => (selectedDeviceId = Number(event.currentTarget.value))}
        >
          {#each devices as device (device.id)}
            <option value={String(device.id)}>{device.name} ({device.address})</option>
          {/each}
        </select>
        <button type="button" class="btn" disabled={busy} onclick={scanDevices}>
          {busy ? 'Поиск…' : 'Искать заново'}
        </button>
      {/if}
    {:else if step.id === 'connect'}
      <p class="wizard-selected">
        {selectedDevice ? `${selectedDevice.name} (${selectedDevice.address})` : 'Робот не выбран'}
      </p>
      <button
        type="button"
        class="btn primary"
        disabled={busy || selectedDeviceId === null}
        onclick={connectDevice}
      >
        {busy ? 'Подключение…' : 'Подключиться'}
      </button>
    {:else if step.id === 'pin'}
      <label class="wizard-label" for="ble-pin">PIN с экрана робота</label>
      <input
        id="ble-pin"
        type="text"
        inputmode="numeric"
        bind:value={pin}
        placeholder="123456"
        onkeydown={(event) => event.stopPropagation()}
      />
      <button
        type="button"
        class="btn primary"
        disabled={busy || !pin.trim()}
        onclick={submitPin}
      >
        {busy ? 'Отправка…' : 'Отправить PIN'}
      </button>
    {:else if step.id === 'wifi_scan'}
      {#if networks.length === 0}
        {#if wifiScanned}
          <p class="muted" style="margin: 0;">
            Сети Wi-Fi не найдены. Убедитесь, что робот находится рядом с роутером (2.4 ГГц), и
            попробуйте ещё раз.
          </p>
        {/if}
        <button type="button" class="btn primary" disabled={busy} onclick={scanWifi}>
          {busy ? 'Сканирование…' : wifiScanned ? 'Искать снова' : 'Найти сети Wi-Fi'}
        </button>
      {:else}
        <label class="wizard-label" for="ble-wifi">Сеть Wi-Fi</label>
        <select id="ble-wifi" value={wifiSsid} onchange={onWifiSelect}>
          {#each networks as network (network.ssid)}
            <option value={network.ssid}>{network.ssid}</option>
          {/each}
        </select>
        <button type="button" class="btn" disabled={busy} onclick={scanWifi}>
          {busy ? 'Сканирование…' : 'Искать заново'}
        </button>
      {/if}
    {:else if step.id === 'wifi_connect'}
      <p class="wizard-selected">Сеть: {wifiSsid || 'не выбрана'}</p>
      <label class="wizard-label" for="ble-wifi-password">Пароль Wi-Fi</label>
      <input
        id="ble-wifi-password"
        type="password"
        bind:value={wifiPassword}
        placeholder="Пароль Wi-Fi"
        onkeydown={(event) => event.stopPropagation()}
      />
      <button
        type="button"
        class="btn primary"
        disabled={busy || !wifiSsid}
        onclick={connectWifi}
      >
        {busy ? 'Подключение…' : 'Подключить Wi-Fi'}
      </button>
    {:else if step.id === 'auth'}
      <button
        type="button"
        class="btn primary"
        disabled={busy}
        onclick={authorizeRobot}
      >
        {busy ? 'Авторизация…' : 'Авторизовать робота'}
      </button>
      <p class="muted" style="margin: 4px 0 0; font-size: 0.82rem;">
        Если авторизация не проходит: проверьте прошивку escape-pod (ep), что робот в одной сети с
        сервером (2.4 ГГц, без AP isolation), что escapepod.local резолвится в сервер и работает
        плагин wirepod-mdns. Если робот застрял в onboarding — верните его туда через меню
        REONBOARD (двойное нажатие кнопки → выбрать ковшом).
      </p>
      <div class="network-status {networkStatus?.last_seen ? 'seen' : ''}">
        <span class="dot {networkStatus?.last_seen ? 'running' : ''}"></span>
        <div>
          {#if networkStatus?.last_seen}
            <strong>Сервер видит обращения от робота</strong>
            <small>
              последний контакт: {formatContactTime(networkStatus.last_seen)} ·
              {networkStatus.source} · {networkStatus.remote_addr}
            </small>
          {:else if !networkStatusChecked}
            <strong>Проверка связи с роботом…</strong>
          {:else}
            <strong>Сервер пока не получал обращений от робота</strong>
            <small>
              Если после нажатия «Авторизовать робота» контакт не появляется — робот не может
              достучаться до escapepod.local (mDNS/DNS или сеть).
            </small>
          {/if}
        </div>
      </div>
    {:else if step.id === 'onboard'}
      <button
        type="button"
        class="btn primary"
        disabled={busy}
        onclick={() =>
          run(async () => {
            const result = (await api.bleOnboard(false)).result;
            finished = true;
            onSessionEnd?.();
            return result;
          })}
      >
        {busy ? 'Завершение…' : 'Завершить onboarding'}
      </button>
    {/if}
  </div>

  <div class="form-footer">
    {#if stepIndex > 0}
      <button type="button" class="btn" disabled={busy} onclick={back}>Назад</button>
    {/if}
    {#if step.id === 'scan' && devices.length > 0}
      <button
        type="button"
        class="btn primary"
        disabled={busy || selectedDeviceId === null}
        onclick={next}
      >
        Далее
      </button>
    {:else if step.id === 'wifi_scan' && networks.length > 0}
      <button
        type="button"
        class="btn primary"
        disabled={busy || !wifiSsid}
        onclick={next}
      >
        Далее
      </button>
    {/if}
    {#if stepIndex > 0}
      <button type="button" class="btn" disabled={busy} onclick={startOver}>
        Начать заново
      </button>
    {/if}
    {#if step.id === 'onboard'}
      <button type="button" class="btn danger" disabled={busy} onclick={resetRobotOnboarding}>
        Сбросить onboarding
      </button>
    {/if}
    <button type="button" class="btn" onclick={onClose}>Свернуть</button>
  </div>
{/if}

<style>
  .wizard-head {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .wizard-progress {
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }

  .wizard-bar {
    height: 5px;
    border-radius: 999px;
    background: var(--bg-soft);
    border: 1px solid var(--border);
    overflow: hidden;
  }

  .wizard-bar span {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 0.2s ease;
  }

  .wizard-body {
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-top: 14px;
  }

  .wizard-label {
    font-size: 0.85rem;
    color: var(--muted);
  }

  .wizard-body input,
  .wizard-body select {
    width: 100%;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-soft);
    padding: 9px 11px;
  }

  .wizard-selected {
    margin: 0;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-soft);
    font-weight: 600;
  }

  .wizard-done {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .form-footer {
    flex-wrap: wrap;
  }

  .network-status {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    margin-top: 8px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-soft);
    font-size: 0.82rem;
  }

  .network-status .dot {
    margin-top: 4px;
  }

  .network-status div {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }

  .network-status small {
    color: var(--muted);
    word-break: break-word;
  }

  .network-status.seen {
    border-color: color-mix(in srgb, var(--ok) 45%, var(--border));
  }

  .wizard-badge {
    width: 44px;
    height: 44px;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 50%;
    background: color-mix(in srgb, var(--ok) 20%, transparent);
    color: var(--ok);
    font-size: 1.4rem;
    font-weight: 700;
  }
</style>
