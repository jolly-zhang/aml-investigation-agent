const FIELD_LABEL: Record<string, string> = {
  alert_id: "预警编号",
  customer_id: "客户编号",
  customer_name: "客户名称",
  amount: "金额",
  currency: "币种",
  rule: "触发规则",
  status: "状态",
  name: "名称",
  risk_rating: "风险评级",
  last_review: "上次复审",
  occupation: "职业",
  country: "国家或地区",
  txn_id: "交易编号",
  txn_date: "交易日期",
  txn_type: "交易类型",
  counterparty: "交易对手",
  query_name: "查询名称",
  matched_name: "命中名称",
  list_source: "名单来源",
  entry_id: "名单条目",
  matched_count: "命中条数",
  query_names: "查询名称",
  since_days: "回溯天数",
  limit: "返回条数",
  names: "查询名称",
  decision: "结论",
  reason: "理由",
  claims: "主张",
};

const VALUE_LABEL: Record<string, Record<string, string>> = {
  risk_rating: { low: "低", medium: "中", high: "高" },
  txn_type: {
    wire_out: "电汇转出",
    wire_in: "电汇转入",
    cash_deposit: "现金存入",
    crypto_out: "加密资产转出",
    crypto_in: "加密资产转入",
    internal_transfer: "内部转账",
  },
};

export function fieldLabel(key: string): string {
  return FIELD_LABEL[key] ?? key;
}

export function fieldValue(key: string, value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  if (Array.isArray(value)) {
    return value.map((item) => fieldValue(key, item)).join("、");
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  const text = String(value);
  return VALUE_LABEL[key]?.[text] ?? text;
}
