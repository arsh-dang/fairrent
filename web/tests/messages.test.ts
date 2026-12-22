import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

import { reasonMessage, redraftMessage } from "@/lib/messages";

it("explains an unrecorded demo request without internal words", () => {
  const text = reasonMessage("NO_RECORDING");
  expect(text).toBe(
    "This demo replays recorded answers, and none matches this request. Run the API with --live to check it.",
  );
  expect(text).not.toMatch(/NO_RECORDING|INTERNAL/);
});

it("asks for a postcode when a suburb name is ambiguous", () => {
  expect(reasonMessage("AMBIGUOUS_AREA")).toBe(
    "More than one suburb has that name. Enter the 4-digit postcode instead.",
  );
});

it("never shows a code it does not know as text", () => {
  expect(reasonMessage("SOMETHING_NEW")).toBe("The check could not be completed.");
});

it("has words for every reason code the spec lists", () => {
  const spec = readFileSync(new URL("../../docs/SPEC.md", import.meta.url), "utf8");
  const line = spec.split("\n").find((text) => text.startsWith("`reason_code` is a fixed code"))!;
  const codes = [...line.matchAll(/`([A-Z][A-Z_|]+)`/g)].flatMap((found) => {
    const [first, ...rest] = found[1]!.split("|");
    const prefix = first!.slice(0, first!.lastIndexOf("_") + 1); // LIMIT_CALLS|TOKENS|...
    return [first!, ...rest.map((end) => prefix + end)];
  });
  expect(codes).toEqual(expect.arrayContaining(["NO_RECORDING", "LIMIT_CALLS", "LIMIT_TIME"]));
  for (const code of codes) {
    expect(reasonMessage(code), code).not.toBe("The check could not be completed.");
  }
});

it("says a note could not be redrafted when the draft is kept", () => {
  expect(redraftMessage("NO_RECORDING")).toBe(
    "Your draft is unchanged. This demo can't redraft that note. Try running live.",
  );
  expect(redraftMessage("MODEL_QUOTA")).toBe(
    `Your draft is unchanged. ${reasonMessage("MODEL_QUOTA")}`,
  );
});
