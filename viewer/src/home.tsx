import { useEffect, useRef } from "react";
import { ArrowRight } from "lucide-react";
import { Button } from "./ui";
import { createFlow } from "./flow";

function Paths({ animate }: { animate: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const draw = useRef<ReturnType<typeof createFlow> | null>(null);
  const elapsed = useRef(0);
  useEffect(() => {
    let frame = 0,
      disposed = false;
    document.fonts.load("500 14px GeistMono").then(() => {
      if (disposed) return;
      const paint = (draw.current ??= createFlow(ref.current!));
      let last = performance.now();
      function render(now: number) {
        elapsed.current += Math.max(0, Math.min(now - last, 80));
        last = now;
        paint(elapsed.current);
        if (animate) frame = requestAnimationFrame(render);
      }
      render(last);
    });
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
    };
  }, [animate]);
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
  animate,
}: {
  animate: boolean;
  open: () => void;
  example: () => void;
}) {
  return (
    <main className="home">
      <Paths animate={animate} />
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
