// Hidden full-screen button for touchscreens without a keyboard to press F11:
// five quick taps in the bottom right corner of the start screen turn full screen on or off.
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
(() => {
  const CORNER = 140; // px from the right and the bottom edge
  const TAPS = 5;
  const MAX_GAP = 600; // ms between two taps

  let taps = 0;
  let lastTap = 0;

  // Only listens, so that anything shown in the corner keeps working. Browsers allow full screen on pointerup.
  document.addEventListener('pointerup', (event) => {
    const onStartScreen = ['', '#/'].includes(location.hash.split('?')[0]);
    const inCorner = innerWidth - event.clientX <= CORNER && innerHeight - event.clientY <= CORNER;
    if (!onStartScreen || !inCorner) {
      taps = 0;
      return;
    }

    taps = event.timeStamp - lastTap <= MAX_GAP ? taps + 1 : 1;
    lastTap = event.timeStamp;
    if (taps < TAPS) return;
    taps = 0;

    const change = document.fullscreenElement
      ? document.exitFullscreen()
      : document.documentElement.requestFullscreen({ navigationUI: 'hide' });
    change.catch((error) => console.warn('could not change full screen', error));
  }, true);
})();
