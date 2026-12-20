// HMAC verification for the HR webhooks (njs).
//
// The HR system sends:
//   X-JML-Timestamp: <unix seconds>
//   X-JML-Signature: v1=<hex HMAC-SHA256(secret, "<timestamp>.<path>.<raw body>")>
//
// Checks, in this order:
//   0. Content-Type is JSON (n8n would parse anything else differently)
//   1. both headers present and well-formed
//   2. timestamp within +/- JML_MAX_SKEW_SECONDS (default 300) -> old captures are useless
//   3. signature matches (constant-time comparison)
//   4. signature not seen before (replay cache, 10 minutes > 2 x skew window)
// Only then the request is forwarded to n8n with the internal token.
const crypto = require('crypto');

const SECRET = process.env.JML_HMAC_SECRET || '';
const MAX_SKEW = parseInt(process.env.JML_MAX_SKEW_SECONDS || '300', 10);

function internalToken() {
  return process.env.JML_WEBHOOK_TOKEN || '';
}

// Constant-time comparison: always walks the full length, no early exit
function safeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function reject(r, status, reason) {
  // reason goes to the log only; the client gets a generic message
  r.warn(`jml-webhook: rejected ${r.uri} from ${r.remoteAddress}: ${reason}`);
  r.headersOut['Content-Type'] = 'application/json';
  r.return(status, JSON.stringify({ error: status === 401 ? 'invalid signature' : 'rejected' }));
}

async function verifyAndForward(r) {
  if (SECRET.length < 24) {
    return reject(r, 500, 'JML_HMAC_SECRET missing or too short');
  }
  // n8n parses the body according to Content-Type: accept JSON only
  if (!/^application\/json(\s*;|$)/i.test(r.headersIn['Content-Type'] || '')) {
    return reject(r, 415, 'Content-Type must be application/json');
  }
  const ts = r.headersIn['X-JML-Timestamp'] || '';
  const sigHeader = r.headersIn['X-JML-Signature'] || '';
  if (!/^\d{10}$/.test(ts) || !/^v1=[0-9a-f]{64}$/.test(sigHeader)) {
    return reject(r, 401, 'missing or malformed signature headers');
  }
  const skew = Math.abs(Math.floor(Date.now() / 1000) - parseInt(ts, 10));
  if (skew > MAX_SKEW) {
    return reject(r, 401, `timestamp outside window (skew ${skew}s)`);
  }
  const body = r.requestText || '';
  const expected = 'v1=' + crypto.createHmac('sha256', SECRET)
    .update(`${ts}.${r.uri}.`).update(body).digest('hex');
  if (!safeEqual(sigHeader, expected)) {
    return reject(r, 401, 'signature mismatch');
  }
  // add() only succeeds if the key does not exist yet -> each signature works once
  if (!ngx.shared.jml_replay.add(sigHeader, ts)) {
    return reject(r, 409, 'replayed signature');
  }

  const reply = await r.subrequest(`/_n8n${r.uri}`, { method: 'POST', body });
  r.headersOut['Content-Type'] = 'application/json';
  r.return(reply.status, reply.responseText);
}

export default { verifyAndForward, internalToken, safeEqual };
