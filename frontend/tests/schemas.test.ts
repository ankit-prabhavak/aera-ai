import { describe, expect, it } from "vitest";

import { addMemberSchema, loginSchema, registerSchema } from "@/lib/schemas";

const validRegistration = {
  full_name: "Ada Lovelace",
  organization_name: "Analytical Engines",
  email: "ada@engines.com",
  password: "correct-horse-9",
};

describe("registerSchema", () => {
  it("accepts a valid registration", () => {
    expect(registerSchema.safeParse(validRegistration).success).toBe(true);
  });

  it.each([
    ["short", "abc1"],
    ["no digit", "onlyletterspassword"],
    ["no letter", "1234567890123"],
    ["leading space", " correct-horse-9"],
  ])("rejects a password with %s", (_label, password) => {
    expect(registerSchema.safeParse({ ...validRegistration, password }).success).toBe(false);
  });

  it("rejects an invalid email", () => {
    const result = registerSchema.safeParse({ ...validRegistration, email: "not-an-email" });
    expect(result.success).toBe(false);
  });
});

describe("loginSchema", () => {
  it("requires both fields", () => {
    const result = loginSchema.safeParse({ email: "", password: "" });
    expect(result.success).toBe(false);
  });
});

describe("addMemberSchema", () => {
  it("does not allow granting owner from the add-member form", () => {
    expect(addMemberSchema.safeParse({ email: "a@b.com", role: "owner" }).success).toBe(false);
    expect(addMemberSchema.safeParse({ email: "a@b.com", role: "viewer" }).success).toBe(true);
  });
});
