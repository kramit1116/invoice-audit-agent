import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  { ignores: [".next/**", "next-env.d.ts", "src/lib/api-types.ts", "playwright-report/**"] },
  ...next,
  ...typescript,
];

export default config;
