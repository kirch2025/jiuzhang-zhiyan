const productionContentSecurityPolicy = [
  "default-src 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "frame-ancestors 'none'",
  "form-action 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
].join("; ");

const developmentContentSecurityPolicy = productionContentSecurityPolicy
  .replace("script-src 'self' 'unsafe-inline'", "script-src 'self' 'unsafe-inline' 'unsafe-eval'")
  .replace("connect-src 'self'", "connect-src 'self' ws: wss:");

export const webSecurityHeaders: Readonly<Record<string, string>> = {
  "Content-Security-Policy": productionContentSecurityPolicy,
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
};

export const developmentWebSecurityHeaders: Readonly<Record<string, string>> = {
  ...webSecurityHeaders,
  "Content-Security-Policy": developmentContentSecurityPolicy,
};

export function withWebSecurityHeaders(response: Response, request: Request): Response {
  const secured = new Response(response.body, response);
  const url = new URL(request.url);
  const localDevelopment =
    url.hostname === "localhost" ||
    url.hostname === "127.0.0.1" ||
    url.hostname === "[::1]";
  const headers = localDevelopment ? developmentWebSecurityHeaders : webSecurityHeaders;
  for (const [name, value] of Object.entries(headers)) {
    secured.headers.set(name, value);
  }
  if (!localDevelopment && url.protocol === "https:") {
    secured.headers.set(
      "Strict-Transport-Security",
      "max-age=31536000; includeSubDomains",
    );
  }
  return secured;
}
