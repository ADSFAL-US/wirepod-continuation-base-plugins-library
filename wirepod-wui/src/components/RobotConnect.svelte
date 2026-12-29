<script lang="ts">
  import { untrack } from 'svelte';
  import { api, type BleDevice, type WifiNetwork } from '../lib/api';
  import type { RobotSetupSession } from '../lib/robotSession';

  interface Props {
    onDone: () => void;
    onClose: () => void;
    initialSession?: RobotSetupSession | null;
    onSessionChange?: (session: RobotSetupSession) => void;
  }

  let { onDone, onClose, initialSession = null, onSessionChange }: Props = $props();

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

  function scanWifi() {
    return run(async () => {
      const response = await api.bleWifiScan();
      networks = response.networks;
      if (networks.length > 0 && !networks.some((item) => item.ssid === wifiSsid)) {
        wifiSsid = networks[0].ssid;
        wifiAuthType = networks[0].authtype;
      }
      return `сетей: ${networks.length}`;
    }, false);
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
      <button type="button" class="btn primary" disabled={busy} onclick={() => run(async () => (await api.bleInit()).result)}>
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
        onclick={() => run(async () => (await api.bleConnect(selectedDeviceId as number)).result)}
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
        onclick={() => run(async () => (await api.bleSendPin(pin.trim())).result)}
      >
        {busy ? 'Отправка…' : 'Отправить PIN'}
      </button>
    {:else if step.id === 'wifi_scan'}
      {#if networks.length === 0}
        <button type="button" class="btn primary" disabled={busy} onclick={scanWifi}>
          {busy ? 'Сканирование…' : 'Найти сети Wi-Fi'}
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
        onclick={() =>
          run(async () =>
            (await api.bleWifiConnect(wifiSsid, wifiPassword, wifiAuthType)).result,
          )}
      >
        {busy ? 'Подключение…' : 'Подключить Wi-Fi'}
      </button>
    {:else if step.id === 'auth'}
      <button
        type="button"
        class="btn primary"
        disabled={busy}
        onclick={() => run(async () => (await api.bleAuth()).result)}
      >
        {busy ? 'Авторизация…' : 'Авторизовать робота'}
      </button>
    {:else if step.id === 'onboard'}
      <button
        type="button"
        class="btn primary"
        disabled={busy}
        onclick={() =>
          run(async () => {
            const result = (await api.bleOnboard(false)).result;
            finished = true;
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
    <button type="button" class="btn" onclick={onClose}>Закрыть</button>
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
