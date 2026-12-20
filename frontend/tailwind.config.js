/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        blueprint: {
          bg: "#0b1220",
          panel: "#111a2e",
          border: "#223254",
          accent: "#38bdf8",
        },
      },
    },
  },
  plugins: [],
};
