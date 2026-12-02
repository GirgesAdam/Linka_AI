/**
 * Persistent UI intent only. PostgreSQL idempotency and account locks are the
 * financial guarantee; this browser record preserves the exact request across
 * reloads, navigation and tabs so the same intent can be replayed.
 */
export type VaultIntent = {
  version: 1;
  scope: string;
  operation: string;
  createdAt: string;
  fields: [string, string][];
};

const PREFIX = "linka:vault-intent:v1:";
const CHANGE_EVENT = "linka:vault-intent-change";

function keyFor(scope: string) {
  return PREFIX + encodeURIComponent(scope);
}

function browserStorage(): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function emitChange(scope: string) {
  if (typeof window === "undefined") return;
  const event = new Event(CHANGE_EVENT);
  Object.defineProperty(event, "detail", { value: { key: keyFor(scope) } });
  window.dispatchEvent(event);
}

function validIntent(value: unknown, scope: string): value is VaultIntent {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<VaultIntent>;
  return row.version === 1
    && row.scope === scope
    && typeof row.operation === "string"
    && typeof row.createdAt === "string"
    && Array.isArray(row.fields)
    && row.fields.every((item) => Array.isArray(item)
      && item.length === 2 && typeof item[0] === "string" && typeof item[1] === "string")
    && row.fields.some(([name, content]) => name === "idempotency_key" && content.length > 0);
}

export function readVaultIntentSnapshot(scope: string): string | null {
  const storage = browserStorage();
  if (!storage || !scope) return null;
  try {
    return storage.getItem(keyFor(scope));
  } catch {
    return null;
  }
}

export function parseVaultIntentSnapshot(scope: string, raw: string | null): VaultIntent | null {
  if (!raw || !scope) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return validIntent(parsed, scope) ? parsed : null;
  } catch {
    return null;
  }
}

export function readVaultIntent(scope: string): VaultIntent | null {
  return parseVaultIntentSnapshot(scope, readVaultIntentSnapshot(scope));
}

export function persistVaultIntent(
  scope: string,
  operation: string,
  formData: FormData,
): VaultIntent | null {
  const storage = browserStorage();
  if (!storage || !scope || !operation) return null;
  const fields: [string, string][] = [];
  for (const [name, value] of formData.entries()) {
    if (typeof value !== "string") return null;
    fields.push([name, value]);
  }
  if (!fields.some(([name, value]) => name === "idempotency_key" && value.length > 0)) return null;
  try {
    // Never replace an unresolved intent with a different request in another tab.
    if (storage.getItem(keyFor(scope))) return null;
    const intent: VaultIntent = {
      version: 1,
      scope,
      operation,
      createdAt: new Date().toISOString(),
      fields,
    };
    storage.setItem(keyFor(scope), JSON.stringify(intent));
    emitChange(scope);
    return intent;
  } catch {
    return null;
  }
}

export function clearVaultIntent(scope: string, idempotencyKey: string): boolean {
  const storage = browserStorage();
  if (!storage || !scope || !idempotencyKey) return false;
  try {
    const current = readVaultIntent(scope);
    if (!current || !current.fields.some(([name, value]) =>
      name === "idempotency_key" && value === idempotencyKey)) return false;
    storage.removeItem(keyFor(scope));
    emitChange(scope);
    return true;
  } catch {
    return false;
  }
}

export function vaultIntentFormData(intent: VaultIntent): FormData {
  const form = new FormData();
  for (const [name, value] of intent.fields) form.append(name, value);
  return form;
}

export function subscribeVaultIntent(
  scope: string,
  listener: (intent: VaultIntent | null, crossTab: boolean) => void,
): () => void {
  if (typeof window === "undefined" || !scope) return () => {};
  const key = keyFor(scope);
  const onStorage = (event: StorageEvent) => {
    if (event.key === key) listener(readVaultIntent(scope), true);
  };
  const onLocalChange = (event: Event) => {
    if ((event as Event & { detail?: { key?: string } }).detail?.key === key) {
      listener(readVaultIntent(scope), false);
    }
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(CHANGE_EVENT, onLocalChange);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(CHANGE_EVENT, onLocalChange);
  };
}
