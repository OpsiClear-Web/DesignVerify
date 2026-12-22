(() => {
  'use strict';

  const art = document.getElementById('art');
  const reveal = document.getElementById('art-reveal');
  const motion = document.getElementById('art-motion');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');

  function compare() {
    const solid = reveal.valueAsNumber;
    art.style.setProperty('--reveal', `${solid}%`);
    reveal.setAttribute('aria-valuetext', `${solid}% solid, ${100 - solid}% construction`);
  }
  reveal.addEventListener('input', compare);
  compare();
  reveal.hidden = false;

  // Going offscreen suspends the proof without changing the reader's choice.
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
