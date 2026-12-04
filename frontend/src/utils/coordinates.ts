/**
 * Shared coordinate & geometry transformation utilities between original image
 * pixel space and scaled/panned viewport display space (Spec v3 M2b).
 *
 * Rules:
 * - Original image coordinates [x1, y1, x2, y2] are pure pixels of original image.
 * - Minimum valid bubble size matches backend MIN_BBOX_SIZE_PX = 8.
 * - Both move & 8-handle resize clamp strictly inside [0..imageWidth, 0..imageHeight].
 */

export const MIN_BBOX_SIZE_PX = 8;

export type BboxTuple = [number, number, number, number];
export type ResizeHandle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w';

export interface Bbox {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export function normalizeBbox(
  bbox: [number, number, number, number] | number[]
): BboxTuple {
  if (!bbox || bbox.length < 4) {
    return [0, 0, 0, 0];
  }
  const x1 = Math.min(bbox[0]!, bbox[2]!);
  const y1 = Math.min(bbox[1]!, bbox[3]!);
  const x2 = Math.max(bbox[0]!, bbox[2]!);
  const y2 = Math.max(bbox[1]!, bbox[3]!);
  return [Math.round(x1), Math.round(y1), Math.round(x2), Math.round(y2)];
}

/**
 * Clamp a bbox inside [0..imageWidth, 0..imageHeight].
 * Returns null if resulting width or height is smaller than minSize.
 */
export function clampBboxToBounds(
  bbox: BboxTuple | number[],
  imageWidth: number,
  imageHeight: number,
  minSize: number = MIN_BBOX_SIZE_PX
): BboxTuple | null {
  if (!bbox || bbox.length < 4 || imageWidth <= 0 || imageHeight <= 0) {
    return null;
  }
  const norm = normalizeBbox(bbox);
  const x1 = Math.max(0, Math.min(imageWidth, norm[0]));
  const y1 = Math.max(0, Math.min(imageHeight, norm[1]));
  const x2 = Math.max(0, Math.min(imageWidth, norm[2]));
  const y2 = Math.max(0, Math.min(imageHeight, norm[3]));
  if (x2 - x1 < minSize || y2 - y1 < minSize) {
    return null;
  }
  return [Math.round(x1), Math.round(y1), Math.round(x2), Math.round(y2)];
}

/**
 * Compute pixel-per-client-px ratio from a rendered element's bounding rect.
 * Because getBoundingClientRect() already includes CSS `scale(zoom)` and `translate(pan)`,
 * `imageWidth / rect.width` stays accurate at any zoom & pan level.
 */
export function computeDisplayScale(
  rect: Pick<DOMRect, 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): { scaleX: number; scaleY: number } {
  if (rect.width <= 0 || rect.height <= 0 || imageWidth <= 0 || imageHeight <= 0) {
    return { scaleX: 1, scaleY: 1 };
  }
  return {
    scaleX: imageWidth / rect.width,
    scaleY: imageHeight / rect.height,
  };
}

export function clientToImageCoords(
  clientX: number,
  clientY: number,
  rect: Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): { x: number; y: number } {
  if (rect.width <= 0 || rect.height <= 0) {
    return { x: 0, y: 0 };
  }
  const relX = clientX - rect.left;
  const relY = clientY - rect.top;

  const { scaleX, scaleY } = computeDisplayScale(rect, imageWidth, imageHeight);

  const imgX = Math.max(0, Math.min(imageWidth, relX * scaleX));
  const imgY = Math.max(0, Math.min(imageHeight, relY * scaleY));

  return { x: Math.round(imgX), y: Math.round(imgY) };
}

export function imageToClientCoords(
  imageX: number,
  imageY: number,
  rect: Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): { x: number; y: number } {
  if (imageWidth <= 0 || imageHeight <= 0) {
    return { x: 0, y: 0 };
  }
  const scaleX = rect.width / imageWidth;
  const scaleY = rect.height / imageHeight;

  return {
    x: rect.left + imageX * scaleX,
    y: rect.top + imageY * scaleY,
  };
}

export function clientDeltaToImageDelta(
  dxClient: number,
  dyClient: number,
  rect: Pick<DOMRect, 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): { dx: number; dy: number } {
  const { scaleX, scaleY } = computeDisplayScale(rect, imageWidth, imageHeight);
  const safeDx = Number.isFinite(dxClient) ? dxClient : 0;
  const safeDy = Number.isFinite(dyClient) ? dyClient : 0;
  return {
    dx: safeDx * scaleX,
    dy: safeDy * scaleY,
  };
}

/**
 * Translate a bbox rigidly by a screen/client drag delta while preserving width/height
 * and clamping strictly inside [0..imageWidth, 0..imageHeight].
 */
export function moveBboxByClientDelta(
  origBbox: BboxTuple,
  dxClient: number,
  dyClient: number,
  rect: Pick<DOMRect, 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): BboxTuple {
  const [ox1, oy1, ox2, oy2] = normalizeBbox(origBbox);
  const w = Math.min(imageWidth, ox2 - ox1);
  const h = Math.min(imageHeight, oy2 - oy1);

  const { dx, dy } = clientDeltaToImageDelta(
    dxClient,
    dyClient,
    rect,
    imageWidth,
    imageHeight
  );

  const x1 = Math.max(0, Math.min(imageWidth - w, ox1 + dx));
  const y1 = Math.max(0, Math.min(imageHeight - h, oy1 + dy));
  return [
    Math.round(x1),
    Math.round(y1),
    Math.round(x1 + w),
    Math.round(y1 + h),
  ];
}

/**
 * Resize a bbox using one of 8 handles at any zoom level, clamping within page bounds
 * and preventing handles from inverting or shrinking below minSize.
 */
export function resizeBboxByHandle(
  origBbox: BboxTuple,
  handle: ResizeHandle,
  dxClient: number,
  dyClient: number,
  rect: Pick<DOMRect, 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number,
  minSize: number = MIN_BBOX_SIZE_PX
): BboxTuple {
  const [ox1, oy1, ox2, oy2] = normalizeBbox(origBbox);
  const { dx, dy } = clientDeltaToImageDelta(
    dxClient,
    dyClient,
    rect,
    imageWidth,
    imageHeight
  );

  let x1 = ox1;
  let y1 = oy1;
  let x2 = ox2;
  let y2 = oy2;

  if (handle.includes('w')) {
    x1 = Math.max(0, Math.min(ox2 - minSize, ox1 + dx));
  }
  if (handle.includes('e')) {
    x2 = Math.min(imageWidth, Math.max(ox1 + minSize, ox2 + dx));
  }
  if (handle.includes('n')) {
    y1 = Math.max(0, Math.min(oy2 - minSize, oy1 + dy));
  }
  if (handle.includes('s')) {
    y2 = Math.min(imageHeight, Math.max(oy1 + minSize, oy2 + dy));
  }

  return [
    Math.round(x1),
    Math.round(y1),
    Math.round(x2),
    Math.round(y2),
  ];
}

/**
 * Build a clamped bbox from two image-space drag corners, returning null if too small.
 */
export function createBboxFromDrag(
  startPt: { x: number; y: number },
  endPt: { x: number; y: number },
  imageWidth: number,
  imageHeight: number,
  minSize: number = MIN_BBOX_SIZE_PX
): BboxTuple | null {
  return clampBboxToBounds(
    [startPt.x, startPt.y, endPt.x, endPt.y],
    imageWidth,
    imageHeight,
    minSize
  );
}

export function bboxesEqual(a: BboxTuple, b: BboxTuple): boolean {
  return (
    Math.round(a[0]) === Math.round(b[0]) &&
    Math.round(a[1]) === Math.round(b[1]) &&
    Math.round(a[2]) === Math.round(b[2]) &&
    Math.round(a[3]) === Math.round(b[3])
  );
}

export function isPointInsideBbox(
  x: number,
  y: number,
  bbox: [number, number, number, number]
): boolean {
  const [x1, y1, x2, y2] = bbox;
  return x >= x1 && x <= x2 && y >= y1 && y <= y2;
}

export function formatBbox(bbox: [number, number, number, number]): string {
  const [x1, y1, x2, y2] = bbox;
  const w = Math.round(x2 - x1);
  const h = Math.round(y2 - y1);
  return `[${Math.round(x1)}, ${Math.round(y1)}] (${w}×${h}px)`;
}

/**
 * Reorder helpers guaranteeing contiguous 1..N sequence for Drag&Drop and Click-numbering.
 */
export function computeReorderOnListMove<T extends { id: string }>(
  orderedItems: T[],
  fromId: string,
  toId: string
): { bubble_id: string; reading_order: number }[] | null {
  const fromIdx = orderedItems.findIndex((b) => b.id === fromId);
  const toIdx = orderedItems.findIndex((b) => b.id === toId);
  if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return null;

  const next = [...orderedItems];
  const [moved] = next.splice(fromIdx, 1);
  next.splice(toIdx, 0, moved!);
  return next.map((b, idx) => ({ bubble_id: b.id, reading_order: idx + 1 }));
}

export function computeReorderToExplicitPosition<T extends { id: string }>(
  orderedItems: T[],
  targetId: string,
  desiredOrder: number
): { bubble_id: string; reading_order: number }[] | null {
  const curIdx = orderedItems.findIndex((b) => b.id === targetId);
  if (curIdx < 0 || orderedItems.length === 0) return null;
  const clampedTargetIdx = Math.max(
    0,
    Math.min(orderedItems.length - 1, Math.round(desiredOrder) - 1)
  );
  if (clampedTargetIdx === curIdx) return null;

  const next = [...orderedItems];
  const [moved] = next.splice(curIdx, 1);
  next.splice(clampedTargetIdx, 0, moved!);
  return next.map((b, idx) => ({ bubble_id: b.id, reading_order: idx + 1 }));
}

export function computeReorderFromClickSequence<T extends { id: string }>(
  orderedItems: T[],
  clickedIds: string[]
): { bubble_id: string; reading_order: number }[] {
  const clickedSet = new Set(clickedIds);
  const head = clickedIds
    .map((id) => orderedItems.find((b) => b.id === id))
    .filter((b): b is T => Boolean(b));
  const tail = orderedItems.filter((b) => !clickedSet.has(b.id));
  return [...head, ...tail].map((b, idx) => ({
    bubble_id: b.id,
    reading_order: idx + 1,
  }));
}

/**
 * Shared Before/After split slider coordinate conversions reusing clientToImageCoords
 * so split comparisons align pixel-for-pixel with SVG overlays at 50%, 100%, 200%+ zoom & pan.
 */
export function imageXToSplitPercent(imageX: number, imageWidth: number): number {
  if (!Number.isFinite(imageX) || imageWidth <= 0) return 50;
  const pct = (imageX / imageWidth) * 100;
  return Math.max(0, Math.min(100, Math.round(pct * 10) / 10));
}

export function clientXToSplitPercent(
  clientX: number,
  rect: Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>,
  imageWidth: number,
  imageHeight: number
): number {
  if (rect.width <= 0 || imageWidth <= 0) return 50;
  const pt = clientToImageCoords(clientX, rect.top, rect, imageWidth, imageHeight);
  return imageXToSplitPercent(pt.x, imageWidth);
}

export function computeSplitClipInset(splitPercent: number): string {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(splitPercent) ? splitPercent : 50));
  return `inset(0 ${(100 - clamped).toFixed(2)}% 0 0)`;
}
