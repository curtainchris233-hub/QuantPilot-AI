import fs from "node:fs";
import type { SafeStorage } from "electron";
import type { CloudTokenSetOptions } from "../preload/channels";
import { atomicWriteFileSync } from "./runtimeConfig";

interface PersistedEncryptedTokenRecord {
  version: 1;
  encoding: "base64";
  ciphertext_b64: string;
  cloud_origin: string | null;
  account_hint: string | null;
  stored_at_utc: string;
  expires_at_utc: string | null;
}

export interface CloudTokenStatus {
  has_token: boolean;
  encryption_available: boolean;
  storage_backend: string;
  revocable: true;
  cloud_origin: string | null;
  account_hint: string | null;
  stored_at_utc: string | null;
  expires_at_utc: string | null;
}

export interface CloudTokenMutationResult {
  ok: boolean;
  error_code?: string;
  message?: string;
  status: CloudTokenStatus;
}

/**
 * OS-protected optional cloud session token store backed strictly by Electron safeStorage.
 *
 * Security invariants:
 * - Never writes plaintext cloud tokens to disk, SQLite, or logs.
 * - Fails closed when OS safeStorage encryption is unavailable.
 * - Never returns raw decrypted tokens to renderer IPC calls (getStatus returns metadata only).
 */
export class CloudTokenStore {
  private readonly filePath: string;
  private readonly storage: SafeStorage;

  constructor(filePath: string, storage: SafeStorage) {
    this.filePath = filePath;
    this.storage = storage;
  }

  private getStorageBackendName(): string {
    try {
      if (typeof this.storage.getSelectedStorageBackend === "function") {
        const backend = this.storage.getSelectedStorageBackend();
        if (backend) return `electron_safeStorage:${backend}`;
      }
    } catch {
      // Ignore backend probe error
    }
    return "electron_safeStorage";
  }

  private isEncryptionReady(): boolean {
    try {
      return Boolean(this.storage.isEncryptionAvailable());
    } catch {
      return false;
    }
  }

  private readRecord(): PersistedEncryptedTokenRecord | null {
    try {
      if (!fs.existsSync(this.filePath)) {
        return null;
      }
      const parsed = JSON.parse(
        fs.readFileSync(this.filePath, "utf8"),
      ) as Partial<PersistedEncryptedTokenRecord>;
      if (
        !parsed ||
        parsed.version !== 1 ||
        parsed.encoding !== "base64" ||
        typeof parsed.ciphertext_b64 !== "string" ||
        !parsed.ciphertext_b64.trim()
      ) {
        return null;
      }
      return {
        version: 1,
        encoding: "base64",
        ciphertext_b64: parsed.ciphertext_b64,
        cloud_origin: typeof parsed.cloud_origin === "string" ? parsed.cloud_origin : null,
        account_hint: typeof parsed.account_hint === "string" ? parsed.account_hint : null,
        stored_at_utc:
          typeof parsed.stored_at_utc === "string" ? parsed.stored_at_utc : new Date(0).toISOString(),
        expires_at_utc: typeof parsed.expires_at_utc === "string" ? parsed.expires_at_utc : null,
      };
    } catch {
      return null;
    }
  }

  getStatus(): CloudTokenStatus {
    const encryptionAvailable = this.isEncryptionReady();
    const record = this.readRecord();
    return {
      has_token: Boolean(record && encryptionAvailable),
      encryption_available: encryptionAvailable,
      storage_backend: this.getStorageBackendName(),
      revocable: true,
      cloud_origin: record?.cloud_origin ?? null,
      account_hint: record?.account_hint ?? null,
      stored_at_utc: record?.stored_at_utc ?? null,
      expires_at_utc: record?.expires_at_utc ?? null,
    };
  }

  setToken(token: string, options?: CloudTokenSetOptions): CloudTokenMutationResult {
    const cleaned = typeof token === "string" ? token.trim() : "";
    if (!cleaned || cleaned.length > 8192) {
      return {
        ok: false,
        error_code: "INVALID_CLOUD_TOKEN",
        message: "Cloud session token must be a non-empty string within allowed length bounds.",
        status: this.getStatus(),
      };
    }
    if (!this.isEncryptionReady()) {
      return {
        ok: false,
        error_code: "SAFE_STORAGE_UNAVAILABLE",
        message: "OS safeStorage encryption is unavailable; refusing plaintext token persistence.",
        status: this.getStatus(),
      };
    }

    let cloudOrigin: string | null = null;
    if (options?.cloudOrigin) {
      try {
        const parsedUrl = new URL(options.cloudOrigin);
        if (parsedUrl.protocol === "https:" || parsedUrl.protocol === "http:") {
          cloudOrigin = parsedUrl.origin;
        }
      } catch {
        cloudOrigin = null;
      }
    }

    const encryptedBuffer = this.storage.encryptString(cleaned);
    const record: PersistedEncryptedTokenRecord = {
      version: 1,
      encoding: "base64",
      ciphertext_b64: encryptedBuffer.toString("base64"),
      cloud_origin: cloudOrigin,
      account_hint: options?.accountHint ? options.accountHint.slice(0, 128) : null,
      stored_at_utc: new Date().toISOString(),
      expires_at_utc: options?.expiresAtUtc ? options.expiresAtUtc.slice(0, 64) : null,
    };
    atomicWriteFileSync(this.filePath, JSON.stringify(record, null, 2), 0o600);

    return {
      ok: true,
      status: this.getStatus(),
    };
  }

  clearToken(): CloudTokenMutationResult {
    try {
      if (fs.existsSync(this.filePath)) {
        fs.writeFileSync(this.filePath, "", { encoding: "utf8", mode: 0o600 });
        fs.unlinkSync(this.filePath);
      }
    } catch {
      // Ignore unlink error if file already vanished
    }
    return {
      ok: true,
      status: this.getStatus(),
    };
  }

  /**
   * Main-process-only helper to decrypt the stored cloud session token for authorized sync requests.
   * Never exposed directly over IPC to renderer frames.
   */
  readDecryptedToken(): string | null {
    if (!this.isEncryptionReady()) {
      return null;
    }
    const record = this.readRecord();
    if (!record) {
      return null;
    }
    try {
      const cipherBuf = Buffer.from(record.ciphertext_b64, "base64");
      const plain = this.storage.decryptString(cipherBuf);
      return plain.trim() || null;
    } catch {
      return null;
    }
  }
}
