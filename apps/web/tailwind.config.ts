import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "../../packages/shared/src/**/*.{ts,tsx}"
  ],
  theme: {
    extend: {
      colors: {
        ink: "#0a0e14",
        "ink-light": "#0f1419",
        panel: "#131920",
        "panel-hover": "#1a2230",
        surface: "#1c2433",
        line: "#1e2a3a",
        "line-strong": "#2a3a4e",
        muted: "#6b7a8d",
        accent: "#3b9eff",
        "accent-dim": "#2a7fd4",
        success: "#00c896",
        "success-dim": "#00a67a",
        warning: "#f5a623",
        danger: "#ef4444",
        "danger-dim": "#dc2626",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "sans-serif"],
        mono: ["JetBrains Mono", "SF Mono", "ui-monospace", "monospace"],
      },
      fontSize: {
        "2xs": ["0.65rem", { lineHeight: "1rem" }],
      },
      borderRadius: {
        panel: "0.75rem",
        card: "0.625rem",
        pill: "9999px",
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(59,158,255,0.15), 0 12px 40px rgba(0,0,0,0.35)",
        "inner-glow": "inset 0 1px 0 0 rgba(255,255,255,0.04)",
        depth: "0 2px 8px rgba(0,0,0,0.3), 0 0 1px rgba(0,0,0,0.4)",
      },
      animation: {
        "pulse-slow": "pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite",
      }
    }
  },
  plugins: []
};

export default config;
