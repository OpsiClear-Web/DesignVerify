(() => {
  'use strict';

  const art = document.getElementById('art');
  const point = document.getElementById('art-reveal');
  const motion = document.getElementById('art-motion');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');

  function reshape() {
    const position = `${point.value}%`;
    art.style.setProperty('--point', position);
    point.setAttribute('aria-valuetext', `${position} from the left`);
  }
  point.addEventListener('input', reshape);
  reshape();
  point.hidden = false;

  // Going offscreen suspends the drawing without changing the reader's choice.
  let playing;
  let visible = false;
  function syncMotion() {
    art.classList.toggle('running', playing && visible && !document.hidden);
  }
  function setPlaying(play) {
    playing = play;
    art.classList.toggle('playing', playing);
    motion.title = playing ? 'Pause animation' : 'Play animation';
    motion.setAttribute('aria-label', motion.title);
    syncMotion();
  }
  motion.addEventListener('click', () => setPlaying(!playing));
  reduced.addEventListener('change', () => setPlaying(!reduced.matches));
  document.addEventListener('visibilitychange', syncMotion);
  new IntersectionObserver(entries => {
    visible = entries.at(-1).isIntersecting;
    syncMotion();
  }).observe(art);
  setPlaying(!reduced.matches);
  motion.hidden = false;
})();
