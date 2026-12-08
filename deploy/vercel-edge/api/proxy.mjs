import https from "node:https";
import net from "node:net";

const ALLOWED_METHODS = new Set([
  "GET",
  "HEAD",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
  "OPTIONS",
]);

const BODY_METHODS = new Set(["POST", "PUT", "PATCH"]);

// Allow up to 512 KB through to Django so RequestLimitsMiddleware (> 256 KB) can render its custom 413 page,
// while bounding edge memory against oversized payloads.
const MAX_EDGE_BODY_BYTES = 512 * 1024;
const UPSTREAM_TIMEOUT_MS = 25000;

const SAFE_FORWARD_HEADERS = [
  "cookie",
  "content-type",
  "origin",
  "referer",
  "user-agent",
  "accept",
  "accept-language",
];

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "transfer-encoding",
  "upgrade",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
]);

const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "same-origin",
  "Cache-Control": "no-store",
  "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
  "X-Robots-Tag": "noindex",
};

function sendError(res, statusCode, message) {
  if (res.writableEnded || res.headersSent) {
    if (!res.writableEnded) {
      res.end();
    }
    return;
  }
  res.statusCode = statusCode;
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
    res.setHeader(name, value);
  }
  res.setHeader("Content-Type", "text/plain; charset=utf-8");
  res.end(message);
}

function normalizeHost(hostHeader) {
  if (typeof hostHeader !== "string") {
    return "";
  }
  return hostHeader.split(":", 1)[0].trim().toLowerCase();
}

function extractClientIp(headers) {
  const realIp = headers["x-real-ip"];
  if (typeof realIp === "string") {
    const candidate = realIp.trim();
    if (candidate && net.isIP(candidate) !== 0) {
      return candidate;
    }
  }

  const vercelForwarded = headers["x-vercel-forwarded-for"];
  if (typeof vercelForwarded === "string" && vercelForwarded.trim()) {
    const parts = vercelForwarded
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean);
    if (parts.length > 0) {
      const rightmost = parts[parts.length - 1];
      if (net.isIP(rightmost) !== 0) {
        return rightmost;
      }
    }
  }

  return "";
}

function buildSafeClientHeaders(incomingHeaders) {
  const result = {};
  for (const name of SAFE_FORWARD_HEADERS) {
    const value = incomingHeaders[name];
    if (value === undefined) {
      continue;
    }
    if (Array.isArray(value)) {
      const joined = value.join(name === "cookie" ? "; " : ", ");
      if (joined) {
        result[name] = joined;
      }
    } else if (typeof value === "string" && value !== "") {
      result[name] = value;
    }
  }
  return result;
}

function readBoundedBody(req, maxBytes) {
  return new Promise((resolve, reject) => {
    const rawLength = req.headers["content-length"];
    if (typeof rawLength === "string" && rawLength.trim() !== "") {
      const declared = Number(rawLength);
      if (Number.isFinite(declared) && declared > maxBytes) {
        const err = new Error("Payload Too Large");
        err.statusCode = 413;
        reject(err);
        return;
      }
    }

    const chunks = [];
    let totalBytes = 0;
    let settled = false;

    const fail = (err) => {
      if (settled) {
        return;
      }
      settled = true;
      req.removeListener("data", onData);
      req.removeListener("end", onEnd);
      req.removeListener("error", onError);
      reject(err);
    };

    const onData = (chunk) => {
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      totalBytes += buf.length;
      if (totalBytes > maxBytes) {
        const err = new Error("Payload Too Large");
        err.statusCode = 413;
        if (typeof req.pause === "function") {
          req.pause();
        }
        fail(err);
        return;
      }
      chunks.push(buf);
    };

    const onEnd = () => {
      if (settled) {
        return;
      }
      settled = true;
      resolve(Buffer.concat(chunks));
    };

    const onError = (err) => {
      fail(err);
    };

    req.on("data", onData);
    req.on("end", onEnd);
    req.on("error", onError);
  });
}

export function createProxyHandler(transport = https) {
  return async function handler(req, res) {
    const expectedPublicHost = (process.env.EDGE_PUBLIC_HOST || "")
      .trim()
      .toLowerCase();
    const edgeSecret = (process.env.EDGE_PROXY_SECRET || "").trim();
    const rawUpstreamOrigin = (process.env.UPSTREAM_ORIGIN || "").trim();

    if (!expectedPublicHost) {
      return sendError(res, 404, "Not Found");
    }

    const incomingHost = normalizeHost(req.headers.host);
    if (!incomingHost || incomingHost !== expectedPublicHost) {
      return sendError(res, 404, "Not Found");
    }

    if (!edgeSecret || !rawUpstreamOrigin) {
      return sendError(res, 502, "Bad Gateway");
    }

    let upstreamUrl;
    try {
      upstreamUrl = new URL(rawUpstreamOrigin);
    } catch {
      return sendError(res, 502, "Bad Gateway");
    }

    if (upstreamUrl.protocol !== "https:" || !upstreamUrl.host) {
      return sendError(res, 502, "Bad Gateway");
    }

    const method = String(req.method || "").toUpperCase();
    if (!ALLOWED_METHODS.has(method)) {
      return sendError(res, 405, "Method Not Allowed");
    }

    let url;
    try {
      url = new URL(req.url || "/", "https://localhost");
    } catch {
      return sendError(res, 400, "Bad Request");
    }

    const edgePaths = url.searchParams.getAll("__edge_path");
    let edgePath =
      edgePaths.length > 0 ? edgePaths[edgePaths.length - 1] : url.pathname;
    url.searchParams.delete("__edge_path");

    if (typeof edgePath !== "string" || /[\r\n\0\\]/.test(edgePath)) {
      return sendError(res, 400, "Bad Request");
    }

    if (!edgePath.startsWith("/")) {
      edgePath = `/${edgePath}`;
    }

    const encodedPath = edgePath
      .split("/")
      .map((segment) => encodeURIComponent(segment))
      .join("/");
    const queryString = url.searchParams.toString();
    const upstreamPath = queryString
      ? `${encodedPath}?${queryString}`
      : encodedPath;

    const upstreamHeaders = buildSafeClientHeaders(req.headers);
    upstreamHeaders.host = upstreamUrl.host;
    upstreamHeaders["accept-encoding"] = "identity";
    upstreamHeaders["x-edge-proxy-secret"] = edgeSecret;
    upstreamHeaders["x-edge-host"] = expectedPublicHost;
    upstreamHeaders["x-forwarded-proto"] = "https";

    const clientIp = extractClientIp(req.headers);
    if (clientIp) {
      upstreamHeaders["x-edge-client-ip"] = clientIp;
    }

    let bodyBuffer = null;
    if (BODY_METHODS.has(method)) {
      try {
        bodyBuffer = await readBoundedBody(req, MAX_EDGE_BODY_BYTES);
      } catch (err) {
        if (err && err.statusCode === 413) {
          return sendError(res, 413, "Payload Too Large");
        }
        return sendError(res, 400, "Bad Request");
      }
      upstreamHeaders["content-length"] = String(bodyBuffer.length);
    } else {
      delete upstreamHeaders["content-length"];
    }

    await new Promise((resolve) => {
      let finished = false;
      const done = () => {
        if (!finished) {
          finished = true;
          resolve();
        }
      };

      const upstreamReq = transport.request(
        {
          protocol: upstreamUrl.protocol,
          hostname: upstreamUrl.hostname,
          port: upstreamUrl.port || 443,
          path: upstreamPath,
          method,
          headers: upstreamHeaders,
          timeout: UPSTREAM_TIMEOUT_MS,
        },
        (upstreamRes) => {
          res.statusCode = upstreamRes.statusCode || 502;

          for (const [rawKey, rawValue] of Object.entries(
            upstreamRes.headers
          )) {
            if (rawValue === undefined) {
              continue;
            }
            const key = rawKey.toLowerCase();
            if (HOP_BY_HOP_HEADERS.has(key) || key === "set-cookie") {
              continue;
            }
            if (
              key === "location" &&
              typeof rawValue === "string" &&
              rawValue.startsWith(upstreamUrl.origin)
            ) {
              res.setHeader(
                "location",
                `https://${expectedPublicHost}${rawValue.slice(
                  upstreamUrl.origin.length
                )}`
              );
              continue;
            }
            res.setHeader(key, rawValue);
          }

          const setCookies = upstreamRes.headers["set-cookie"];
          if (setCookies !== undefined) {
            res.setHeader("set-cookie", setCookies);
          }

          upstreamRes.on("error", () => {
            sendError(res, 502, "Bad Gateway");
            done();
          });

          res.on("finish", done);
          res.on("close", done);
          upstreamRes.pipe(res);
        }
      );

      upstreamReq.on("timeout", () => {
        upstreamReq.destroy();
        sendError(res, 502, "Bad Gateway");
        done();
      });

      upstreamReq.on("error", () => {
        sendError(res, 502, "Bad Gateway");
        done();
      });

      if (bodyBuffer !== null) {
        upstreamReq.end(bodyBuffer);
      } else {
        upstreamReq.end();
      }
    });
  };
}

export default createProxyHandler(https);
