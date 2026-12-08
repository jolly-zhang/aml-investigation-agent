import assert from "node:assert/strict";
import test from "node:test";

import { fieldLabel, fieldValue } from "./labels";

test("fieldLabel maps known keys and passes through unknown", () => {
  assert.equal(fieldLabel("risk_rating"), "风险评级");
  assert.equal(fieldLabel("txn_type"), "交易类型");
  assert.equal(fieldLabel("counterparty"), "交易对手");
  assert.equal(fieldLabel("not_a_field"), "not_a_field");
});

test("fieldValue handles null, arrays, objects, and enum labels", () => {
  assert.equal(fieldValue("risk_rating", null), "");
  assert.equal(fieldValue("risk_rating", undefined), "");
  assert.equal(fieldValue("risk_rating", "high"), "高");
  assert.equal(fieldValue("txn_type", "wire_in"), "电汇转入");
  assert.equal(fieldValue("names", ["a", "b"]), "a、b");
  assert.equal(fieldValue("x", { a: 1 }), '{"a":1}');
  assert.equal(fieldValue("amount", 100), "100");
});
