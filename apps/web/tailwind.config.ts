import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/lib/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        elevated: "var(--bg-elevated)",
        primary: "var(--text-primary)",
        secondary: "var(--text-secondary)",
        subtle: "var(--border-subtle)",
        trust: {
          DEFAULT: "var(--accent-trust)",
          fg: "var(--accent-trust-fg)",
        },
        status: {
          pass: "var(--status-pass)",
          warn: "var(--status-warn)",
          danger: "var(--status-danger)",
        },
        focus: "var(--focus-ring)",
      },
    },
  },
  plugins: [],
};

export default config;
