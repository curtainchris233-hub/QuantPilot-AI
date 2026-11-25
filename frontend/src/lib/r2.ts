import { GetObjectCommand, PutObjectCommand, S3Client } from "@aws-sdk/client-s3";

let cachedR2Client: S3Client | null | undefined;

export function isR2Configured(): boolean {
  const endpoint = process.env.R2_ENDPOINT?.trim();
  const keyId = process.env.R2_ACCESS_KEY_ID?.trim();
  const secret = process.env.R2_SECRET_ACCESS_KEY?.trim();
  const bucket = process.env.R2_BUCKET?.trim();
  return Boolean(
    endpoint &&
      keyId &&
      secret &&
      bucket &&
      endpoint.startsWith("https://") &&
      !endpoint.includes("<") &&
      !keyId.includes("your_") &&
      !secret.includes("your_"),
  );
}

export function getR2Client(): S3Client | null {
  if (cachedR2Client !== undefined) return cachedR2Client;
  if (!isR2Configured()) {
    cachedR2Client = null;
    return null;
  }
  cachedR2Client = new S3Client({
    region: "auto",
    endpoint: process.env.R2_ENDPOINT!.trim(),
    credentials: {
      accessKeyId: process.env.R2_ACCESS_KEY_ID!.trim(),
      secretAccessKey: process.env.R2_SECRET_ACCESS_KEY!.trim(),
    },
  });
  return cachedR2Client;
}

export async function uploadR2Json(
  key: string,
  payload: unknown,
): Promise<{ ok: boolean; configured: boolean; key: string; error?: string }> {
  const client = getR2Client();
  const bucket = process.env.R2_BUCKET?.trim();
  if (!client || !bucket) {
    return { ok: false, configured: false, key, error: "R2_UNCONFIGURED" };
  }
  try {
    await client.send(
      new PutObjectCommand({
        Bucket: bucket,
        Key: key,
        Body: JSON.stringify(payload, null, 2),
        ContentType: "application/json; charset=utf-8",
      }),
    );
    return { ok: true, configured: true, key };
  } catch (err) {
    return {
      ok: false,
      configured: true,
      key,
      error: err instanceof Error ? err.message : "R2_UPLOAD_FAILED",
    };
  }
}

export async function getR2Text(
  key: string,
): Promise<{ ok: boolean; configured: boolean; body: string | null; error?: string }> {
  const client = getR2Client();
  const bucket = process.env.R2_BUCKET?.trim();
  if (!client || !bucket) {
    return { ok: false, configured: false, body: null, error: "R2_UNCONFIGURED" };
  }
  try {
    const out = await client.send(new GetObjectCommand({ Bucket: bucket, Key: key }));
    const body = out.Body ? await out.Body.transformToString("utf-8") : null;
    return { ok: true, configured: true, body };
  } catch (err) {
    return {
      ok: false,
      configured: true,
      body: null,
      error: err instanceof Error ? err.message : "R2_READ_FAILED",
    };
  }
}
