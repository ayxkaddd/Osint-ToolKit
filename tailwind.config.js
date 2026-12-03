// Build: npm run build:css  (writes static/css/tailwind.css, which is committed)
/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: "class",
  content: ["./templates/**/*.html", "./static/js/**/*.js"],
  safelist: [
    // dashboard.js: text-${module.icon_color}-500 (colors come from resources.json)
    { pattern: /^text-(red|pink|purple|blue|green|yellow|orange|indigo|cyan|teal|emerald|gray|white|violet|rose|sky|lime|amber|fuchsia|slate)-(400|500)$/ },
    // username.js: ml-${indent * 4}
    { pattern: /^ml-(0|4|8|12|16|20|24)$/ },
  ],
  theme: {
    extend: {
      fontFamily: {
        mono: ["JetBrains Mono", "monospace"],
      },
      // The app's one set of greys (blue-violet, after Tokyo Night): cards and menus are
      // gray-900, their borders and hovers gray-800, borders of controls gray-700.
      // static/css/*.css use the same values.
      colors: {
        gray: {
          50: "#f7f7fa",
          100: "#eeeff4",
          200: "#dfe0e8",
          300: "#c2c4d2",
          400: "#9a9db2",
          500: "#6e7189",
          600: "#4b4f68",
          700: "#33374d",
          800: "#24283b",
          900: "#14151f",
          950: "#0e0f16",
        },
      },
    },
  },
  plugins: [],
}
