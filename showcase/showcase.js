"use strict";

// Build clean aluminum keyboard rows dynamically (matches MacbookBase visual density)
(function buildKeyboard() {
  const well = document.getElementById("keyboardWell");
  if (!well) return;
  const rows = [14, 14, 13, 12, 11];
  rows.forEach((count, rIdx) => {
    const row = document.createElement("div");
    row.className = "kb-row";
    for (let i = 0; i < count; i++) {
      const k = document.createElement("div");
      if (rIdx === 4 && i === 5) k.className = "kb-key space";
      else if ((rIdx === 2 || rIdx === 3) && (i === 0 || i === count - 1)) k.className = "kb-key wide";
      else k.className = "kb-key";
      row.appendChild(k);
    }
    well.appendChild(row);
  });
})();

// Interactive tabs inside the 3D laptop's DIABLO screen
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".dm-tab[data-dm-tab]");
  if (!btn) return;
  const target = btn.dataset.dmTab;
  document.querySelectorAll(".dm-tab").forEach((b) => b.classList.toggle("active", b === btn));
  document.querySelectorAll(".dm-pane").forEach((p) => p.classList.toggle("active", p.dataset.dmPane === target));
});

// Linear piecewise interpolation helper (same keyframe curves as Framer Motion Macbook.jsx)
function mapRange(val, inputStops, outputStops) {
  if (val <= inputStops[0]) return outputStops[0];
  const last = inputStops.length - 1;
  if (val >= inputStops[last]) return outputStops[last];
  for (let i = 0; i < last; i++) {
    const a = inputStops[i];
    const b = inputStops[i + 1];
    if (val >= a && val <= b) {
      const t = (val - a) / (b - a || 1);
      return outputStops[i] + t * (outputStops[i + 1] - outputStops[i]);
    }
  }
  return outputStops[last];
}

// Spring-smoothed 60fps scroll driver (stiffness/damping feel matching Macbook.jsx)
const stage = document.querySelector(".scroll-stage");
const lid = document.getElementById("laptopLid");
const headline = document.getElementById("heroHeadline");
const scrollHint = document.getElementById("scrollHint");
const ambientGlow = document.getElementById("ambientGlow");
const trackpadGlow = document.getElementById("trackpadGlow");
const keyboardGlow = document.getElementById("keyboardGlow");
const screenPower = document.getElementById("screenPowerLayer");
const diabloMini = document.getElementById("diabloMiniApp");

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
let targetProgress = 0;
let smoothProgress = 0;

function readScrollProgress() {
  if (!stage) return 0;
  const rect = stage.getBoundingClientRect();
  const maxScroll = Math.max(1, stage.offsetHeight - window.innerHeight);
  return Math.max(0, Math.min(1, -rect.top / maxScroll));
}

function renderFrame(p) {
  const lidAngle = mapRange(p, [0, 0.62], [-165, -8]);
  const tpGlow = mapRange(p, [0, 0.06, 0.16], [0.6, 1, 0]);
  const kbGlow = mapRange(p, [0.1, 0.24, 0.42], [0, 0.95, 0]);
  const scrPow = mapRange(p, [0.16, 0.42], [0, 1]);
  const headOp = mapRange(p, [0.44, 0.65], [1, 0]);
  const headY = mapRange(p, [0.44, 0.65], [0, -28]);
  const uiOp = mapRange(p, [0.24, 0.56], [0, 1]);
  const uiY = mapRange(p, [0.24, 0.56], [16, 0]);

  lid.style.transform = `rotateX(${lidAngle.toFixed(2)}deg)`;
  trackpadGlow.style.opacity = tpGlow.toFixed(3);
  keyboardGlow.style.opacity = kbGlow.toFixed(3);
  screenPower.style.opacity = scrPow.toFixed(3);
  ambientGlow.style.opacity = (scrPow * 0.95).toFixed(3);
  headline.style.opacity = headOp.toFixed(3);
  headline.style.transform = `translateY(${headY.toFixed(1)}px)`;
  diabloMini.style.opacity = uiOp.toFixed(3);
  diabloMini.style.transform = `translateY(${uiY.toFixed(1)}px)`;
  if (scrollHint) scrollHint.style.opacity = mapRange(p, [0, 0.12], [1, 0]).toFixed(3);
}

if (!reducedMotion) {
  function tick() {
    targetProgress = readScrollProgress();
    smoothProgress += (targetProgress - smoothProgress) * 0.12;
    if (Math.abs(targetProgress - smoothProgress) < 0.0005) smoothProgress = targetProgress;
    renderFrame(smoothProgress);
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
} else {
  renderFrame(1);
}
