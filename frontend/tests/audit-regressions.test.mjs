import { test } from "node:test";
import assert from "node:assert/strict";
import { currentWeekStart } from "../src/shared/lib/week.ts";
import { csvCell } from "../src/shared/lib/csv.ts";

for (const day of [7, 8, 11, 13]) {
  test(`BP-001: current week includes December ${day}`, () => {
    const monday = currentWeekStart(new Date(2026, 11, day, 12));
    assert.equal(monday.getDate(), 7);
    assert.equal(monday.getDay(), 1);
    assert.equal(currentWeekStart(new Date(2026, 11, day), 1).getDate(), 14);
  });
}
test("BP-001: year boundary", () => {
  const monday = currentWeekStart(new Date(2027, 0, 1));
  assert.equal(monday.getFullYear(), 2026);
  assert.equal(monday.getDate(), 28);
});
for (const value of ["=1+1", "+SUM(1)", "-1", "@SUM(1)", " \t=1", "\u0000=1", "\ttext", "\ntext"]) {
  test(`BP-005: neutralize formula prefix ${JSON.stringify(value)}`, () => {
    assert.ok(csvCell(value).startsWith('"\''));
  });
}
test("BP-005: preserve text, Unicode, delimiters and quotes", () => {
  assert.equal(csvCell('Иван; "тест"'), '"Иван; ""тест"""');
  assert.equal(csvCell("1500.25"), '"1500.25"');
});
