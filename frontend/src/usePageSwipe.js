import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { tabIndexFor, tabPathAt } from './NavigationDock.jsx';

export default function usePageSwipe(path, busy, setRoute) {
  const dock = useRef(null);
  const track = useRef(null);
  const [preview, setPreview] = useState(null);

  useEffect(() => {
    const node = track.current;
    const pill = dock.current;
    const resetIndicator = () => {
      delete pill.dataset.dragging;
      pill.style.removeProperty('--swipe-tab');
    };
    if (busy) return;
    let touch;

    function start(event) {
      if (event.touches.length !== 1) return finish(true);
      if (event.target.closest('input, textarea, select, [contenteditable], .table-scroll, [role="slider"]')) return;
      const { clientX, clientY } = event.touches[0];
      touch = { x: clientX, y: clientY, width: node.clientWidth, time: event.timeStamp };
    }

    function move(event) {
      if (!touch) return;
      const point = event.touches[0];
      const dx = point.clientX - touch.x;
      if (!touch.next) {
        const dy = point.clientY - touch.y;
        if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
        const direction = -Math.sign(dx);
        const next = tabPathAt(tabIndexFor(path) + direction);
        if (!next || Math.abs(dx) < Math.abs(dy) * 1.25 || !event.cancelable) {
          touch = null;
          return;
        }
        touch.direction = direction;
        touch.next = next;
        pill.dataset.dragging = '';
        setPreview({ path: next, direction });
      }
      if (event.cancelable) event.preventDefault();
      const distance = Math.min(touch.width, Math.max(0, -dx * touch.direction));
      touch.speed = (distance - (touch.distance || 0)) / Math.max(1, event.timeStamp - touch.time);
      touch.time = event.timeStamp;
      touch.distance = distance;
      // Update the pages and indicator without re-rendering the dashboards on every move.
      const delta = distance * touch.direction;
      node.style.setProperty('--drag', -delta + 'px');
      pill.style.setProperty('--swipe-tab', tabIndexFor(path) + delta / touch.width);
    }

    function finish(cancelled, time) {
      const gesture = touch;
      touch = null;
      if (!gesture?.next) return;
      const { direction, distance, width, next, speed } = gesture;
      const flick = distance >= 36 && time - gesture.time < 90 && speed > .5;
      const commit = !cancelled && (distance >= width * .3 || flick);
      const target = commit ? next : path;
      const offset = window.scrollY;
      const animate = window.matchMedia('(prefers-reduced-motion: no-preference)').matches;
      if (commit) window.history.pushState(null, '', next);
      resetIndicator();
      flushSync(() => {
        setPreview(null);
        setRoute(animate ? {
          path: target,
          direction: commit ? direction : -direction,
          outgoing: commit ? { path, offset } : { path: next, offset: 0 },
          progress: commit ? distance / width : 1 - distance / width,
        } : { path: target });
      });
      if (commit) window.scrollTo(0, 0);
    }

    const end = event => finish(false, event.timeStamp);
    const cancel = () => finish(true);
    node.addEventListener('touchstart', start, { passive: true });
    node.addEventListener('touchmove', move, { passive: false });
    node.addEventListener('touchend', end);
    node.addEventListener('touchcancel', cancel);
    return () => {
      node.removeEventListener('touchstart', start);
      node.removeEventListener('touchmove', move);
      node.removeEventListener('touchend', end);
      node.removeEventListener('touchcancel', cancel);
      resetIndicator();
      node.style.removeProperty('--drag');
      setPreview(null);
    };
  }, [path, busy, setRoute]);

  return { track, preview, dock };
}
