import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bubble, BubbleInpaintResult, PanelRegion } from '@/types';
import { useUiStore } from '@/stores/uiStore';
import { REVIEW_REASON_FRIENDLY_LABELS } from '@/utils/bubbleLabels';
import {
  BboxTuple,
  ResizeHandle,
  bboxesEqual,
  clientToImageCoords,
  createBboxFromDrag,
  moveBboxByClientDelta,
  resizeBboxByHandle,
} from '@/utils/coordinates';

interface BubbleOverlayProps {
  width: number;
  height: number;
  bubbles: Bubble[];
  panels?: PanelRegion[];
  inpaintResults?: BubbleInpaintResult[];
  filteredBubbleIds?: Set<string>;
  zoom?: number;
  onUpdateBbox?: (bubbleId: string, bbox: BboxTuple) => void;
  onCreateBox?: (bbox: BboxTuple) => void;
  onReorderClick?: (bubbleId: string) => void;
  onDetachBubbleFrame?: (bubbleId: string) => void;
  onAttachBubbleFrame?: (bubbleId: string) => void;
}

type DragInteraction =
  | {
      kind: 'move';
      bubbleId: string;
      origBbox: BboxTuple;
      draftBbox: BboxTuple;
      startClientX: number;
      startClientY: number;
    }
  | {
      kind: 'resize';
      bubbleId: string;
      handle: ResizeHandle;
      origBbox: BboxTuple;
      draftBbox: BboxTuple;
      startClientX: number;
      startClientY: number;
    }
  | {
      kind: 'draw';
      startPt: { x: number; y: number };
      curPt: { x: number; y: number };
    };

const RESIZE_HANDLES: {
  handle: ResizeHandle;
  cursor: string;
  getPos: (x1: number, y1: number, x2: number, y2: number) => [number, number];
}[] = [
  { handle: 'nw', cursor: 'nwse-resize', getPos: (x1, y1) => [x1, y1] },
  { handle: 'n', cursor: 'ns-resize', getPos: (x1, y1, x2) => [(x1 + x2) / 2, y1] },
  { handle: 'ne', cursor: 'nesw-resize', getPos: (_x1, y1, x2) => [x2, y1] },
  { handle: 'e', cursor: 'ew-resize', getPos: (_x1, y1, x2, y2) => [x2, (y1 + y2) / 2] },
  { handle: 'se', cursor: 'nwse-resize', getPos: (_x1, _y1, x2, y2) => [x2, y2] },
  { handle: 's', cursor: 'ns-resize', getPos: (x1, _y1, x2, y2) => [(x1 + x2) / 2, y2] },
  { handle: 'sw', cursor: 'nesw-resize', getPos: (x1, _y1, _x2, y2) => [x1, y2] },
  { handle: 'w', cursor: 'ew-resize', getPos: (x1, y1, _x2, y2) => [x1, (y1 + y2) / 2] },
];

export const BubbleOverlay: React.FC<BubbleOverlayProps> = ({
  width,
  height,
  bubbles,
  panels = [],
  inpaintResults,
  filteredBubbleIds,
  zoom = 1,
  onUpdateBbox,
  onCreateBox,
  onReorderClick,
  onDetachBubbleFrame,
  onAttachBubbleFrame,
}) => {
  const inpaintResultById = useMemo(
    () => new Map((inpaintResults || []).map((r) => [r.bubble_id, r])),
    [inpaintResults]
  );
  const {
    selectedBubbleId,
    setSelectedBubbleId,
    hoveredBubbleId,
    setHoveredBubbleId,
    showPanelOverlay,
    editorToolMode,
    reorderClickSequence,
  } = useUiStore();

  const svgRef = useRef<SVGSVGElement | null>(null);
  const [interaction, setInteraction] = useState<DragInteraction | null>(null);
  const interactionRef = useRef<DragInteraction | null>(null);

  const updateInteraction = React.useCallback(
    (next: DragInteraction | null) => {
      interactionRef.current = next;
      setInteraction(next);
    },
    []
  );

  const isInteracting = interaction !== null;

  useEffect(() => {
    if (!isInteracting) return;

    const handlePointerMove = (e: PointerEvent) => {
      const svgEl = svgRef.current;
      const cur = interactionRef.current;
      if (!svgEl || !cur) return;
      const rect = svgEl.getBoundingClientRect();

      if (cur.kind === 'move') {
        const nextBbox = moveBboxByClientDelta(
          cur.origBbox,
          e.clientX - cur.startClientX,
          e.clientY - cur.startClientY,
          rect,
          width,
          height
        );
        updateInteraction({ ...cur, draftBbox: nextBbox });
      } else if (cur.kind === 'resize') {
        const nextBbox = resizeBboxByHandle(
          cur.origBbox,
          cur.handle,
          e.clientX - cur.startClientX,
          e.clientY - cur.startClientY,
          rect,
          width,
          height
        );
        updateInteraction({ ...cur, draftBbox: nextBbox });
      } else if (cur.kind === 'draw') {
        const curPt = clientToImageCoords(e.clientX, e.clientY, rect, width, height);
        updateInteraction({ ...cur, curPt });
      }
    };

    const handlePointerUp = () => {
      const cur = interactionRef.current;
      updateInteraction(null);
      if (!cur) return;
      if (cur.kind === 'move' || cur.kind === 'resize') {
        if (!bboxesEqual(cur.origBbox, cur.draftBbox)) {
          onUpdateBbox?.(cur.bubbleId, cur.draftBbox);
        }
        setSelectedBubbleId(cur.bubbleId);
      } else if (cur.kind === 'draw') {
        const created = createBboxFromDrag(cur.startPt, cur.curPt, width, height);
        if (created) {
          onCreateBox?.(created);
        }
      }
    };

    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
    return () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
    };
  }, [isInteracting, width, height, onUpdateBbox, onCreateBox, setSelectedBubbleId, updateInteraction]);

  // Keep handle & stroke sizes consistent visually regardless of zoom
  const invScale = 1 / Math.max(0.35, zoom);
  const handleSize = Math.max(7, Math.min(18, Math.round(11 * invScale)));
  const halfHandle = handleSize / 2;

  const drawDraftBbox: BboxTuple | null =
    interaction?.kind === 'draw'
      ? [
          Math.min(interaction.startPt.x, interaction.curPt.x),
          Math.min(interaction.startPt.y, interaction.curPt.y),
          Math.max(interaction.startPt.x, interaction.curPt.x),
          Math.max(interaction.startPt.y, interaction.curPt.y),
        ]
      : null;

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${width} ${height}`}
      className="absolute inset-0 w-full h-full pointer-events-none select-none"
      style={{ overflow: 'visible' }}
    >
      <defs>
        {/* Pattern for ignored bubbles */}
        <pattern
          id="ignored-stripes"
          width="12"
          height="12"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <line
            x1="0"
            y1="0"
            x2="0"
            y2="12"
            stroke="#9CA3AF"
            strokeWidth="2"
            strokeOpacity="0.4"
          />
        </pattern>
      </defs>

      {/* Draw-new-bubble capture backdrop in draw mode */}
      {editorToolMode === 'draw' && (
        <rect
          data-testid="draw-capture-layer"
          x={0}
          y={0}
          width={width}
          height={height}
          fill="transparent"
          className="cursor-crosshair pointer-events-auto"
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            e.stopPropagation();
            const svgEl = svgRef.current;
            if (!svgEl) return;
            const pt = clientToImageCoords(
              e.clientX,
              e.clientY,
              svgEl.getBoundingClientRect(),
              width,
              height
            );
            updateInteraction({ kind: 'draw', startPt: pt, curPt: pt });
          }}
        />
      )}

      {/* Reference Panels Overlay (if toggled) */}
      {showPanelOverlay &&
        panels.map((panel) => {
          const [px1, py1, px2, py2] = panel.bbox;
          const pw = Math.max(0, px2 - px1);
          const ph = Math.max(0, py2 - py1);
          return (
            <g key={`panel-${panel.panel_id}`} className="transition-opacity">
              <rect
                x={px1}
                y={py1}
                width={pw}
                height={ph}
                fill="none"
                stroke="#6366F1"
                strokeWidth="2.5"
                strokeDasharray="6 4"
                strokeOpacity="0.8"
              />
              <rect
                x={px1}
                y={py1}
                width={Math.min(50, pw)}
                height={20}
                fill="#6366F1"
              />
              <text
                x={px1 + 6}
                y={py1 + 14}
                fill="#FFFFFF"
                fontSize="11"
                fontFamily="monospace"
                fontWeight="bold"
              >
                P{panel.order}
              </text>
            </g>
          );
        })}

      {/* Bubble Bounding Boxes */}
      {bubbles.map((bubble) => {
        const isVisibleByFilter =
          !filteredBubbleIds || filteredBubbleIds.has(bubble.id);
        if (!isVisibleByFilter) return null;

        const isActiveDrag =
          (interaction?.kind === 'move' || interaction?.kind === 'resize') &&
          interaction.bubbleId === bubble.id;
        const [x1, y1, x2, y2] = isActiveDrag
          ? interaction.draftBbox
          : bubble.geometry.bbox;
        const w = Math.max(0, x2 - x1);
        const h = Math.max(0, y2 - y1);
        const isSelected = selectedBubbleId === bubble.id;
        const isHovered = hoveredBubbleId === bubble.id;
        const reorderIdx = reorderClickSequence.indexOf(bubble.id);
        const inpRes = inpaintResultById.get(bubble.id);
        const isRevertedRisk = Boolean(inpRes?.reverted_due_to_risk && !bubble.is_ignored);

        // Styling according to Manga Panel spec
        let strokeColor = '#1A1A1A';
        const strokeWidth = isSelected ? 3.5 : isHovered ? 2.5 : 2;
        let strokeDash = '';
        let fillColor = 'rgba(254, 240, 138, 0.2)'; // Pale yellow

        if (bubble.is_ignored) {
          strokeColor = '#9CA3AF';
          strokeDash = '4 3';
          fillColor = 'url(#ignored-stripes)';
        } else if (isRevertedRisk) {
          strokeColor = '#D97706';
          strokeDash = '5 3';
          fillColor = isSelected
            ? 'rgba(250, 204, 21, 0.45)'
            : 'rgba(245, 158, 11, 0.22)';
        } else if (bubble.suggested_type) {
          strokeColor = '#0D9488'; // Vivid teal highlight for text_free suggestion
          strokeDash = '5 3';
          fillColor = isSelected
            ? 'rgba(20, 184, 166, 0.35)'
            : 'rgba(20, 184, 166, 0.16)';
        } else if (bubble.needs_review) {
          strokeColor = '#EA580C'; // Vivid orange
          fillColor = isSelected
            ? 'rgba(234, 88, 12, 0.35)'
            : 'rgba(234, 88, 12, 0.18)';
        } else if (
          bubble.bubble_type === 'unknown' ||
          bubble.geometry.source_class === 'text_free'
        ) {
          strokeColor = '#4B5563';
          strokeDash = '4 2';
          fillColor = 'rgba(156, 163, 175, 0.15)';
        }

        if (isSelected) {
          fillColor = bubble.is_ignored
            ? 'rgba(156, 163, 175, 0.4)'
            : 'rgba(250, 204, 21, 0.45)';
        }

        if (editorToolMode === 'reorder' && reorderIdx >= 0) {
          strokeColor = '#2563EB';
          fillColor = 'rgba(59, 130, 246, 0.35)';
        }

        // Badge positioning
        const badgeSize = 22;
        const badgeX = Math.max(0, x1);
        const badgeY = Math.max(0, y1 - badgeSize - 2);
        const warnW = 248;
        const warnH = 30;
        const warnX = Math.max(0, Math.min(width - warnW, x1));
        const warnY = y2 + 4 + warnH <= height ? y2 + 4 : Math.max(0, y1 - warnH - 4);

        return (
          <g
            key={bubble.id}
            data-testid={`bubble-box-${bubble.id}`}
            data-reverted-risk={isRevertedRisk ? 'true' : undefined}
            className={
              editorToolMode === 'draw'
                ? 'pointer-events-none opacity-65'
                : editorToolMode === 'reorder'
                ? 'cursor-pointer pointer-events-auto'
                : 'cursor-move pointer-events-auto'
            }
            onPointerDown={(e) => {
              if (e.button !== 0) return;
              if (editorToolMode === 'draw') return;
              e.stopPropagation();

              if (editorToolMode === 'reorder') {
                onReorderClick?.(bubble.id);
                return;
              }

              setSelectedBubbleId(bubble.id);
              const boxTuple: BboxTuple = [
                bubble.geometry.bbox[0],
                bubble.geometry.bbox[1],
                bubble.geometry.bbox[2],
                bubble.geometry.bbox[3],
              ];
              updateInteraction({
                kind: 'move',
                bubbleId: bubble.id,
                origBbox: boxTuple,
                draftBbox: boxTuple,
                startClientX: e.clientX,
                startClientY: e.clientY,
              });
            }}
            onClick={(e) => {
              e.stopPropagation();
              if (editorToolMode === 'select') {
                setSelectedBubbleId(bubble.id);
              }
            }}
            onMouseEnter={() => setHoveredBubbleId(bubble.id)}
            onMouseLeave={() => setHoveredBubbleId(null)}
          >
            {isRevertedRisk && (
              <title>
                Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?
              </title>
            )}
            {/* Bounding box rect */}
            <rect
              x={x1}
              y={y1}
              width={w}
              height={h}
              fill={fillColor}
              stroke={strokeColor}
              strokeWidth={strokeWidth}
              strokeDasharray={strokeDash}
              className="transition-colors duration-75"
            />

            {/* Reading order badge */}
            <g transform={`translate(${badgeX}, ${badgeY})`}>
              <rect
                x="0"
                y="0"
                width={badgeSize + (bubble.reading_order >= 10 ? 6 : 0)}
                height={badgeSize}
                rx="3"
                fill={
                  isSelected
                    ? '#1A1A1A'
                    : isRevertedRisk || bubble.needs_review
                    ? '#EA580C'
                    : '#FFFFFF'
                }
                stroke="#1A1A1A"
                strokeWidth="1.5"
              />
              <text
                x={(badgeSize + (bubble.reading_order >= 10 ? 6 : 0)) / 2}
                y={15}
                textAnchor="middle"
                fill={isSelected || isRevertedRisk || bubble.needs_review ? '#FFFFFF' : '#1A1A1A'}
                fontSize="12"
                fontFamily="sans-serif"
                fontWeight="900"
              >
                {bubble.reading_order}
              </text>
            </g>

            {/* Quick Reorder Sequence Badge */}
            {editorToolMode === 'reorder' && reorderIdx >= 0 && (
              <g transform={`translate(${badgeX + 26}, ${badgeY})`}>
                <rect
                  x="0"
                  y="0"
                  width="34"
                  height={badgeSize}
                  rx="3"
                  fill="#2563EB"
                  stroke="#1A1A1A"
                  strokeWidth="1.5"
                />
                <text
                  x="17"
                  y="15"
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontSize="11"
                  fontWeight="900"
                >
                  →{reorderIdx + 1}
                </text>
              </g>
            )}

            {/* Warning exclamation badge if needs review */}
            {bubble.needs_review && editorToolMode !== 'reorder' && (
              <g
                transform={`translate(${
                  badgeX + badgeSize + (bubble.reading_order >= 10 ? 8 : 2)
                }, ${badgeY})`}
              >
                <title>
                  {bubble.review_reasons.length > 0
                    ? `Cần xem lại chữ: ${bubble.review_reasons
                        .map((r) => REVIEW_REASON_FRIENDLY_LABELS[r]?.label || r)
                        .join(', ')}`
                    : 'Cần xem lại chữ'}
                </title>
                <circle
                  cx="10"
                  cy="11"
                  r="9"
                  fill="#EA580C"
                  stroke="#1A1A1A"
                  strokeWidth="1.5"
                />
                <text
                  x="10"
                  y="15"
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontSize="12"
                  fontWeight="bold"
                >
                  !
                </text>
              </g>
            )}

            {/* Ignored slashed indicator badge */}
            {bubble.is_ignored && editorToolMode !== 'reorder' && (
              <g
                transform={`translate(${
                  badgeX +
                  badgeSize +
                  (bubble.reading_order >= 10 ? 8 : 2) +
                  (bubble.needs_review ? 22 : 0)
                }, ${badgeY})`}
              >
                <rect
                  x="0"
                  y="0"
                  width="20"
                  height="20"
                  rx="3"
                  fill="#6B7280"
                  stroke="#1A1A1A"
                  strokeWidth="1.5"
                />
                <line
                  x1="3"
                  y1="17"
                  x2="17"
                  y2="3"
                  stroke="#FFFFFF"
                  strokeWidth="2"
                />
              </g>
            )}

            {/* Non-silent border-loss revert callout directly on frame */}
            {isRevertedRisk && editorToolMode !== 'reorder' && (
              <g
                data-testid={`frame-reverted-risk-${bubble.id}`}
                transform={`translate(${warnX}, ${warnY})`}
              >
                <rect
                  x="0"
                  y="0"
                  width={warnW}
                  height={warnH}
                  rx="3"
                  fill="#FEF3C7"
                  stroke="#D97706"
                  strokeWidth="1.5"
                />
                <text
                  x="6"
                  y="12"
                  fill="#92400E"
                  fontSize="10"
                  fontFamily="sans-serif"
                  fontWeight="800"
                >
                  {'Chưa xóa vì viền bong bóng có thể bị mất. '}
                </text>
                <text
                  x="6"
                  y="24"
                  fill="#B45309"
                  fontSize="10"
                  fontFamily="sans-serif"
                  fontWeight="900"
                >
                  Xem trước và xóa thử?
                </text>
              </g>
            )}

            {/* 8 Resize Handles when selected in select mode */}
            {isSelected &&
              editorToolMode === 'select' &&
              RESIZE_HANDLES.map(({ handle, cursor, getPos }) => {
                const [hx, hy] = getPos(x1, y1, x2, y2);
                return (
                  <rect
                    key={handle}
                    data-testid={`resize-handle-${bubble.id}-${handle}`}
                    x={hx - halfHandle}
                    y={hy - halfHandle}
                    width={handleSize}
                    height={handleSize}
                    fill="#FFD93D"
                    stroke="#1A1A1A"
                    strokeWidth={Math.max(1.2, 2 * invScale)}
                    style={{ cursor }}
                    className="pointer-events-auto"
                    onPointerDown={(e) => {
                      if (e.button !== 0) return;
                      e.stopPropagation();
                      const origTuple: BboxTuple = [
                        bubble.geometry.bbox[0],
                        bubble.geometry.bbox[1],
                        bubble.geometry.bbox[2],
                        bubble.geometry.bbox[3],
                      ];
                      updateInteraction({
                        kind: 'resize',
                        bubbleId: bubble.id,
                        handle,
                        origBbox: origTuple,
                        draftBbox: origTuple,
                        startClientX: e.clientX,
                        startClientY: e.clientY,
                      });
                    }}
                  />
                );
              })}

            {/* Live dimension pill during move/resize */}
            {isActiveDrag && (
              <g transform={`translate(${x1}, ${Math.min(height - 20, y2 + 4)})`}>
                <rect
                  x="0"
                  y="0"
                  width="92"
                  height="18"
                  rx="3"
                  fill="#1A1A1A"
                />
                <text
                  x="46"
                  y="13"
                  textAnchor="middle"
                  fill="#FFD93D"
                  fontSize="10"
                  fontFamily="monospace"
                  fontWeight="bold"
                >
                  {Math.round(w)}×{Math.round(h)}px
                </text>
              </g>
            )}

            {/* Quick Frame Balloon Detach / Reattach Action directly on selected frame */}
            {isSelected &&
              editorToolMode === 'select' &&
              !isActiveDrag &&
              (bubble.bubble_type === 'speech' || bubble.bubble_type === 'narration') &&
              (bubble.geometry.bubble_bbox ? Boolean(onDetachBubbleFrame) : Boolean(onAttachBubbleFrame)) && (() => {
                const hasBalloon = Boolean(bubble.geometry.bubble_bbox);
                const btnLabel = hasBalloon
                  ? 'Không thuộc bóng thoại nào'
                  : 'Gắn lại bóng thoại';
                const pillW = hasBalloon ? 174 : 132;
                const pillH = 22;
                const baseBelow = isRevertedRisk && warnY > y2 ? warnY + warnH + 4 : y2 + 6;
                const pillY =
                  baseBelow + pillH <= height
                    ? baseBelow
                    : Math.max(2, y1 - pillH - 24);
                const pillX = Math.max(0, Math.min(width - pillW, x1));
                return (
                  <g
                    role="button"
                    aria-label={btnLabel}
                    data-testid={
                      hasBalloon
                        ? `frame-detach-bubble-btn-${bubble.id}`
                        : `frame-attach-bubble-btn-${bubble.id}`
                    }
                    transform={`translate(${pillX}, ${pillY})`}
                    className="cursor-pointer pointer-events-auto"
                    onPointerDown={(e) => {
                      e.stopPropagation();
                    }}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (hasBalloon) {
                        onDetachBubbleFrame?.(bubble.id);
                      } else {
                        onAttachBubbleFrame?.(bubble.id);
                      }
                    }}
                  >
                    <rect
                      x="0"
                      y="0"
                      width={pillW}
                      height={pillH}
                      rx="4"
                      fill={hasBalloon ? '#FFFFFF' : '#FEF3C7'}
                      stroke="#1A1A1A"
                      strokeWidth="1.5"
                    />
                    <text
                      x={pillW / 2}
                      y="15"
                      textAnchor="middle"
                      fill="#1A1A1A"
                      fontSize="11"
                      fontFamily="sans-serif"
                      fontWeight="800"
                    >
                      {btnLabel}
                    </text>
                  </g>
                );
              })()}
          </g>
        );
      })}

      {/* Live Preview Rectangle when drawing a new bubble */}
      {drawDraftBbox && (
        <g className="pointer-events-none">
          <rect
            x={drawDraftBbox[0]}
            y={drawDraftBbox[1]}
            width={Math.max(0, drawDraftBbox[2] - drawDraftBbox[0])}
            height={Math.max(0, drawDraftBbox[3] - drawDraftBbox[1])}
            fill="rgba(59, 130, 246, 0.25)"
            stroke="#2563EB"
            strokeWidth="2.5"
            strokeDasharray="6 3"
          />
          <rect
            x={drawDraftBbox[0]}
            y={Math.max(0, drawDraftBbox[1] - 20)}
            width="86"
            height="18"
            rx="3"
            fill="#2563EB"
          />
          <text
            x={drawDraftBbox[0] + 43}
            y={Math.max(13, drawDraftBbox[1] - 7)}
            textAnchor="middle"
            fill="#FFFFFF"
            fontSize="10"
            fontFamily="monospace"
            fontWeight="bold"
          >
            {Math.round(drawDraftBbox[2] - drawDraftBbox[0])}×
            {Math.round(drawDraftBbox[3] - drawDraftBbox[1])}
          </text>
        </g>
      )}
    </svg>
  );
};
