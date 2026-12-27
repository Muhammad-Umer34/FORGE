import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { QuestionCard } from "@/components/QuestionCard";

const QUESTIONS = [
  { text: "Who is the site for?", options: ["Customers", "Investors"] },
  { text: "Which style do you prefer?", options: ["Playful", "Serious"] },
  { text: "Do you need a contact form?", options: ["Yes", "No"] },
];

function setup() {
  const onSubmit = vi.fn();
  render(<QuestionCard questions={QUESTIONS} busy={false} onSubmit={onSubmit} />);
  return { onSubmit, user: userEvent.setup() };
}

describe("QuestionCard", () => {
  it("sends one answer per question, in order, from chips and typed text", async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole("button", { name: "Investors" }));
    await user.type(screen.getByLabelText("Your own answer to question 2"), "  Calm and elegant ");
    await user.click(screen.getByRole("button", { name: "Send answers" }));
    expect(onSubmit).toHaveBeenCalledWith(["Investors", "Calm and elegant", ""]);
  });

  it("lets a typed answer replace a chosen chip, and a chip replace typed text", async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole("button", { name: "Customers" }));
    await user.type(screen.getByLabelText("Your own answer to question 1"), "Students");
    expect(screen.getByRole("button", { name: "Customers" })).toHaveAttribute("aria-pressed", "false");

    await user.type(screen.getByLabelText("Your own answer to question 3"), "Maybe");
    await user.click(screen.getByRole("button", { name: "No" }));
    expect(screen.getByLabelText("Your own answer to question 3")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: "Send answers" }));
    expect(onSubmit).toHaveBeenCalledWith(["Students", "", "No"]);
  });

  it("cannot send before anything is answered, and says why", () => {
    setup();
    expect(screen.getByRole("button", { name: "Send answers" })).toBeDisabled();
    expect(screen.getByText(/Answer at least one question/)).toBeInTheDocument();
  });

  it("sends an empty string for every question when skipped", async () => {
    const { onSubmit, user } = setup();
    await user.click(screen.getByRole("button", { name: "Playful" }));
    await user.click(screen.getByRole("button", { name: "Skip the questions" }));
    expect(onSubmit).toHaveBeenCalledWith(["", "", ""]);
  });
});
