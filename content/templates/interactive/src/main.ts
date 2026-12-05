import '@sst/lecture-theme';
import { initLectureBridge } from '@sst/lecture-bridge';

const bridge = initLectureBridge();

const slider = document.getElementById('rate-slider') as HTMLInputElement | null;
const rateValue = document.getElementById('rate-value');
const simBar = document.getElementById('sim-bar');
const simLabel = document.getElementById('sim-label');

function updateSimulation() {
  if (!slider || !rateValue || !simBar || !simLabel) return;
  const mbps = Number(slider.value) || 10;
  rateValue.textContent = String(mbps);
  const txMs = (12 * 8) / mbps; // 12 KB = 96 Kb -> ms
  const barWidth = Math.max(24, Math.min(432, Math.round((mbps / 100) * 432)));
  simBar.setAttribute('width', String(barWidth));
  simLabel.textContent = `12 KB packet transmission time: ${txMs.toFixed(2)} ms`;
  bridge.emitInteraction('rate-simulator', 'change', { mbps });
}

if (slider) {
  slider.addEventListener('input', updateSimulation);
  updateSimulation();
}

window.addEventListener('beforeunload', () => {
  slider?.removeEventListener('input', updateSimulation);
  bridge.destroy();
});
