import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LoginForm } from "./LoginForm";
import { RegisterForm } from "./RegisterForm";

const noop = async () => ({});

describe("LoginForm", () => {
  it("renders phone and password fields and a submit button", () => {
    render(<LoginForm action={noop} />);
    expect(screen.getByLabelText("Phone number")).toHaveAttribute("type", "tel");
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });
});

describe("RegisterForm", () => {
  it("offers only self-service roles", () => {
    render(<RegisterForm action={noop} />);
    const options = screen.getAllByRole("option").map((o) => o.getAttribute("value"));
    expect(options).toEqual(["tenant", "landlord", "chama_member"]);
  });
});
