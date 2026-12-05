import '@sst/lecture-theme';
import { initLectureBridge } from '@sst/lecture-bridge';

const bridge = initLectureBridge();

window.addEventListener('beforeunload', () => {
  bridge.destroy();
});
