import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

/**
 * Calculates W3C WCAG 2.1 relative luminance for an sRGB hex color.
 * https://www.w3.org/TR/WCAG21/#dfn-relative-luminance
 */
function getRelativeLuminance(hex: string): number {
  const cleanHex = hex.replace('#', '');
  const r = parseInt(cleanHex.substring(0, 2), 16) / 255;
  const g = parseInt(cleanHex.substring(2, 4), 16) / 255;
  const b = parseInt(cleanHex.substring(4, 6), 16) / 255;

  const toLinear = (c: number) =>
    c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);

  return (
    0.2126 * toLinear(r) +
    0.7152 * toLinear(g) +
    0.0722 * toLinear(b)
  );
}

/**
 * Calculates WCAG 2.1 contrast ratio between two colors.
 * https://www.w3.org/TR/WCAG21/#dfn-contrast-ratio
 */
function getContrastRatio(hex1: string, hex2: string): number {
  const l1 = getRelativeLuminance(hex1);
  const l2 = getRelativeLuminance(hex2);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

describe('Design Tokens WCAG 2.1 AA Contrast Verification', () => {
  // Light Mode Tokens
  const lightTokens = {
    paper: '#FFF9EC',
    surface: '#FFFFFF',
    ink: '#1B1B1F',
    inkSoft: '#5A5A66',
    primary: '#FF5A5F',
    accentYellow: '#FFD93D',
    accentBlue: '#3D8BFF',
    accentGreen: '#2DC98A',
    accentPink: '#FF8FB8',
    danger: '#DC2626',
    white: '#FFFFFF',
  };

  // Dark Mode Tokens
  const darkTokens = {
    paper: '#16161A',
    surface: '#222228',
    ink: '#F4F4F6',
    inkSoft: '#A0A0B0',
    primary: '#FF5A5F',
    danger: '#DC2626',
  };

  describe('Light Mode Text Contrast (Minimum 4.5:1 for WCAG AA normal text)', () => {
    it('ink on surface (card/panel) must exceed 7:1 (WCAG AAA)', () => {
      const ratio = getContrastRatio(lightTokens.ink, lightTokens.surface);
      expect(ratio).toBeGreaterThanOrEqual(7.0);
    });

    it('ink-soft on surface must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.inkSoft, lightTokens.surface);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('ink on paper (page background) must exceed 7:1 (WCAG AAA)', () => {
      const ratio = getContrastRatio(lightTokens.ink, lightTokens.paper);
      expect(ratio).toBeGreaterThanOrEqual(7.0);
    });

    it('ink-soft on paper must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.inkSoft, lightTokens.paper);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('ink on accent-yellow badge must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.ink, lightTokens.accentYellow);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('ink on accent-green badge must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.ink, lightTokens.accentGreen);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('ink on accent-blue badge must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.ink, lightTokens.accentBlue);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('white on danger button/badge must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(lightTokens.white, lightTokens.danger);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });
  });

  describe('Dark Mode Text Contrast (Minimum 4.5:1 for WCAG AA normal text)', () => {
    it('ink on surface in dark mode must exceed 7:1 (WCAG AAA)', () => {
      const ratio = getContrastRatio(darkTokens.ink, darkTokens.surface);
      expect(ratio).toBeGreaterThanOrEqual(7.0);
    });

    it('ink-soft on surface in dark mode must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(darkTokens.inkSoft, darkTokens.surface);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it('ink on paper in dark mode must exceed 7:1 (WCAG AAA)', () => {
      const ratio = getContrastRatio(darkTokens.ink, darkTokens.paper);
      expect(ratio).toBeGreaterThanOrEqual(7.0);
    });

    it('ink-soft on paper in dark mode must exceed 4.5:1 (WCAG AA)', () => {
      const ratio = getContrastRatio(darkTokens.inkSoft, darkTokens.paper);
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });
  });

  describe('Manga Panel CSS Rules: Zero Blur / Hard Shadows Only', () => {
    it('index.html must default to light mode (no forced class="dark")', () => {
      const indexHtmlPath = path.resolve(__dirname, '../../index.html');
      const htmlContent = fs.readFileSync(indexHtmlPath, 'utf-8');
      expect(htmlContent).not.toMatch(/<html[^>]*class=["'][^"']*dark/i);
      expect(htmlContent).not.toMatch(/class=["'][^"']*bg-slate-950/i);
    });

    it('workspace canvas defines project token --canvas without hardcoded hex or dark classes', () => {
      const cssPath = path.resolve(__dirname, '../index.css');
      const modalPath = path.resolve(__dirname, '../components/pages/PagePreviewModal.tsx');
      const cssContent = fs.readFileSync(cssPath, 'utf-8');
      const modalContent = fs.readFileSync(modalPath, 'utf-8');
      expect(cssContent).toContain('--canvas:');
      expect(modalContent).toContain('bg-canvas');
      expect(modalContent).not.toMatch(/#E6E4DC|#1E1E24|dark:/i);
    });

    it('index.css must not contain blurred shadows or glow filters', () => {
      const indexCssPath = path.resolve(__dirname, '../index.css');
      const cssContent = fs.readFileSync(indexCssPath, 'utf-8');
      expect(cssContent).not.toContain('backdrop-filter: blur');
      expect(cssContent).not.toContain('filter: drop-shadow');
      // All --shadow-hard variables must have 0 blur radius
      const shadowVarRegex = /--shadow-hard(-[a-z]+)?:\s*(\d+)px\s+(\d+)px\s+(\d+)px/g;
      let match;
      while ((match = shadowVarRegex.exec(cssContent)) !== null) {
        const blurRadius = match[4];
        expect(Number(blurRadius)).toBe(0);
      }
    });
  });
});
