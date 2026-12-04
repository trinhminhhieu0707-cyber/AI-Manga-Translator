/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Be Vietnam Pro"', 'sans-serif'],
        display: ['"Shantell Sans"', '"Be Vietnam Pro"', 'sans-serif'],
      },
      colors: {
        paper: 'var(--paper)',
        surface: 'var(--surface)',
        canvas: 'var(--canvas)',
        ink: {
          DEFAULT: 'var(--ink)',
          soft: 'var(--ink-soft)',
        },
        primary: {
          DEFAULT: 'var(--primary)',
          hover: 'var(--primary-hover)',
        },
        accent: {
          yellow: 'var(--accent-yellow)',
          blue: 'var(--accent-blue)',
          green: 'var(--accent-green)',
          pink: 'var(--accent-pink)',
        },
        danger: {
          DEFAULT: 'var(--danger)',
          hover: 'var(--danger-hover)',
        },
      },
      boxShadow: {
        'hard-xs': '1px 1px 0 var(--ink)',
        'hard-sm': '2px 2px 0 var(--ink)',
        'hard': '3px 3px 0 var(--ink)',
        'hard-md': '4px 4px 0 var(--ink)',
        'hard-lg': '5px 5px 0 var(--ink)',
      },
      borderRadius: {
        'panel': '6px',
      },
      borderWidth: {
        'ink': '2px',
      },
    },
  },
  plugins: [],
}
