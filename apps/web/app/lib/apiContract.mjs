const FIELD_LABELS = {
  ts_code: "证券代码",
  side: "交易方向",
  trade_date: "交易日期",
  share_quantity: "交易数量",
  reference_price: "限价参考",
  execution_price: "成交价格",
};

export function normalizeAshareTsCode(value) {
  const normalized = String(value ?? "").trim().toUpperCase();
  if (/^\d{6}\.(SH|SZ)$/.test(normalized)) return normalized;
  if (/^6\d{5}$/.test(normalized)) return `${normalized}.SH`;
  if (/^[03]\d{5}$/.test(normalized)) return `${normalized}.SZ`;
  return normalized;
}

function validationIssueMessage(issue) {
  if (!issue || typeof issue !== "object") return "";
  const location = Array.isArray(issue.loc) ? issue.loc.at(-1) : undefined;
  const field = typeof location === "string" ? location : "";
  const label = FIELD_LABELS[field] ?? field;
  if (field === "ts_code") {
    return "证券代码格式不正确，请输入6位沪深A股代码，例如 001289 或 001289.SZ";
  }
  const message = typeof issue.msg === "string" ? issue.msg : "输入不符合接口要求";
  return label ? `${label}：${message}` : message;
}

export function formatApiErrorPayload(payload, fallback) {
  if (!payload || typeof payload !== "object") return fallback;
  const detail = payload.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map(validationIssueMessage).filter(Boolean);
    return messages.length > 0 ? [...new Set(messages)].join("；") : fallback;
  }
  if (detail && typeof detail === "object") {
    const nestedMessage = detail.message;
    if (typeof nestedMessage === "string" && nestedMessage.trim()) {
      return nestedMessage;
    }
  }
  const message = payload.message;
  return typeof message === "string" && message.trim() ? message : fallback;
}
