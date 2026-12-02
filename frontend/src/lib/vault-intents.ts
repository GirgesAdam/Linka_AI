/**
 * Persistent UI intent only. PostgreSQL idempotency and account locks are the
 * financial guarantee; this browser record only preserves the exact request
 * across reloads, navigation and tabs so the same intent can be replayed.
 */
export type VaultIntent = {
  version: 1;
  scope: string;
  operation: string;
  createdAt: string;
  fields: [string, string][];
};

const PREFIX = "linka:vault-intent:v1:";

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

export function readVaultIntent(scope: string): VaultIntent | null {
  const storage = browserStorage();
  if (!storage || !scope) return null;
  try {
    const raw = storage.getItem(keyFor(scope));
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return validIntent(parsed, scope) ? parsed : null;
  } catch {
    return null;
  }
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
  listener: (intent: VaultIntent | null) => void,
): () => void {
  if (typeof window === "undefined" || !scope) return () => {};
  const key = keyFor(scope);
  const onStorage = (event: StorageEvent) => {
    if (event.key === key) listener(readVaultIntent(scope));
  };
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}
