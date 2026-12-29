import type { BleDevice, WifiNetwork } from './api';

export interface RobotSetupSession {
  stepIndex: number;
  stepTitle: string;
  stepNumber: number;
  totalSteps: number;
  devices: BleDevice[];
  selectedDeviceId: number | null;
  networks: WifiNetwork[];
  wifiSsid: string;
  wifiAuthType: number;
  updatedAt: number;
}

const STORAGE_KEY = 'wirepod.robotSetupSession.v1';

export function saveRobotSetupSession(session: RobotSetupSession): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  } catch {
    // localStorage may be unavailable (private mode/quota) — session resume is best-effort
  }
}

export function clearRobotSetupSession(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // localStorage may be unavailable; nothing to clear
  }
}

export function loadRobotSetupSession(): RobotSetupSession | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<RobotSetupSession>;
    if (typeof parsed !== 'object' || parsed === null) return null;
    if (typeof parsed.stepIndex !== 'number' || typeof parsed.updatedAt !== 'number') {
      return null;
    }
    return {
      stepIndex: Math.max(0, Math.floor(parsed.stepIndex)),
      stepTitle: typeof parsed.stepTitle === 'string' ? parsed.stepTitle : 'Настройка робота',
      stepNumber: typeof parsed.stepNumber === 'number' ? parsed.stepNumber : parsed.stepIndex + 1,
      totalSteps: typeof parsed.totalSteps === 'number' ? parsed.totalSteps : 8,
      devices: Array.isArray(parsed.devices) ? parsed.devices : [],
      selectedDeviceId:
        typeof parsed.selectedDeviceId === 'number' ? parsed.selectedDeviceId : null,
      networks: Array.isArray(parsed.networks) ? parsed.networks : [],
      wifiSsid: typeof parsed.wifiSsid === 'string' ? parsed.wifiSsid : '',
      wifiAuthType: typeof parsed.wifiAuthType === 'number' ? parsed.wifiAuthType : 0,
      updatedAt: parsed.updatedAt,
    };
  } catch {
    return null;
  }
}
