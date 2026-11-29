// Tema do painel (antes inline em static/stitch_dashboard.html para o CDN do Tailwind).
// Gerar o CSS: ver tools/tailwind/README.md
module.exports = {
  "content": { "relative": true, "files": [
    "../../static/stitch_dashboard.html",
    "../../static/*.js",
    "../../static/painel/*.js",
    "../../src/web_server.py"
  ] },
  "darkMode": "class",
  "theme": {
    "extend": {
      "colors": {
        "secondary-fixed-dim": "#cfcbc1",
        "surface-container": "#e9e5dc",
        "surface-container-lowest": "#ffffff",
        "surface-container-low": "#efece5",
        "outline-variant": "#d6d0c3",
        "secondary": "#5a5d66",
        "primary-fixed-dim": "#f4bfa6",
        "tertiary-container": "#9a6a00",
        "surface-tint": "#c43d10",
        "error-container": "#f9dedc",
        "surface-bright": "#f5f3ee",
        "on-secondary": "#ffffff",
        "surface-dim": "#d3cdbf",
        "tertiary-fixed-dim": "#e9c278",
        "primary-container": "#17181b",
        "surface-variant": "#dad4c7",
        "on-primary-fixed": "#4a1503",
        "on-surface": "#17181b",
        "secondary-fixed": "#e6e3dc",
        "on-tertiary": "#ffffff",
        "inverse-surface": "#232427",
        "on-secondary-fixed": "#1d1f24",
        "surface": "#f5f3ee",
        "on-primary": "#ffffff",
        "background": "#f5f3ee",
        "primary": "#c43d10",
        "surface-container-high": "#e2ddd2",
        "primary-fixed": "#fbe4d8",
        "on-error": "#ffffff",
        "on-tertiary-fixed": "#2b1b00",
        "on-secondary-container": "#4a4d55",
        "on-primary-container": "#f5f3ee",
        "surface-container-highest": "#dad4c7",
        "on-tertiary-container": "#fff1d6",
        "on-error-container": "#7a1610",
        "error": "#b3261e",
        "on-background": "#17181b",
        "tertiary-fixed": "#f6e3bc",
        "inverse-on-surface": "#f2efe8",
        "tertiary": "#7a5200",
        "on-secondary-fixed-variant": "#44474f",
        "on-tertiary-fixed-variant": "#5e3f00",
        "on-primary-fixed-variant": "#8a2b07",
        "outline": "#85868c",
        "inverse-primary": "#ff9b73",
        "secondary-container": "#e6e3dc",
        "on-surface-variant": "#55575e"
      },
      "borderRadius": {
        "DEFAULT": "0.5rem",
        "md": "0.5rem",
        "lg": "0.75rem",
        "xl": "0.875rem",
        "2xl": "1rem",
        "full": "9999px"
      },
      "boxShadow": {
        "sm": "0 1px 0 rgba(23,24,27,.04)",
        "DEFAULT": "0 1px 0 rgba(23,24,27,.05)",
        "md": "0 1px 0 rgba(23,24,27,.05), 0 6px 18px -10px rgba(23,24,27,.18)",
        "lg": "0 1px 0 rgba(23,24,27,.06), 0 14px 32px -18px rgba(23,24,27,.35)",
        "xl": "0 18px 40px -20px rgba(23,24,27,.35)",
        "2xl": "0 24px 60px -24px rgba(23,24,27,.45), 0 0 0 1px rgba(23,24,27,.06)"
      },
      "spacing": {
        "space-xl": "1.75rem",
        "space-xs": "0.25rem",
        "space-md": "0.75rem",
        "space-2xl": "2.5rem",
        "gutter": "1rem",
        "space-sm": "0.5rem",
        "space-lg": "1.25rem",
        "gutter-desktop": "1.5rem",
        "margin-desktop": "2.5rem",
        "margin": "1rem"
      },
      "fontFamily": {
        "sans": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "headline-sm": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "label-sm": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "headline-lg-mobile": [
          "Newsreader",
          "Georgia",
          "serif"
        ],
        "headline-xl": [
          "Newsreader",
          "Georgia",
          "serif"
        ],
        "body-md": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "headline-md": [
          "Newsreader",
          "Georgia",
          "serif"
        ],
        "label-md": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "body-sm": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "headline-lg": [
          "Newsreader",
          "Georgia",
          "serif"
        ],
        "body-lg": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ],
        "label-lg": [
          "Geist",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif"
        ]
      },
      "fontSize": {
        "headline-sm": [
          "16px",
          {
            "lineHeight": "22px",
            "letterSpacing": "-0.01em",
            "fontWeight": "600"
          }
        ],
        "label-sm": [
          "11px",
          {
            "lineHeight": "14px",
            "letterSpacing": "0.04em",
            "fontWeight": "600"
          }
        ],
        "headline-lg-mobile": [
          "27px",
          {
            "lineHeight": "32px",
            "letterSpacing": "-0.015em",
            "fontWeight": "600"
          }
        ],
        "headline-xl": [
          "38px",
          {
            "lineHeight": "42px",
            "letterSpacing": "-0.025em",
            "fontWeight": "600"
          }
        ],
        "body-md": [
          "14px",
          {
            "lineHeight": "20px",
            "fontWeight": "400"
          }
        ],
        "headline-md": [
          "22px",
          {
            "lineHeight": "28px",
            "letterSpacing": "-0.01em",
            "fontWeight": "600"
          }
        ],
        "label-md": [
          "12px",
          {
            "lineHeight": "16px",
            "letterSpacing": "0.01em",
            "fontWeight": "600"
          }
        ],
        "body-sm": [
          "12px",
          {
            "lineHeight": "16px",
            "fontWeight": "400"
          }
        ],
        "headline-lg": [
          "29px",
          {
            "lineHeight": "34px",
            "letterSpacing": "-0.02em",
            "fontWeight": "600"
          }
        ],
        "body-lg": [
          "15px",
          {
            "lineHeight": "22px",
            "fontWeight": "500"
          }
        ],
        "label-lg": [
          "14px",
          {
            "lineHeight": "18px",
            "fontWeight": "600"
          }
        ]
      }
    }
  }
};
