import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  ...next,
  ...typescript,
  {
    files: ["**/*.{js,jsx,mjs,ts,tsx}"],
    rules: {
      // model and data text is rendered as text, never as HTML (SPEC 14)
      "react/no-danger": "error",
      // nothing about a request is logged (ADR-0019)
      "no-console": "error",
    },
  },
  { files: ["scripts/**"], rules: { "no-console": "off" } },
  // a preload has to be CommonJS
  { files: ["**/*.cjs"], rules: { "@typescript-eslint/no-require-imports": "off" } },
  { ignores: [".next/**", "next-env.d.ts", "test-results/**"] },
];

export default config;
