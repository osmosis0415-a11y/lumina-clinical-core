# Lumina Clinical — Design System (Offline-Hardened Stitch Spec)

**Source:** Adapted from Google Stitch `lumina_clinical_design_system.md` for offline-first clinical safety and zero external CDN egress.  
**Owner:** Antigravity (`feature/antigravity-integration`) · **Stage:** BUILD ONLY (clinical export permanently blocked)

## Overview

**Lumina Clinical** (*"Photograph once. Understand accurately. Write professionally. Verify before release. Less typing. More patient care. No compromise on accuracy, privacy or accountability."*) uses a calm, high-density clinical workspace inspired by Linear, Notion, and Fluent Design across accessible Light Mode (daylight ward clarity) and Dark Mode (night-shift comfort, `Alt+T` toggle).

### Clinical & Security UI Principles
- **Offline-first, zero external requests:** No external CSS/JS CDNs (no Tailwind CDN, no Google Fonts CDN, no icon font CDNs). Uses exact CSS custom properties, crisp system typography fallbacks (`Inter, system-ui, -apple-system, ...` and `Source Code Pro, ui-monospace, ...`), and inline SVGs under strict `Content-Security-Policy: default-src 'none'`.
- **Zero browser persistence for clinical data or tokens:** No `localStorage` or `sessionStorage` on clinical UIs (shared-workstation safety). Session tokens and theme toggle state stay strictly in memory (defaulting theme to `prefers-color-scheme`).
- **Safe DOM rendering:** Zero `innerHTML`, `outerHTML`, `document.write`, or `eval`. All dynamic content uses `document.createElement` + `textContent`.
- **Accountability & honest status:** Never use color as the sole indicator of clinical status; pair every status badge with explicit text and icons. Display `NOT MEASURED` when benchmark metrics are unavailable, distinguish `UNVERIFIED`, `DRAFT_ONLY`, and `QUARANTINED` states clearly, and keep clinical export disabled during BUILD.
- **No identifiable patient data in repository UIs:** Use opaque synthetic encounter identifiers (e.g., `SYNTH-ENC-001`) only.

## Color Tokens

| Token | Light Mode | Dark Mode | Clinical Usage |
|---|---|---|---|
| `--bg` | `#F8FAFC` | `#0B1120` | Workspace canvas |
| `--surface` | `#FFFFFF` | `#0F172A` | Cards, panels, nav rail |
| `--surface-subtle` | `#F1F5F9` | `#1E293B` | Table headers, secondary panels |
| `--surface-hover` | `#E2E8F0` | `#334155` | Interactive hover surface |
| `--primary` | `#0F172A` | `#F8FAFC` | Institutional headings & primary contrast |
| `--on-primary` | `#FFFFFF` | `#0F172A` | Text on primary fill |
| `--accent` | `#0D9488` | `#2DD4BF` | Focused clinical actions & active state |
| `--on-accent` | `#FFFFFF` | `#0F172A` | Text on accent fill |
| `--ink` | `#1E293B` | `#F1F5F9` | Primary body copy |
| `--muted` | `#64748B` | `#94A3B8` | Secondary metadata & labels |
| `--border` | `#E2E8F0` | `#1E293B` | Crisp 1px structural dividers |
| `--border-strong` | `#CBD5E1` | `#334155` | Input borders & emphasized dividers |
| `--ok-bg` / `--ok` | `#DCFCE7` / `#14532D` | `#052E16` / `#86EFAC` | Verified facts, zero-flag state |
| `--warn-bg` / `--warn` | `#FEF3C7` / `#78350F` | `#451A03` / `#FCD34D` | Review required, unverified, BUILD warnings |
| `--crit-bg` / `--crit` | `#FEE2E2` / `#7F1D1D` | `#450A0A` / `#FCA5A5` | Critical discrepancies, quarantine, blocked export |
| `--accent-bg` / `--accent-ink` | `#CCFBF1` / `#134E4A` | `#134E4A` / `#99F6E4` | Active navigation item |

## Layout, Spacing, Shapes & Motion
- **Shell:** Persistent `240px` left navigation rail on desktop (`>= 1024px`), collapsing to a slide-over drawer with backdrop on tablet/smartphone.
- **Workspace Grid:** 12-column fluid desktop grid (`max-width: 1440px`), 4-card KPI strip, `8-col` primary queue/verification canvas + `4-col` capture/session/audit side rail.
- **Scale & Radii:** Strict `4px / 8px` spacing scale; `4px` (`sm`) badges, `6px` (`DEFAULT`) inputs/buttons, `8px` (`md`) cards/tables, `9999px` (`full`) status dots & avatars.
- **Motion:** `100ms ease-out` state changes, `200ms cubic-bezier(0.2, 0, 0, 1)` drawer reveal, honoring `@media (prefers-reduced-motion: reduce)`.
