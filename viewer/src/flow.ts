const turn = 2 * Math.PI;
const duration = 12000;
const columns = 352;
const alphabet = "·:;=+x*%#@";
const tile = 18;

// Two equal circular arcs joined by their common internal tangents.
// Travel by distance so a character keeps its pace through the join.
const radius = 218;
const center = 462;
const halfWidth = 62;
const slope = Math.asin(radius / center);
const tangent = center * Math.cos(slope);
const arc = radius * (Math.PI + 2 * slope);
const lobe = 2 * tangent + arc;

function point(distance: number) {
  const side = distance < lobe ? 1 : -1;
  const d = distance % lobe;
  if (d < tangent || d >= tangent + arc) {
    const leg = d < tangent ? 1 : -1;
    const length = leg === 1 ? d : lobe - d;
    const cos = Math.cos(slope),
      sin = Math.sin(slope);
    return {
      x: side * length * cos,
      y: leg * length * sin,
      nx: -sin,
      ny: side * leg * cos,
    };
  }
  const angle = Math.PI / 2 + slope - (d - tangent) / radius;
  const cos = Math.cos(angle),
    sin = Math.sin(angle);
  return {
    x: side * (center + radius * cos),
    y: radius * sin,
    nx: cos,
    ny: side * sin,
  };
}

// Only rasterize the alphabet. No part of the infinity symbol is a still image.
function glyphs() {
  const atlas = document.createElement("canvas");
  atlas.width = alphabet.length * tile;
  atlas.height = tile;
  const ink = atlas.getContext("2d")!;
  ink.textAlign = "center";
  ink.textBaseline = "middle";
  ink.font = "500 15px GeistMono";
  for (let i = 0; i < alphabet.length; i++) {
    ink.fillStyle = `rgb(${25 + 5 * i}, ${91 + 9 * i}, 255)`;
    ink.fillText(alphabet[i], (i + 0.5) * tile, tile / 2);
  }
  return atlas;
}

// Carry every row around the loop. Fade the lateral weave to zero at
// both edges so even the widest part of a fold stays on the same outline.
function section(_: unknown, i: number) {
  const angle = (turn * i) / columns;
  return Array.from({ length: 13 }, (_, j) => {
    const k = (j - 6) / 6;
    const weave = 6 * Math.sin(3 * angle + 1.4 * k) * (1 - k * k);
    const wave =
      0.62 +
      0.22 * Math.sin(4 * angle - 1.9 * k) +
      0.14 * Math.cos(7 * angle + 1.2 * k);
    const grain = 0.075 * Math.sin(i * 42.7 + j * 15.6);
    const light = (0.48 + 0.52 * Math.sqrt(1 - k * k)) * wave + grain;
    return {
      offset: k * halfWidth + weave,
      glyph: tile * Math.min(9, Math.max(1, Math.floor(light * 10.5))),
      opacity: Math.min(1, Math.max(0.34, light * 1.45)),
    };
  });
}

export function createFlow(canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext("2d")!;
  const texture = glyphs();
  const ribbon = Array.from({ length: columns }, section);
  const spacing = (2 * lobe) / columns;
  const cx = canvas.width / 2,
    cy = canvas.height / 2;
  return (elapsed: number) => {
    const progress = ((elapsed % duration) / duration) * columns;
    const shift = Math.floor(progress),
      fraction = progress - shift;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    function draw(start: number, end: number) {
      for (let i = start; i < end; i++) {
        const { x, y, nx, ny } = point(((i % columns) + fraction) * spacing);
        for (const { offset, glyph, opacity } of ribbon[
          (i - shift + columns) % columns
        ]) {
          ctx.globalAlpha = opacity;
          ctx.drawImage(
            texture,
            glyph,
            0,
            tile,
            tile,
            cx + x + nx * offset - tile / 2,
            cy + y + ny * offset - tile / 2,
            tile,
            tile,
          );
        }
      }
    }

    // Cut the crossing out of the back strand before drawing the front.
    draw(columns / 4, (3 * columns) / 4);
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(slope);
    const edge = halfWidth + 7;
    ctx.clearRect(-tangent, -edge, tangent * 2, edge * 2);
    ctx.restore();
    draw((3 * columns) / 4, (5 * columns) / 4);
    ctx.globalAlpha = 1;
  };
}
