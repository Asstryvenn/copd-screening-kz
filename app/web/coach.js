// Tynys: тренер — человек сбоку, который показывает упражнение. В дыхательных упражнениях он дышит
// в том же ритме, что и подсказка «Вдох / Выдох»: живот надувается на вдохе, губы сжаты и выходит воздух на выдохе.
(function () {
  const TX = window.TX;
  // какие упражнения делают стоя, а какие с особым движением
  const POSE = {
    sit_stand: 'sitstand', arm_raise: 'arms', heel_raise: 'heels', walk: 'walk', pursed_walk: 'walk',
    lean_forward: 'lean', shoulder_relax: 'shrug', side_stretch: 'reach', chest_mobility: 'circles', huff: 'huff', wall_posture: 'wall',
  };

  TX.coachSvg = (base, kind) => {
    const pose = POSE[base] || (kind === 'breathing' ? 'breathe' : 'breathe');
    return `<div class="coach pose-${pose}" id="coach" data-pose="${pose}"><svg viewBox="0 0 240 230" role="img" aria-label="${TX.t('Тренер показывает упражнение')}">
      <ellipse class="c-shadow" cx="128" cy="212" rx="70" ry="7"/>
      <g class="c-chair"><rect x="66" y="150" width="72" height="9" rx="4"/><path d="M71 152V92M76 159v46M130 159v46"/></g>
      <g class="c-walklegs"><path class="c-leg2" d="M133 101L133 200"/><path class="c-leg1" d="M133 101L133 200"/></g>
      <g class="c-legs"><g class="c-shin"><path d="M150 148V200"/><path class="c-foot" d="M148 202h20"/></g><path class="c-thigh" d="M100 147H150"/></g>
      <g class="c-upper">
        <path class="c-torso" d="M100 146V92"/>
        <ellipse class="c-belly" cx="108" cy="128" rx="13" ry="16"/>
        <ellipse class="c-chest" cx="106" cy="103" rx="12" ry="13"/>
        <g class="c-head"><rect class="c-neck" x="97" y="70" width="11" height="16" rx="5"/><circle class="c-face" cx="104" cy="60" r="17"/>
          <path class="c-hair" d="M88 58c-1-12 8-20 19-19 8 1 13 6 14 10-7-2-13 0-19 2-5 2-9 4-14 7z"/>
          <circle class="c-eye" cx="112" cy="56" r="1.9"/><path class="c-nose" d="M120 58l3 5-3 1"/>
          <path class="c-mouth-closed" d="M113 70h6"/><circle class="c-mouth-o" cx="118" cy="70" r="2.2"/>
          <g class="c-air"><circle cx="128" cy="70" r="2"/><circle cx="137" cy="68" r="1.6"/><circle cx="145" cy="71" r="1.2"/></g></g>
        <g class="c-arm"><path class="c-uarm" d="M100 92L110 122"/><path class="c-farm" d="M110 122L132 136"/><circle class="c-hand" cx="134" cy="137" r="5"/></g>
      </g></svg></div>`;
  };

  // фаза дыхания: 'in' | 'hold' | 'out'; dur — секунды фазы
  TX.coachPhase = (ph, dur) => {
    const c = document.getElementById('coach');
    if (!c) return;
    c.style.setProperty('--bd', `${dur || 3}s`);
    c.classList.remove('idle');
    c.classList.toggle('in', ph === 'in' || ph === 'hold');
    c.classList.toggle('out', ph === 'out');
  };
  TX.coachRun = (on) => { const c = document.getElementById('coach'); if (c) { c.classList.toggle('run', !!on); c.classList.toggle('idle', !on); } };
})();
