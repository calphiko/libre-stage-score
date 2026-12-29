import test from "node:test";
import assert from "node:assert/strict";
import { passwordRequirements } from "../src/lib/passwordRequirements.js";

test("valid passwords meet all reset requirements, including length boundaries", () => {
  for (const password of ["Abcdef1!", `Aa1!${"x".repeat(124)}`]) {
    assert.ok(passwordRequirements(password).every((requirement) => requirement.met));
  }
  assert.equal(passwordRequirements(`Aa1!${"x".repeat(125)}`)[0].met, false);
  assert.equal(passwordRequirements("Abcde1!")[0].met, false);
});

test("each missing character class is reported separately", () => {
  for (const [password, index] of [
    ["abcdef1!", 1],
    ["ABCDEF1!", 2],
    ["Abcdefg!", 3],
    ["Abcdef12", 4],
  ]) {
    assert.deepEqual(
      passwordRequirements(password).map((requirement) => requirement.met),
      [0, 1, 2, 3, 4].map((i) => i !== index),
    );
  }
});

test("length counts Unicode code points and non-ASCII characters match backend special-character rule", () => {
  assert.ok(passwordRequirements(`Aa1${"😀".repeat(5)}`).every((requirement) => requirement.met));
  assert.equal(passwordRequirements(`Aa1${"😀".repeat(4)}`)[0].met, false);
});
