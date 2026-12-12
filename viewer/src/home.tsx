import { useEffect, useRef } from "react";
import { ArrowRight } from "lucide-react";
import { Button } from "./ui";

// Project a ribbon around a figure eight onto a fixed grid of mono glyphs.
// Paint once at high resolution. There is no animation loop or remote asset.
function Paths() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    document.fonts.load("14px GeistMono").then(() => {
      const ctx = canvas.getContext("2d")!;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.font = "500 14px GeistMono";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const cells = new Map<number, [number, number]>();
      for (let i = 0; i < 1800; i++) {
        const t = (i * Math.PI) / 900;
        const dx = 76 * Math.cos(t),
          dy = 31 * Math.cos(2 * t),
          len = Math.hypot(dx, dy);
        const depth = Math.cos(t);
        const width = 7.2 + 1.5 * Math.cos(t * 2 + 0.9);
        for (let j = -70; j <= 70; j++) {
          const k = j / 70;
          const x = Math.round(90 + 76 * Math.sin(t) - (k * width * dy) / len);
          const y = Math.round(
            24 + 15.5 * Math.sin(2 * t) + ((k * width * dx) / len) * 0.75,
          );
          const z = depth * 2 + Math.sqrt(1 - k * k) * 0.7;
          const light =
            (0.18 + 0.82 * Math.sqrt(1 - k * k)) *
            (0.62 +
              0.22 * Math.sin(t * 3 - k * 1.6) +
              0.16 * Math.sin(6 * t + k * 1.1));
          const p = x + 180 * y;
          if ((cells.get(p)?.[0] ?? -4) < z) cells.set(p, [z, light]);
        }
      }
      for (const [p, [z, light]] of cells) {
        const x = p % 180,
          y = Math.floor(p / 180);
        const brightness = Math.min(
          1,
          light * (0.98 + 0.12 * z) + 0.055 * Math.sin(x * 42.7 + y * 15.6),
        );
        ctx.fillStyle =
          `rgba(` +
          Math.round(25 + brightness * 44) +
          ", " +
          Math.round(93 + brightness * 72) +
          ", 255, " +
          Math.max(0.12, brightness * 1.45) +
          ")";
        ctx.fillText(
          "·:;=+x*%#@"[Math.min(9, Math.max(0, Math.floor(brightness * 11)))],
          x * 9,
          y * 13.5,
        );
      }
    });
  }, []);
  return (
    <canvas
      width="1620"
      height="648"
      ref={ref}
      className="paths"
      aria-hidden="true"
    />
  );
}
export function Home({
  open,
  example,
}: {
  open: () => void;
  example: () => void;
}) {
  return (
    <main className="home">
      <Paths />
      <h1>Bisim</h1>
      <p>Compare two versions of your app.</p>
      <Button size="large" onClick={open}>
        Open project <ArrowRight />
      </Button>
      <Button variant="muted" onClick={example}>
        View example
      </Button>
    </main>
  );
}
