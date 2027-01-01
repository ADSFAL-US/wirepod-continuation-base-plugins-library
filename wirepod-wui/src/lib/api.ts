export interface MethodInfo {
  id: string;
  http_method: string;
  path: string;
  description: string;
}

export interface PortInfo {
  container: number;
  host: number;
}

export interface DependenciesInfo {
  required: string[];
  recommends: string[];
  missing_required: string[];
  missing_recommends: string[];
}

export interface OptionField {
  key: string;
  label: string;
  type: 'string' | 'textarea' | 'number' | 'boolean' | 'select';
  default: unknown;
  description: string;
  choices: string[];
  secret: boolean;
  searchable?: boolean;
  choices_source?: { method: string } | null;
  visible_if?: { option: string; meta?: string | null; equals?: unknown } | null;
}

export interface ChoiceOption {
  value: string;
  label: string;
  meta?: Record<string, unknown>;
}

export interface OptionResolution {
  choices: ChoiceOption[] | null;
  visible: boolean;
  error: string | null;
}

export interface RuntimeResources {
  memory_mb: number;
  disk_mb: number;
  network_mb: number;
}

export interface BuildResources {
  memory_mb: number;
  disk_mb: number;
  network_mb: number;
  layers: number;
}

export interface ResourcesInfo {
  runtime: RuntimeResources;
  build: BuildResources;
}

export interface PluginInfo {
  name: string;
  status: string;
  pinned: boolean;
  detail: string;
  error: string | null;
  dependencies: DependenciesInfo;
  methods: MethodInfo[];
  ports: PortInfo[];
  options: OptionField[];
  resources?: ResourcesInfo | null;
}

export interface LibraryPluginInfo {
  name: string;
  description: string;
  installed: boolean;
  has_logo: boolean;
  dependencies: string[];
  recommends: string[];
  commit: string | null;
  resources?: ResourcesInfo | null;
}

export interface DiskMetrics {
  mountpoint?: string;
  device?: string;
  fstype?: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  percent: number;
}

export interface SystemMetrics {
  cpu: {
    percent: number;
    cores: number;
  };
  memory: {
    total_bytes: number;
    used_bytes: number;
    available_bytes: number;
    percent: number;
    wirepod_bytes: number;
    other_bytes: number;
    plugin_estimated_bytes: number;
    predicted_peak_bytes: number;
    predicted_peak_percent: number;
    swap_total_bytes: number;
    swap_used_bytes: number;
    swap_free_bytes: number;
    swap_percent: number;
  };
  disk: DiskMetrics;
  disks?: DiskMetrics[];
  active_builds: number;
  queued_builds: number;
  reserved_build_memory_bytes: number;
}

export interface BulkUpdateStatus {
  status: string;
  total: number;
  completed: number;
  failed: number;
  current: string | null;
  targets: string[];
  active_plugins: string[];
  failed_plugins: string[];
  bytes_total: number;
  bytes_done: number;
  bytes_left: number;
  speed_mbps: number;
  layers_total: number;
  layers_done: number;
  layers_left: number;
  eta_seconds: number | null;
  message: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface UpdateStatus {
  status: string;
  current: string | null;
  latest: string | null;
  last_checked: string | null;
  message: string;
  conflict: boolean;
  conflict_detail: string;
}

export interface UpdateSettings {
  core_auto_update: boolean;
  plugins_auto_update: boolean;
  nightly_release: boolean;
}

export interface ConflictInfo {
  target: string;
  kind: 'core' | 'plugin';
  message: string;
  detail: string;
}

export interface ConflictAction {
  kind: 'core' | 'plugin';
  target: string;
  action: 'reset' | 'manual';
}

export interface UpdatesOverview {
  settings: UpdateSettings;
  core: UpdateStatus;
  plugins: Record<string, UpdateStatus>;
  conflicts: ConflictInfo[];
}

export interface PluginReadme {
  content: string;
}

export interface OptionsResponse {
  schema: OptionField[];
  values: Record<string, unknown>;
}

export interface OptionsResolveResponse extends OptionsResponse {
  fields: Record<string, OptionResolution>;
}

export interface MethodCallResult {
  status_code: number;
  body: unknown;
}

export interface RobotInfo {
  esn: string;
  name: string;
  ip: string;
  status: string;
}

export interface SteeringIntent {
  name: string;
  label: string;
  group: string;
  params_hint?: string;
  documented?: boolean;
}

export interface SteeringAction {
  id: string;
  label: string;
  group: string;
  intent: string;
  param: string;
  documented?: boolean;
  quick?: boolean;
}

export interface SteeringCatalog {
  intents: SteeringIntent[];
  actions: SteeringAction[];
}

export interface RobotVolume {
  ok: boolean;
  esn: string;
  volume: number;
}

export interface RobotEyeColor {
  ok: boolean;
  esn: string;
  hue: number;
  saturation: number;
  custom?: boolean;
  eye_color?: string | null;
}

export interface BleDevice {
  id: number;
  name: string;
  address: string;
}

export interface WifiNetwork {
  ssid: string;
  authtype: number;
}

export interface BleActionResult {
  result: string;
}

export interface RobotNetworkStatus {
  last_seen: string;
  remote_addr: string;
  source: string;
}

export interface SshStatus {
  key_configured: boolean;
  default_robot: string;
  username: string;
  port: number;
  connect_timeout: number;
  command_timeout: number;
}

export interface SshCommandResult {
  ok: boolean;
  esn: string;
  ip: string;
  username: string;
  port: number;
  command: string;
  exit_code: number;
  stdout: string;
  stderr: string;
  duration_ms: number;
  truncated: boolean;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === 'string') {
        detail = payload.detail;
      }
    } catch {
      // non-json error body — keep status line
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

const pluginPath = (name: string) => `/api/plugins/${encodeURIComponent(name)}`;

function methodErrorDetail(body: unknown, fallback: string): string {
  if (typeof body === 'string' && body.trim()) return body;
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  if (body && typeof body === 'object' && 'error' in body) {
    const error = (body as { error?: unknown }).error;
    if (typeof error === 'string' && error.trim()) return error;
    if (error && typeof error === 'object' && 'message' in error) {
      const message = (error as { message?: unknown }).message;
      if (typeof message === 'string' && message.trim()) return message;
    }
  }
  return fallback;
}

async function pluginMethod<T>(
  name: string,
  methodId: string,
  payload: Record<string, unknown> = {},
): Promise<T> {
  const result = await request<MethodCallResult>(
    `${pluginPath(name)}/methods/${encodeURIComponent(methodId)}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
  if (result.status_code >= 400) {
    throw new Error(
      methodErrorDetail(
        result.body,
        `метод ${methodId} плагина ${name} вернул ${result.status_code}`,
      ),
    );
  }
  return result.body as T;
}

export const api = {
  listPlugins: () => request<PluginInfo[]>('/api/plugins'),
  getPlugin: (name: string) => request<PluginInfo>(pluginPath(name)),
  getOptions: (name: string) => request<OptionsResponse>(`${pluginPath(name)}/options`),
  saveOptions: (name: string, values: Record<string, unknown>) =>
    request<OptionsResponse>(`${pluginPath(name)}/options`, {
      method: 'PUT',
      body: JSON.stringify({ values }),
    }),
  resolveOptions: (name: string, values: Record<string, unknown>) =>
    request<OptionsResolveResponse>(`${pluginPath(name)}/options/resolve`, {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  startPlugin: (name: string, rebuild = false) =>
    request<PluginInfo>(`${pluginPath(name)}/start`, {
      method: 'POST',
      body: JSON.stringify({ rebuild }),
    }),
  stopPlugin: (name: string) =>
    request<PluginInfo>(`${pluginPath(name)}/stop`, { method: 'POST', body: '{}' }),
  restartPlugin: (name: string) =>
    request<PluginInfo>(`${pluginPath(name)}/restart`, { method: 'POST', body: '{}' }),
  callMethod: (name: string, methodId: string, payload: Record<string, unknown>) =>
    request<MethodCallResult>(`${pluginPath(name)}/methods/${encodeURIComponent(methodId)}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  installPlugin: (url: string) =>
    request<PluginInfo>('/api/plugins', { method: 'POST', body: JSON.stringify({ url }) }),
  getPluginReadme: (name: string) =>
    request<PluginReadme>(`${pluginPath(name)}/readme`),
  pluginLogoUrl: (name: string) => `${pluginPath(name)}/logo`,
  listLibrary: () => request<LibraryPluginInfo[]>('/api/library'),
  installLibraryPlugin: (name: string) =>
    request<PluginInfo>(`/api/library/${encodeURIComponent(name)}/install`, {
      method: 'POST',
      body: '{}',
    }),
  libraryLogoUrl: (name: string) => `/api/library/${encodeURIComponent(name)}/logo`,
  getSystemMetrics: () => request<SystemMetrics>('/api/system/metrics'),
  getUpdates: () => request<UpdatesOverview>('/api/updates'),
  saveUpdateSettings: (values: Partial<UpdateSettings>) =>
    request<UpdateSettings>('/api/updates/settings', {
      method: 'PUT',
      body: JSON.stringify(values),
    }),
  checkCoreUpdate: () =>
    request<UpdateStatus>('/api/updates/core/check', { method: 'POST', body: '{}' }),
  updateCore: () =>
    request<UpdateStatus>('/api/updates/core/update', { method: 'POST', body: '{}' }),
  resetCoreUpdate: () =>
    request<UpdateStatus>('/api/updates/core/reset', { method: 'POST', body: '{}' }),
  checkPluginUpdates: (signal?: AbortSignal) =>
    request<Record<string, UpdateStatus>>('/api/updates/plugins/check', {
      method: 'POST',
      body: '{}',
      signal,
    }),
  startUpdateAllPlugins: () =>
    request<BulkUpdateStatus>('/api/updates/plugins/update-all', {
      method: 'POST',
      body: '{}',
    }),
  getUpdateAllStatus: () => request<BulkUpdateStatus>('/api/updates/plugins/update-all/status'),
  resolveConflicts: (targets: string[]) =>
    request<BulkUpdateStatus>('/api/updates/conflicts/resolve', {
      method: 'POST',
      body: JSON.stringify({ targets }),
    }),
  updatePlugin: (name: string) =>
    request<UpdateStatus>(`${pluginPath(name)}/update`, { method: 'POST', body: '{}' }),
  resetPluginUpdate: (name: string) =>
    request<UpdateStatus>(`${pluginPath(name)}/update/reset`, {
      method: 'POST',
      body: '{}',
    }),
  listRobots: () => request<RobotInfo[]>('/api/robots'),
  sshStatus: () => pluginMethod<SshStatus>('wirepod-robot-ssh', 'ssh_status', {}),
  sshTest: (esn: string) =>
    pluginMethod<SshCommandResult>('wirepod-robot-ssh', 'test_connection', { esn }),
  sshExec: (esn: string, command: string, timeout: number | null = null) =>
    pluginMethod<SshCommandResult>('wirepod-robot-ssh', 'exec_command', {
      esn,
      command,
      timeout,
    }),
  disconnectRobot: (esn: string) =>
    request<{ esn: string; disconnected: boolean }>(
      `/api/robots/${encodeURIComponent(esn)}`,
      { method: 'DELETE' },
    ),
  getSteeringCatalog: () => pluginMethod<SteeringCatalog>('wirepod-steering-wheel', 'intents'),
  getRobotVolume: (esn: string) =>
    pluginMethod<RobotVolume>('wirepod-steering-wheel', 'volume', { esn }),
  getRobotEyeColor: (esn: string) =>
    pluginMethod<RobotEyeColor>('wirepod-steering-wheel', 'eye_color_current', { esn }),
  setRobotEyeColor: (esn: string, hue: number, saturation: number) =>
    pluginMethod<RobotEyeColor>('wirepod-steering-wheel', 'set_eye_color', {
      esn,
      hue,
      saturation,
    }),
  sendRobotIntent: (esn: string, intent: string, param = '') =>
    pluginMethod<Record<string, unknown>>('wirepod-steering-wheel', 'send_intent', {
      esn,
      intent,
      param,
    }),
  connectRobot: () => request<unknown>('/api/robots/connect', { method: 'POST', body: '{}' }),
  bleInit: () =>
    request<BleActionResult>('/api/robots/ble/init', { method: 'POST', body: '{}' }),
  bleDisconnect: () =>
    request<BleActionResult>('/api/robots/ble/disconnect', { method: 'POST', body: '{}' }),
  bleScan: () =>
    request<{ devices: BleDevice[] }>('/api/robots/ble/scan', { method: 'POST', body: '{}' }),
  bleConnect: (id: number) =>
    request<BleActionResult>('/api/robots/ble/connect', {
      method: 'POST',
      body: JSON.stringify({ id }),
    }),
  bleSendPin: (pin: string) =>
    request<BleActionResult>('/api/robots/ble/send-pin', {
      method: 'POST',
      body: JSON.stringify({ pin }),
    }),
  bleWifiScan: () =>
    request<{ networks: WifiNetwork[] }>('/api/robots/ble/wifi-scan'),
  bleWifiConnect: (ssid: string, password: string, authType: number) =>
    request<BleActionResult>('/api/robots/ble/connect-wifi', {
      method: 'POST',
      body: JSON.stringify({ ssid, password, auth_type: authType }),
    }),
  bleAuth: () =>
    request<BleActionResult>('/api/robots/ble/auth', { method: 'POST', body: '{}' }),
  bleWifiStatus: () => request<BleActionResult>('/api/robots/ble/wifi-status'),
  bleNetworkStatus: () => request<RobotNetworkStatus>('/api/robots/ble/network-status'),
  bleResetOnboarding: () =>
    request<BleActionResult>('/api/robots/ble/reset-onboarding', {
      method: 'POST',
      body: '{}',
    }),
  bleOnboard: (withAnim = false) =>
    request<BleActionResult>('/api/robots/ble/onboard', {
      method: 'POST',
      body: JSON.stringify({ with_anim: withAnim }),
    }),
};
