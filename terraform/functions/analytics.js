const crypto = require("crypto");
const { DynamoDBClient, PutItemCommand } = require("@aws-sdk/client-dynamodb");
const { SecretsManagerClient, GetSecretValueCommand } = require("@aws-sdk/client-secrets-manager");

const dynamo = new DynamoDBClient({});
const secrets = new SecretsManagerClient({});
const TABLE_NAME = process.env.ANALYTICS_TABLE;
const COOKIE_PRIVATE_KEY_SECRET = process.env.COOKIE_PRIVATE_KEY_SECRET;
const RETENTION_DAYS = Number(process.env.RETENTION_DAYS || "180");
let cookiePrivateKey;

function response(statusCode, body = "") {
  return {
    statusCode,
    headers: {
      "cache-control": "no-store",
      "content-type": "application/json",
    },
    body,
  };
}

async function getPrivateKey() {
  if (!cookiePrivateKey) {
    const result = await secrets.send(
      new GetSecretValueCommand({ SecretId: COOKIE_PRIVATE_KEY_SECRET }),
    );
    cookiePrivateKey = result.SecretString;
  }
  return cookiePrivateKey;
}

function cookieValue(event, name) {
  const entries = event.cookies || [];
  for (const entry of entries) {
    const separator = entry.indexOf("=");
    if (separator > 0 && entry.slice(0, separator) === name) return entry.slice(separator + 1);
  }
  return null;
}

async function verifiedIdentity(event) {
  const token = cookieValue(event, "TDSP-Analytics");
  const parts = String(token || "").split(".");
  if (parts.length !== 4 || parts[0] !== "v1") return null;
  const [version, platform, subscriberId, suppliedSignature] = parts;
  if (!/^(ios|android)$/.test(platform) || !/^[A-Za-z0-9_-]{32}$/.test(subscriberId)) {
    return null;
  }
  const payload = `${version}.${platform}.${subscriberId}`;
  const expected = crypto
    .createHmac("sha256", await getPrivateKey())
    .update(`tdsp-analytics-cookie:${payload}`)
    .digest("base64url");
  const supplied = Buffer.from(suppliedSignature);
  const valid = supplied.length === expected.length
    && crypto.timingSafeEqual(supplied, Buffer.from(expected));
  return valid ? { platform, subscriberId } : null;
}

function clean(value, maximum = 120) {
  return String(value || "").replace(/[\u0000-\u001f\u007f]/g, "").slice(0, maximum);
}

function pageCategory(path) {
  if (path.includes("/football/")) return "nfl";
  if (path.includes("/ncaaf/")) return "ncaaf";
  if (path.includes("/nhl/")) return "nhl";
  if (path.includes("/nba/")) return "nba";
  if (path.includes("/mens-hoops/")) return "hoops";
  if (path.includes("/puzzles/")) return "puzzles";
  return "mlb";
}

function deviceCategory(headers) {
  const agent = String(headers["user-agent"] || "").toLowerCase();
  if (/ipad|tablet|kindle/.test(agent)) return "tablet";
  if (/iphone|android|mobile/.test(agent)) return "mobile";
  return "desktop";
}

function decodedLocation(value) {
  try {
    return clean(decodeURIComponent(String(value || "")), 80);
  } catch {
    return clean(value, 80);
  }
}

exports.handler = async (event) => {
  if (event.requestContext?.http?.method !== "POST") return response(405, '{"ok":false}');
  const identity = await verifiedIdentity(event);
  if (!identity) return response(204);

  let body;
  try {
    body = JSON.parse(event.body || "{}");
  } catch {
    return response(400, '{"ok":false}');
  }
  const pagePath = clean(body.page_path, 240);
  if (!pagePath.startsWith("/subscriber/") || pagePath.includes("..")) {
    return response(400, '{"ok":false}');
  }

  const now = new Date();
  const headers = event.headers || {};
  const requestId = clean(event.requestContext?.requestId || crypto.randomUUID(), 80);
  const expiresAt = Math.floor(now.getTime() / 1000) + RETENTION_DAYS * 86400;
  await dynamo.send(new PutItemCommand({
    TableName: TABLE_NAME,
    Item: {
      subscriber_id: { S: identity.subscriberId },
      event_id: { S: `${now.toISOString()}#${requestId}` },
      occurred_at: { S: now.toISOString() },
      page_path: { S: pagePath },
      page_category: { S: pageCategory(pagePath) },
      market: { S: clean(body.market || "unknown", 40) },
      session_id: { S: clean(body.session_id || "unknown", 64) },
      referrer_path: { S: clean(body.referrer_path || "", 240) },
      device: { S: deviceCategory(headers) },
      platform: { S: identity.platform },
      viewport: { S: clean(body.viewport || "unknown", 20) },
      reader_timezone: { S: clean(body.reader_timezone || "unknown", 80) },
      country: { S: clean(headers["cloudfront-viewer-country"] || "unknown", 8) },
      region: { S: clean(headers["cloudfront-viewer-country-region"] || "unknown", 80) },
      city: { S: decodedLocation(headers["cloudfront-viewer-city"] || "unknown") },
      expires_at: { N: String(expiresAt) },
    },
    ConditionExpression: "attribute_not_exists(subscriber_id) AND attribute_not_exists(event_id)",
  }));
  return response(204);
};
