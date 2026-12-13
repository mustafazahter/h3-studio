// Phones: the page is one long column, so the active tab's generate button floats at the bottom while it is
// scrolled out of view. The float mirrors the real button (label, icon, busy / disabled state) and clicks it.
import { $ } from './core.js';

const MOBILE = window.matchMedia('(max-width:1023px)');

export function initGoFloat() {
  const fl = document.createElement('button');
  fl.type = 'button';
  fl.className = 'btn-go go-float';
  fl.hidden = true;
  document.body.appendChild(fl);

  let src = null, seen = true;  // seen: the real button is on screen
  const copy = () => {
    if (!src) return;
    fl.innerHTML = src.innerHTML;
    fl.className = src.className + ' go-float';
    for (const a of ['aria-disabled', 'data-dis']) {
      if (src.hasAttribute(a)) fl.setAttribute(a, src.getAttribute(a)); else fl.removeAttribute(a);
    }
  };
  const show = () => { fl.hidden = !(MOBILE.matches && src && !seen); };
  const measure = () => {
    if (src) { const r = src.getBoundingClientRect(); seen = r.bottom > 0 && r.top < innerHeight && r.width > 0; }
    show();
  };
  const mirror = new MutationObserver(copy);
  // layout changes (cards appearing, panels opening) move the button without a scroll: watch it directly
  const io = 'IntersectionObserver' in window ? new IntersectionObserver(([e]) => { seen = e.isIntersecting; show(); }) : null;

  const pick = () => {
    const next = $('.pane.on [data-go]');
    if (next === src) return;
    mirror.disconnect(); io && io.disconnect();
    src = next; seen = true;
    if (src) {
      copy();
      mirror.observe(src, { attributes: true, childList: true, subtree: true, characterData: true });
      io && io.observe(src);
    }
    measure();
  };
  fl.addEventListener('click', () => src && src.click());
  new MutationObserver(pick).observe($('.canvas'), { attributes: true, attributeFilter: ['class'], subtree: true });
  if (MOBILE.addEventListener) MOBILE.addEventListener('change', measure); else MOBILE.addListener(measure);  // Safari < 14
  addEventListener('scroll', measure, { passive: true });
  addEventListener('resize', measure);
  pick();
}
