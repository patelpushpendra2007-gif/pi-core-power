import type { Config } from "tailwindcss";

const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./app/**/*.tsx", "./components/**/*.tsx"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        bg: token("bg"), panel: token("panel"), line: token("line"), ink: token("ink"), dim: token("dim"),
        green: token("green"), cyan: token("cyan"), red: token("red"), amber: token("amber"),
      },
      fontFamily: {
        sans: ["Inter Variable", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono Variable", "ui-monospace", "monospace"],
      },
    },
  },
} satisfies Config;
