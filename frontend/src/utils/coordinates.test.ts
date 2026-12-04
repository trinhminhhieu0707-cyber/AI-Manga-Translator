import { describe, it, expect } from 'vitest';
import {
  MIN_BBOX_SIZE_PX,
  normalizeBbox,
  clampBboxToBounds,
  clientToImageCoords,
  imageToClientCoords,
  moveBboxByClientDelta,
  resizeBboxByHandle,
  createBboxFromDrag,
  isPointInsideBbox,
  formatBbox,
  computeReorderOnListMove,
  computeReorderToExplicitPosition,
  computeReorderFromClickSequence,
  clientXToSplitPercent,
  imageXToSplitPercent,
  computeSplitClipInset,
} from './coordinates';

function makeScaledRect(
  baseWidth: number,
  baseHeight: number,
  zoom: number,
  panX = 0,
  panY = 0
): DOMRect {
  const left = 100 + panX;
  const top = 50 + panY;
  const width = baseWidth * zoom;
  const height = baseHeight * zoom;
  return {
    left,
    top,
    width,
    height,
    right: left + width,
    bottom: top + height,
    x: left,
    y: top,
    toJSON: () => ({}),
  } as DOMRect;
}

describe('coordinates utils', () => {
  it('normalizes inverted bounding box correctly', () => {
    const inverted = [100, 200, 50, 80];
    expect(normalizeBbox(inverted)).toEqual([50, 80, 100, 200]);
  });

  it('converts client <-> image coords accurately across multiple zoom & pan levels', () => {
    const origW = 800;
    const origH = 1200;
    for (const [zoom, panX, panY] of [
      [0.5, 0, 0],
      [1.0, 40, -20],
      [2.0, -60, 80],
      [2.5, 120, 45],
    ] as const) {
      const rect = makeScaledRect(400, 600, zoom, panX, panY);
      const targetImgX = 320;
      const targetImgY = 740;
      const client = imageToClientCoords(targetImgX, targetImgY, rect, origW, origH);
      const back = clientToImageCoords(client.x, client.y, rect, origW, origH);
      expect(back).toEqual({ x: targetImgX, y: targetImgY });

      expect(clientToImageCoords(rect.left - 50, rect.top - 50, rect, origW, origH)).toEqual({
        x: 0,
        y: 0,
      });
      expect(
        clientToImageCoords(rect.right + 100, rect.bottom + 100, rect, origW, origH)
      ).toEqual({ x: origW, y: origH });
    }
  });

  it('moves bbox rigidly across zoom levels and clamps at image borders without squishing', () => {
    const origW = 800;
    const origH = 1200;
    const origBbox: [number, number, number, number] = [100, 200, 260, 320];

    const rectZ2 = makeScaledRect(400, 600, 2.0);
    expect(moveBboxByClientDelta(origBbox, 50, -40, rectZ2, origW, origH)).toEqual([
      150, 160, 310, 280,
    ]);

    const rectZ05 = makeScaledRect(400, 600, 0.5);
    expect(moveBboxByClientDelta(origBbox, 25, 15, rectZ05, origW, origH)).toEqual([
      200, 260, 360, 380,
    ]);

    const clampedBR = moveBboxByClientDelta(origBbox, 900, 1500, rectZ2, origW, origH);
    expect(clampedBR).toEqual([640, 1080, 800, 1200]);

    const clampedTL = moveBboxByClientDelta(origBbox, -500, -500, rectZ2, origW, origH);
    expect(clampedTL).toEqual([0, 0, 160, 120]);
  });

  it('resizes bbox via all handles at various zooms with min-size and image bounds clamping', () => {
    const origW = 800;
    const origH = 1200;
    const origBbox: [number, number, number, number] = [100, 200, 300, 400];

    const rectZ25 = makeScaledRect(400, 600, 2.5);
    expect(resizeBboxByHandle(origBbox, 'se', 50, 100, rectZ25, origW, origH)).toEqual([
      100, 200, 340, 480,
    ]);

    expect(resizeBboxByHandle(origBbox, 'nw', -500, -500, rectZ25, origW, origH)).toEqual([
      0, 0, 300, 400,
    ]);

    const minCollapsed = resizeBboxByHandle(origBbox, 'w', 1000, 0, rectZ25, origW, origH);
    expect(minCollapsed[2] - minCollapsed[0]).toBe(MIN_BBOX_SIZE_PX);
    expect(minCollapsed).toEqual([300 - MIN_BBOX_SIZE_PX, 200, 300, 400]);

    expect(resizeBboxByHandle(origBbox, 'e', 2000, 0, rectZ25, origW, origH)).toEqual([
      100, 200, 800, 400,
    ]);

    expect(resizeBboxByHandle(origBbox, 'n', 0, -25, rectZ25, origW, origH)).toEqual([
      100, 180, 300, 400,
    ]);
    expect(resizeBboxByHandle(origBbox, 's', 0, 2000, rectZ25, origW, origH)).toEqual([
      100, 200, 300, 1200,
    ]);
  });

  it('creates and validates dragged bbox within bounds and rejects tiny drags', () => {
    expect(clampBboxToBounds([-20, -10, 120, 80], 800, 1200)).toEqual([0, 0, 120, 80]);
    expect(clampBboxToBounds([10, 10, 14, 50], 800, 1200)).toBeNull();
    expect(createBboxFromDrag({ x: 300, y: 400 }, { x: 100, y: 200 }, 800, 1200)).toEqual([
      100, 200, 300, 400,
    ]);
    expect(createBboxFromDrag({ x: 50, y: 50 }, { x: 53, y: 54 }, 800, 1200)).toBeNull();
  });

  it('checks point inside bbox and formats bbox cleanly', () => {
    const bbox: [number, number, number, number] = [10, 20, 100, 120];
    expect(isPointInsideBbox(50, 50, bbox)).toBe(true);
    expect(isPointInsideBbox(5, 50, bbox)).toBe(false);
    expect(formatBbox([10, 20, 110, 220])).toBe('[10, 20] (100×200px)');
  });

  it('computes contiguous 1..N reorder payloads for drag-drop, jump-to-order, and click-sequence', () => {
    const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 'd' }];
    expect(computeReorderOnListMove(items, 'c', 'a')).toEqual([
      { bubble_id: 'c', reading_order: 1 },
      { bubble_id: 'a', reading_order: 2 },
      { bubble_id: 'b', reading_order: 3 },
      { bubble_id: 'd', reading_order: 4 },
    ]);
    expect(computeReorderToExplicitPosition(items, 'd', 2)).toEqual([
      { bubble_id: 'a', reading_order: 1 },
      { bubble_id: 'd', reading_order: 2 },
      { bubble_id: 'b', reading_order: 3 },
      { bubble_id: 'c', reading_order: 4 },
    ]);
    expect(computeReorderFromClickSequence(items, ['d', 'b'])).toEqual([
      { bubble_id: 'd', reading_order: 1 },
      { bubble_id: 'b', reading_order: 2 },
      { bubble_id: 'a', reading_order: 3 },
      { bubble_id: 'c', reading_order: 4 },
    ]);
  });

  it('computes before/after split percentage identically across 50%, 100%, 200% zoom and pan', () => {
    const origW = 800;
    const origH = 1200;
    for (const [zoom, panX] of [
      [0.5, 0],
      [1.0, 45],
      [2.0, -70],
    ] as const) {
      const rect = makeScaledRect(400, 600, zoom, panX, 20);
      const midClient = imageToClientCoords(400, 0, rect, origW, origH);
      expect(clientXToSplitPercent(midClient.x, rect, origW, origH)).toBe(50);

      const q3Client = imageToClientCoords(600, 0, rect, origW, origH);
      expect(clientXToSplitPercent(q3Client.x, rect, origW, origH)).toBe(75);
      expect(computeSplitClipInset(75)).toBe('inset(0 25.00% 0 0)');

      expect(clientXToSplitPercent(rect.left - 80, rect, origW, origH)).toBe(0);
      expect(clientXToSplitPercent(rect.right + 80, rect, origW, origH)).toBe(100);
      expect(imageXToSplitPercent(-10, origW)).toBe(0);
    }
  });
});
