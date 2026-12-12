import { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { useMotion } from "./api";
import { IconButton } from "./ui";

export function Mark() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 32 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.5"
      strokeLinecap="round"
    >
      <path d="M12.4 15.9 10.8 17.5A5.8 5.8 0 1 1 10.8 6.5L21.2 17.5A5.8 5.8 0 1 0 21.2 6.5L19.6 8.1" />
    </svg>
  );
}

// Two moving contours following a shallow interference pattern. A small
// pre-rendered alphabet keeps glyph shaping out of the animation loop.
function alphabet() {
  const atlas = document.createElement("canvas");
  atlas.width = 9 * 16;
  atlas.height = 12 * 2;
  const ctx = atlas.getContext("2d")!;
  ctx.font = "500 17px GeistMono";
  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  for (let i = 0; i < 8; i++) {
    ctx.fillStyle = i < 5 ? "#2675f9" : "#549fff";
    ctx.fillText("·:−=+x*#"[i], (i + 0.5) * 18, 12);
  }
  return atlas;
}
function draw(
  canvas: HTMLCanvasElement,
  atlas: HTMLCanvasElement,
  phase: number,
) {
  const w = canvas.width / 2,
    h = canvas.height / 2;
  const ctx = canvas.getContext("2d")!;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let x = 0; x < w; x += 7) {
    const t = x / w,
      edge = Math.abs(t * 2 - 1);
    for (const side of [-1, 1]) {
      const angle = 5.8 * t + phase + side * 0.65;
      const curvature =
        0.19 * Math.sin(angle) + 0.12 * Math.cos(t * 9.8 - phase * 0.74);
      const center =
        h * (0.62 + 0.12 * Math.sin(3.3 * t - phase * 0.43) + side * curvature);
      const radius = h * (0.1 + 0.13 * edge + 0.035 * Math.cos(2 * angle));
      for (
        let y = Math.floor((center - radius) / 9) * 9;
        y < center + radius;
        y += 9
      ) {
        const k = (y - center) / radius;
        if (Math.abs(k) >= 1) continue;
        const node = Math.pow(
          0.5 + 0.5 * Math.cos(8 * k + side * angle * 1.5),
          2,
        );
        const grain = 0.5 + 0.5 * Math.sin(x * 24.3 + y * 83.2);
        const light =
          (0.32 + 0.68 * node) * Math.sqrt(1 - k * k) * (0.45 + 0.55 * grain);
        ctx.globalAlpha = Math.min(0.95, light * (0.95 + 0.38 * edge));
        ctx.drawImage(
          atlas,
          Math.round(light * 7) * 18,
          0,
          18,
          24,
          2 * x,
          2 * y,
          18,
          24,
        );
      }
    }
  }
}
export function useBackgroundMotion() {
  const motion = useMotion();
  const [paused, pause] = useState(false);
  const control = motion && (
    <IconButton
      className="motion"
      label={paused ? "Resume background" : "Pause background"}
      onClick={() => pause(!paused)}
    >
      {paused ? <Play /> : <Pause />}
    </IconButton>
  );
  return { animate: motion && !paused, control };
}

export function Contours({ animate }: { animate: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const phase = useRef(0);
  useEffect(() => {
    const canvas = ref.current!;
    let frame = 0,
      last = 0,
      disposed = false;
    let atlas: HTMLCanvasElement;
    function render(now: number) {
      if (now - last >= 1000 / 18) {
        phase.current += Math.min(100, now - last) * 0.00028;
        last = now;
        draw(canvas, atlas, phase.current);
      }
      frame = requestAnimationFrame(render);
    }
    function resize() {
      canvas.width = Math.min(3840, canvas.clientWidth * 2);
      canvas.height = canvas.clientHeight * 2;
      draw(canvas, atlas, phase.current);
    }
    document.fonts.load("10px GeistMono").then(() => {
      if (disposed) return;
      atlas = alphabet();
      resize();
      window.addEventListener("resize", resize);
      if (animate) frame = requestAnimationFrame(render);
    });
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
    };
  }, [animate]);
  return <canvas ref={ref} aria-hidden="true" className="contours" />;
}
