---
version: "DESIGN.md Pro"
name: ReceiptFlow Enterprise Portal (Ramp-Anchored Finance Design System)
analyzedBy: getdesign.md
source: "https://getdesign.md/design-md/ramp"
license: "getdesign.md License — https://getdesign.md/license"
# Third-party analysis adapted for ReceiptFlow AI Enterprise Portal.
# Keep the analyzedBy, source and license lines when copying or sharing this file.
description: "A quiet, near-monochrome enterprise finance system on crisp white and warm stone surfaces, set in one regular/medium grotesque family with tabular numerals, where a single acid-lime fill marks primary approval/submission actions and charcoal marks navigation and secondary controls."
---

# ReceiptFlow Enterprise Portal — Design System (`DESIGN.md`)

## 1. Visual Theme & Anti-Vibe-Code Guardrails (Ramp + Google Demolab)
- **Atmosphere:** High-trust institutional finance software. Crisp white (`#ffffff`) primary data tables and cards sitting on warm stone (`#f4f2f0`) workspace surfaces, separated by razor-thin hairline borders (`#dfdddb`, `#d2cecb`).
- **Strict Restraint:** Zero neon gradients, zero dark-slate purple glow, zero decorative glassmorphism, zero oversized marketing hero banners inside an operational enterprise tool.
- **Single Accent Discipline:** Acid-lime (`#e4f222` with `#0c0a08` ink) is reserved **strictly** for primary high-intent actions (`Submit Expense`, `Approve & Sync`). Charcoal (`#1a1919` with `#ffffff` ink) marks active portal navigation and secondary actions.

## 2. Color Palette & Semantic Roles
| Token | Hex | Role |
|---|---|---|
| `--rf-primary` | `#e4f222` | Primary CTA fill (Submit, Approve & Sync) |
| `--rf-on-primary` | `#0c0a08` | Text on acid-lime CTA (WCAG AAA contrast) |
| `--rf-ink` | `#0c0a08` | Primary headings, table values, currency totals |
| `--rf-ink-muted` | `#6d6c6b` | Secondary labels, timestamps, metadata (`>= 4.5:1` on white) |
| `--rf-canvas` | `#ffffff` | Cards, data tables, modals, form inputs |
| `--rf-canvas-soft` | `#f4f2f0` | Workspace background, subtle table headers, pills |
| `--rf-hairline` | `#d2cecb` | Input borders, interactive outlines |
| `--rf-card-border` | `#dfdddb` | Card and table container borders |
| `--rf-charcoal` | `#1a1919` | Sidebar active state, secondary buttons, status rail |
| `--rf-on-charcoal` | `#ffffff` | Text on charcoal surfaces |
| `--rf-success-bg` / `--rf-success-ink` | `#ecfdf3` / `#065f46` | Approved / Synced / Healthy badges |
| `--rf-warn-bg` / `--rf-warn-ink` | `#fef9e7` / `#92400e` | Pending Review / Risk Flag / Changes Requested |
| `--rf-danger-bg` / `--rf-danger-ink` | `#fef2f2` / `#991b1b` | Rejected / Failed / Dead-Letter / Page Alert |

## 3. Typography Rules
- **Font Family:** Single versatile grotesque sans-serif (`Plus Jakarta Sans` / `Inter` / system-ui) supporting full Vietnamese diacritics (`NFC`). No 3rd monospace font for numbers or currencies.
- **Tabular Numerals:** Every currency amount (`VND`, `MYR`, `USD`), date, ID, and KPI counter MUST set `font-variant-numeric: tabular-nums`.
- **3-Size Body Discipline:**
  - Page Title (`<h1>`): `24px` / `line-height: 30px`, weight `500`, tracking `-0.02em`.
  - Body / Table / Input: `14px` / `line-height: 20px`, weight `400` (`500` for headers & labels).
  - Compact Metadata / Eyebrow / Badge: `12px` / `line-height: 16px`, weight `500`.

## 4. Layout & Component Principles
- **3-Portal Navigation:** Single compact top utility bar (`56px`) + collapsible left navigation rail (`232px`) separating:
  1. **Employee Portal** (`SUBMITTER`, `REVIEWER`, `ADMIN`)
  2. **Finance & Approval Portal** (`REVIEWER`, `ADMIN`)
  3. **System & Automation Console** (`ADMIN`)
- **Geometry:** Border radii restricted to `6px` (inputs/buttons), `10px` (cards/tables), `9999px` (status pills).
- **Elevation:** Flat hairline borders (`1px solid var(--rf-card-border)`) by default; subtle shadow (`0 1px 2px rgba(12,10,8,0.05)`) only on floating drawers/modals.
