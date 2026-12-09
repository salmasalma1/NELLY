import React from "react";

/* ═══════════════════════════════════════════════════════════
   PixelMark — the NELLY brand mark
   A letter N on a 7x7 pixel grid whose diagonal steps down
   like a signal trace. Drawn in currentColor so it works on
   the light landing page and the dark app shell alike.
   ═══════════════════════════════════════════════════════════ */

const GRID = [
  "X.....X",
  "XX....X",
  "X.X...X",
  "X..X..X",
  "X...X.X",
  "X....XX",
  "X.....X",
];

const CELL = 3;

function PixelMark({ size = 22, className = "", title }) {
  const span = GRID.length * CELL;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${span} ${span}`}
      className={className}
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      focusable="false"
      shapeRendering="crispEdges"
    >
      {title && <title>{title}</title>}
      {GRID.map((row, y) =>
        row.split("").map((cell, x) =>
          cell === "X" ? (
            <rect
              key={`${x}-${y}`}
              x={x * CELL}
              y={y * CELL}
              width={CELL}
              height={CELL}
              fill="currentColor"
            />
          ) : null
        )
      )}
    </svg>
  );
}

export default PixelMark;
