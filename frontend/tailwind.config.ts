import type { Config } from 'tailwindcss'

const config: Config = {
  darkMode: ['class', '[data-theme="dark"]'],
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: 'var(--bg-canvas)',
        surface: {
          DEFAULT: 'var(--bg-surface)',
          hover: 'var(--bg-surface-hover)',
          active: 'var(--bg-surface-active)',
        },
        elevated: {
          DEFAULT: 'var(--bg-elevated)',
          muted: 'var(--bg-elevated-muted)',
        },
        glass: {
          DEFAULT: 'var(--glass-bg)',
          strong: 'var(--glass-bg-strong)',
          subtle: 'var(--glass-bg-subtle)',
          border: 'var(--glass-border)',
          hairline: 'var(--glass-hairline)',
        },
        border: {
          subtle: 'var(--border-subtle)',
          control: 'var(--border-control)',
          'control-hover': 'var(--border-control-hover)',
          focus: 'var(--border-focus)',
        },
        ink: {
          primary: 'var(--text-primary)',
          secondary: 'var(--text-secondary)',
          muted: 'var(--text-muted)',
          disabled: 'var(--text-disabled)',
          'on-accent': 'var(--text-on-accent)',
        },
        accent: {
          DEFAULT: 'var(--accent-primary)',
          hover: 'var(--accent-primary-hover)',
          active: 'var(--accent-primary-active)',
          soft: 'var(--accent-primary-soft)',
        },
        calibrated: {
          bg: 'var(--calibrated-bg)',
          fg: 'var(--calibrated-fg)',
          border: 'var(--calibrated-border)',
        },
        blind: {
          bg: 'var(--blind-bg)',
          fg: 'var(--blind-fg)',
          border: 'var(--blind-border)',
        },
        admin: {
          bg: 'var(--admin-bg)',
          fg: 'var(--admin-fg)',
          border: 'var(--admin-border)',
        },
        success: {
          bg: 'var(--success-bg)',
          'bg-hover': 'var(--success-bg-hover)',
          fg: 'var(--success-fg)',
          border: 'var(--success-border)',
          solid: 'var(--success-solid)',
        },
        warning: {
          bg: 'var(--warning-bg)',
          'bg-hover': 'var(--warning-bg-hover)',
          fg: 'var(--warning-fg)',
          border: 'var(--warning-border)',
          solid: 'var(--warning-solid)',
        },
        danger: {
          bg: 'var(--danger-bg)',
          'bg-hover': 'var(--danger-bg-hover)',
          fg: 'var(--danger-fg)',
          border: 'var(--danger-border)',
          solid: 'var(--danger-solid)',
          'solid-hover': 'var(--danger-solid-hover)',
        },
        evidence: {
          'idle-bg': 'var(--evidence-idle-bg)',
          'idle-border': 'var(--evidence-idle-border)',
          'active-bg': 'var(--evidence-active-bg)',
          'active-pulse': 'var(--evidence-active-pulse)',
          'active-border': 'var(--evidence-active-border)',
        },
      },
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
      },
      borderRadius: {
        card: 'var(--radius-card)',
        control: 'var(--radius-control)',
        badge: 'var(--radius-badge)',
      },
      boxShadow: {
        card: 'var(--shadow-card)',
        glass: 'var(--shadow-glass)',
        drawer: 'var(--shadow-drawer)',
        floating: 'var(--shadow-floating)',
        dialog: 'var(--shadow-dialog)',
      },
    },
  },
  plugins: [],
}

export default config
