import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        bpjs: {
          50: "#eefaf6",
          100: "#d6f2e8",
          500: "#0d9468",
          600: "#0a7854",
          700: "#085f43",
          900: "#063b2a",
        },
      },
    },
  },
  plugins: [],
};
export default config;
