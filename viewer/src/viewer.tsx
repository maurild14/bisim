import { createRoot } from "react-dom/client";
import { Tooltip } from "radix-ui";
import { Home } from "./home";
import { Compare } from "./compare";
import { example } from "./model";
function Preview() {
  const home = () => {
    location.hash = "";
    location.reload();
  };
  return location.hash === "#example" ? (
    <Compare
      run={example}
      item={example.result!.cases![0]}
      evidence={() => {}}
      items={[["Back to Bisim", home]]}
    />
  ) : (
    <Home
      open={home}
      example={() => {
        location.hash = "example";
        location.reload();
      }}
    />
  );
}
createRoot(document.getElementById("root")!).render(
  <Tooltip.Provider delayDuration={500}>
    <Preview />
  </Tooltip.Provider>,
);
