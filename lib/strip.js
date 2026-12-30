// Scene behind and in front of the store pictures (store/hero/strip.html).
// The page draws one long scene for all pictures of a device; lib/store_strip.py
// opens it once per picture and layer. Portrait pictures are 956 points high,
// landscape ones 720; the width follows from the format.
const Q = new URLSearchParams(location.search);
const W = +(Q.get('w') || 440), H = +(Q.get('h') || 956), N = +(Q.get('n') || 5), I = +(Q.get('i') || 0);
const DEVICE = Q.get('device') || 'iphone', LANG = Q.get('lang') || 'de', WIDE = W > H, ALL = W * N;
{
  const root = document.documentElement;
  root.lang = LANG;
  root.dataset.device = DEVICE;
  root.dataset.wide = WIDE;
  root.dataset.layer = Q.get('layer') || 'both';
  const s = document.createElement('style');
  s.textContent = `html, body { margin: 0; width: ${W}px; height: ${H}px; overflow: hidden; background: transparent; }
    .strip { position: absolute; top: 0; left: ${-I * W}px; width: ${ALL}px; height: ${H}px; overflow: hidden; }
    .strip > svg { position: absolute; left: 0; top: 0; width: ${ALL}px; height: ${H}px; overflow: visible; }
    [data-layer="front"] .back, [data-layer="back"] .front { visibility: hidden; }`;
  document.head.append(s);
}
// The same picture every time
let seed = 7;
const rnd = (a = 0, b = 1) => { seed = (seed * 16807) % 2147483647; return a + (b - a) * (seed / 2147483647); };
