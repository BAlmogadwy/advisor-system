/* prereq-graph.js: the map of a plan. Every course stands in the column of its term, and choosing
   one marks what it needs and what it leads to.

   PrereqGraph.render(items, host, options) draws into host:
     items       [{course_code, prerequisite_course_code}]
     options
       mode        'term': a card for each course
                   'depth': small boxes, and the lines between them
       termOf, nameOf, labelOf, hoursOf, gateOf    {CODE: …}
       statusOf    {CODE: 'passed' | 'studying' | 'open' | 'locked'}
       extraNodes  the courses no requirement names
       legend      false where the page itself says what the colours mean
       warnings    false where nobody reads them who can correct the plan
       onChoose    is told of the course that is chosen, or null
       t           words that differ from WORDS
   and gives back {choose, find}. To change the way it is drawn, draw it again.

   One map for the students, the staff and the card the adviser sends by Telegram. */
(function () {
  'use strict';
  const AR = document.documentElement.lang === 'ar';
  const SVG = 'http://www.w3.org/2000/svg';

  const WORDS = {
    termHeading: n => (AR ? `الفصل ${n}` : `Term ${n}`),
    pgNoTermBand: AR ? 'لا توجد مقررات' : 'No courses',
    pgOutside: AR ? 'خارج الخطة' : 'Not in the plan',
    pgHours: n => (AR
      ? counted(n, { one: 'ساعة', two: 'ساعتان', few: '{n} ساعات', other: '{n} ساعة' })
      : `${n} hour${n === 1 ? '' : 's'}`),
    pgGateTip: n => (AR ? `بعد ${n} ساعة` : `After ${n} hours`),
    pgGateShort: n => (AR ? `بعد ${n} ساعة` : `After ${n} h`),
    pgPassed: AR ? 'مجتاز' : 'Passed',
    pgStudying: AR ? 'قيد الدراسة' : 'Studying',
    pgOpen: AR ? 'متطلباته مستوفاة' : 'Requirements met',
    pgLocked: AR ? 'متطلباته غير مستوفاة' : 'Requirements not met',
    pgSameTermWarn: n => (AR
      ? `متطلبات سابقة في الفصل نفسه: ${n}`
      : `Prerequisites in the same term: ${n}`),
    pgBackwardWarn: n => (AR
      ? `متطلبات سابقة تأتي بعد مقررها: ${n}`
      : `Prerequisites after their course: ${n}`),
  };
  const STATES = { passed: 'pgPassed', studying: 'pgStudying', open: 'pgOpen', locked: 'pgLocked' };

  function counted(n, forms) {
    const form = typeof Intl !== 'undefined' && Intl.PluralRules ? new Intl.PluralRules('ar').select(n) : 'other';
    return String(forms[form] || forms.other).replace('{n}', n);
  }

  function el(tag, name, text) {
    const made = document.createElement(tag);
    if (name) made.className = name;
    if (text !== undefined) made.textContent = text;
    return made;
  }

  // ── what leads to what ──

  /* "144(HOURS)" stands in the table of requirements as if it were a course. It is none: it is
     said on the course that asks for it. */
  const HOURS = /^\s*(\d+)\s*\(\s*HOURS?\s*\)\s*$/i;

  function read(items, options) {
    const graph = { codes: new Set(), edges: [], needs: {}, leads: {}, gates: { ...(options.gateOf || {}) } };
    for (const row of items) {
      const to = row.course_code;
      const from = row.prerequisite_course_code;
      graph.codes.add(to);
      const hours = HOURS.exec(from);
      if (hours) {
        graph.gates[to] = Math.max(Number(hours[1]), graph.gates[to] || 0);
        continue;
      }
      graph.codes.add(from);
      graph.needs[to] = graph.needs[to] || [];
      graph.leads[from] = graph.leads[from] || [];
      if (graph.needs[to].includes(from)) continue;
      graph.needs[to].push(from);
      graph.leads[from].push(to);
      graph.edges.push({ from, to });
    }
    for (const code of options.extraNodes || []) if (code) graph.codes.add(code);
    return graph;
  }

  /* The column of a course is its term. A course without one is not in the plan but before a course
     of it: it stands a term earlier than the first that asks for it. */
  function byTerm(graph, termOf) {
    const column = {};
    const outside = new Set();
    for (const code of graph.codes) if (Number.isFinite(termOf[code])) column[code] = termOf[code];
    const first = Math.min(...Object.values(column));
    for (let again = true; again;) {
      again = false;
      for (const code of graph.codes) {
        if (column[code] !== undefined) continue;
        const later = (graph.leads[code] || []).map(one => column[one]).filter(one => one !== undefined);
        if (!later.length) continue;
        column[code] = Math.min(...later) - 1;
        outside.add(code);
        again = true;
      }
    }
    for (const code of graph.codes) {
      if (column[code] !== undefined) continue;
      column[code] = first - 1;
      outside.add(code);
    }
    return { column, outside };
  }

  /* Without terms: how many courses come before it, one after another. */
  function byDepth(graph) {
    const column = {};
    const depth = (code, above) => {
      if (column[code] !== undefined) return column[code];
      if (above.has(code)) return 0;
      const needs = graph.needs[code] || [];
      const inside = new Set(above).add(code);
      const found = needs.length ? Math.max(...needs.map(one => depth(one, inside))) + 1 : 0;
      column[code] = found;
      return found;
    };
    for (const code of graph.codes) depth(code, new Set());
    return { column, outside: new Set() };
  }

  // ── the lines ──

  /* In a pitch of 100 a box takes 72, and the lines bend in what is left. */
  const PITCH = 100;
  const BOX = 72;
  const LANE = 8;

  /* A line that passes over other columns has a lane in each of them, between the boxes; the lines
     of one course share it. The order of every column is the one in which the fewest lines cross. */
  function weave(graph, at, count) {
    const slots = Array.from({ length: count }, () => []);
    const before = {};
    const after = {};
    const placed = new Set();
    const place = (id, key, column, box) => {
      if (placed.has(id)) return;
      placed.add(id);
      slots[column].push({ id, key, box });
    };
    const join = (list, a, b) => { (list[a] = list[a] || []).includes(b) || list[a].push(b); };

    const edges = graph.edges.filter(edge => at[edge.from] < at[edge.to]);
    const linked = [...new Set(graph.edges.flatMap(edge => [edge.from, edge.to]))].sort();
    for (const code of linked) place(code, code, at[code], true);
    const paths = edges.map(edge => {
      const path = [edge.from];
      for (let column = at[edge.from] + 1; column < at[edge.to]; column += 1) {
        const id = `${edge.from} > ${column}`;
        place(id, edge.from, column, false);
        path.push(id);
      }
      path.push(edge.to);
      for (let i = 1; i < path.length; i += 1) {
        join(after, path[i - 1], path[i]);
        join(before, path[i], path[i - 1]);
      }
      return path;
    });

    const rank = {};
    const number = () => slots.forEach(list => list.forEach((slot, i) => { rank[slot.id] = (i + 0.5) / list.length; }));
    const mean = (list, of) => list.reduce((sum, one) => sum + of[one], 0) / list.length;
    const crossings = () => {
      let found = 0;
      for (const list of slots) {
        const joins = list.flatMap(slot => (after[slot.id] || []).map(one => [rank[slot.id], rank[one]]));
        joins.forEach(([a, b], i) => {
          for (let j = i + 1; j < joins.length; j += 1) if ((a - joins[j][0]) * (b - joins[j][1]) < 0) found += 1;
        });
      }
      return found;
    };
    const byKey = (a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0);
    slots.forEach(list => list.sort(byKey));
    number();
    let fewest = crossings();
    let best = slots.map(list => [...list]);
    for (let pass = 0; pass < 12 && fewest; pass += 1) {
      const ahead = pass % 2 === 0;
      for (const list of ahead ? slots : [...slots].reverse()) {
        const wanted = {};
        for (const slot of list) {
          const near = (ahead ? before : after)[slot.id] || [];
          wanted[slot.id] = near.length ? mean(near, rank) : rank[slot.id];
        }
        list.sort((a, b) => wanted[a.id] - wanted[b.id] || byKey(a, b));
        number();
      }
      const now = crossings();
      if (now < fewest) {
        fewest = now;
        best = slots.map(list => [...list]);
      }
    }
    return { slots: best, before, after, paths };
  }

  /* How far down each box and lane stands: as near to its neighbours as the order allows, so that
     the lines run straight. */
  function settle(woven, tall) {
    const { slots, before, after } = woven;
    const half = slot => (slot.box ? tall(slot.id) : LANE) / 2;
    const apart = (a, b) => half(a) + half(b) + (a.box && b.box ? 12 : 7);
    const y = {};
    for (const list of slots) {
      let down = 0;
      list.forEach((slot, i) => {
        down = i ? down + apart(list[i - 1], slot) : half(slot);
        y[slot.id] = down;
      });
    }
    for (let pass = 0; pass < 14; pass += 1) {
      const ahead = pass % 2 === 0;
      for (const list of ahead ? slots : [...slots].reverse()) {
        // The nearest places in this order: those that would overlap move as one.
        const runs = [];
        let offset = 0;
        list.forEach((slot, i) => {
          if (i) offset += apart(list[i - 1], slot);
          slot.offset = offset;
          const near = (ahead ? before : after)[slot.id] || (ahead ? after : before)[slot.id] || [];
          const weight = slot.box ? 1 : 2;
          const wanted = near.length ? near.reduce((sum, one) => sum + y[one], 0) / near.length : y[slot.id];
          runs.push({ sum: (wanted - offset) * weight, weight, slots: [slot] });
          while (runs.length > 1 && runs.at(-2).sum / runs.at(-2).weight > runs.at(-1).sum / runs.at(-1).weight) {
            const last = runs.pop();
            const run = runs.at(-1);
            run.sum += last.sum;
            run.weight += last.weight;
            run.slots.push(...last.slots);
          }
        });
        const top = list.length ? half(list[0]) : 0;
        for (const run of runs) for (const slot of run.slots) y[slot.id] = Math.max(top, run.sum / run.weight) + slot.offset;
      }
    }
    const top = Math.min(0, ...slots.flat().map(slot => y[slot.id] - half(slot)));
    for (const slot of slots.flat()) y[slot.id] -= top;
    return { y, foot: slots.map(list => Math.max(0, ...list.map(slot => y[slot.id] + half(slot)))) };
  }

  function drawLines(map, graph, at, boxes, count, warns) {
    const HEAD = 32;
    const tall = code => (AR ? 50 : 44) + (graph.gates[code] ? (AR ? 20 : 17) : 0);
    const woven = weave(graph, at, count);
    const { y, foot } = settle(woven, tall);
    // A course that needs nothing and leads to nothing stands under the others of its term.
    for (const code of [...graph.codes].sort()) {
      if (y[code] !== undefined) continue;
      const column = at[code];
      y[code] = foot[column] + (foot[column] ? 12 : 0) + tall(code) / 2;
      foot[column] = y[code] + tall(code) / 2;
    }
    const height = Math.max(...foot);
    const wide = count * PITCH - (PITCH - BOX);
    const share = units => `${(units / wide) * 100}%`;

    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('class', 'prereq-svg');
    svg.setAttribute('viewBox', `0 0 ${wide} ${height}`);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    svg.style.top = `${HEAD}px`;
    svg.style.height = `${height}px`;
    const draw = (d, edge, more) => {
      const line = document.createElementNS(SVG, 'path');
      line.setAttribute('class', `pg-edge${more}`);
      line.setAttribute('d', d);
      line.dataset.f = edge.from;
      line.dataset.t = edge.to;
      svg.append(line);
    };
    const forward = graph.edges.filter(edge => at[edge.from] < at[edge.to]);
    woven.paths.forEach((path, i) => {
      let x = at[path[0]] * PITCH + BOX;
      let d = `M${x} ${y[path[0]]}`;
      for (let step = 1; step < path.length; step += 1) {
        const next = (at[path[0]] + step) * PITCH;
        const [from, to, middle] = [y[path[step - 1]], y[path[step]], (x + next) / 2];
        d += `C${middle} ${from} ${middle} ${to} ${next} ${to}`;
        x = next + BOX;
        if (step < path.length - 1) d += `H${x}`;
      }
      draw(d, forward[i], '');
    });
    // A requirement in the same term as its course, or in a later one, bends beside the boxes.
    for (const edge of graph.edges) {
      if (at[edge.from] < at[edge.to]) continue;
      const [x1, x2] = [at[edge.from] * PITCH + BOX, at[edge.to] * PITCH + BOX];
      const side = Math.min(x1 + 24, wide);
      draw(`M${x1} ${y[edge.from]}C${side} ${y[edge.from]} ${side} ${y[edge.to]} ${x2} ${y[edge.to]}`, edge, warns ? ' pg-edge-warn' : '');
    }

    map.style.height = `${HEAD + height}px`;
    map.style.minWidth = `${Math.round(count * 104 - 30)}px`;
    map.prepend(svg);
    map.querySelectorAll('.pg-band').forEach((band, column) => {
      for (const part of band.querySelectorAll('.pg-band-lbl, .pg-band-note')) {
        part.style.insetInlineStart = share(column * PITCH);
        part.style.width = share(BOX);
      }
    });
    boxes.forEach((box, code) => {
      box.style.insetInlineStart = share(at[code] * PITCH);
      box.style.width = share(BOX);
      box.style.top = `${HEAD + y[code] - tall(code) / 2}px`;
      box.style.height = `${tall(code)}px`;
    });
  }

  // ── the map ──

  // Seen, as a hyphen, only where a line ends with it.
  const PARTS = '\u00ad';
  const ENDING = /(ship|[st]ions?|ments?|tals?|tures?|tial|tive|matics|ics|security|bility|graphy|gence|gent|ming|ing)$/i;

  /* A word that is wider than its card is parted where a reader would part it: no browser is sure
     to know the place. */
  function partWords(map) {
    const names = [...map.querySelectorAll('.pg-name')];
    const room = names.length && names[0].clientWidth;
    if (!room) return;
    const look = getComputedStyle(names[0]);
    const pen = document.createElement('canvas').getContext('2d');
    pen.font = `${look.fontWeight} ${look.fontSize} ${look.fontFamily}`;
    for (const name of names) {
      const parted = name.textContent.replaceAll(PARTS, '').replace(/[A-Za-z]{11,}/g,
        word => (pen.measureText(word).width > room ? word.replace(ENDING, `${PARTS}$1`) : word));
      if (parted !== name.textContent) name.textContent = parted;
    }
  }

  /* As many columns in a line as can be read, and the same number in each line. A phone has one
     term under the other. */
  function fit(map, count) {
    const size = () => {
      const room = map.clientWidth;
      if (!room) return;
      const most = Math.max(1, Math.floor((room + 8) / ((AR ? 100 : 92) + 8)));
      const columns = count <= most ? count : Math.ceil(count / Math.ceil(count / most));
      map.style.setProperty('--pg-cols', columns);
      map.classList.toggle('is-narrow', room < 560);
      partWords(map);
    };
    size();
    if (typeof ResizeObserver === 'function') new ResizeObserver(size).observe(map);
  }

  const readable = name => (typeof courseDisplayName === 'function' ? courseDisplayName(name) : String(name));
  const folded = text => (typeof foldSearch === 'function' ? foldSearch(text) : String(text).toLowerCase().trim());

  function boxOf(code, options, graph, lines, outside) {
    const t = options.t;
    const state = STATES[options.statusOf[code]] ? options.statusOf[code] : '';
    const box = el('button', `pg-node${state ? ` is-${state}` : ''}${outside.has(code) ? ' is-outside' : ''}`);
    box.type = 'button';
    box.dataset.c = code;
    box.setAttribute('aria-pressed', 'false');
    // "AI463 +2": the first of three courses an elective can be.
    const [label, more] = String(options.labelOf[code] || code).split(/ (?=\+\d+$)/);
    const top = el('span', 'pg-code');
    const own = el('bdi', '', label);
    own.dir = 'ltr';
    top.append(own);
    if (more) {
      const others = el('small', '', more);
      others.dir = 'ltr';
      top.append(' ', others);
    }
    box.append(top);
    const name = options.nameOf[code] ? readable(options.nameOf[code]) : '';
    if (name) {
      // Beside "+2" stands the name of the first; the bar of the chosen one names them all.
      const said = el('span', lines ? 'pg-name visually-hidden' : 'pg-name', more ? name.split(' / ')[0] : name);
      said.dir = 'auto';
      said.lang = /[\u0600-\u06ff]/.test(name) ? 'ar' : 'en';
      box.append(said);
      if (lines) box.title = name;
    }
    if (options.hoursOf[code]) box.append(el('span', 'pg-hours', t.pgHours(options.hoursOf[code])));
    if (graph.gates[code]) box.append(el('span', 'pg-gate', (lines ? t.pgGateShort : t.pgGateTip)(graph.gates[code])));
    if (outside.has(code)) box.append(el('span', 'visually-hidden', t.pgOutside));
    if (state) box.append(el('span', 'visually-hidden', t[STATES[state]]));
    return box;
  }

  function legendOf(options, codes) {
    const there = new Set([...codes].map(code => options.statusOf[code]));
    const states = Object.keys(STATES).filter(state => there.has(state));
    if (!states.length) return null;
    const legend = el('div', 'pg-legend');
    for (const state of states) {
      const one = el('span');
      one.append(el('i', `pg-key is-${state}`), options.t[STATES[state]]);
      legend.append(one);
    }
    return legend;
  }

  function warningOf(options, graph, at, outside) {
    const wrong = graph.edges.filter(edge => at[edge.from] >= at[edge.to] && !outside.has(edge.from) && !outside.has(edge.to));
    if (!wrong.length) return null;
    const same = wrong.filter(edge => at[edge.from] === at[edge.to]).length;
    const said = [];
    if (same) said.push(options.t.pgSameTermWarn(same));
    if (wrong.length > same) said.push(options.t.pgBackwardWarn(wrong.length - same));
    const warning = el('div', 'pg-warn');
    warning.setAttribute('role', 'status');
    const which = el('span', 'pg-warn-detail', wrong.slice(0, 6).map(edge => `${edge.from} → ${edge.to}`).join(', ') + (wrong.length > 6 ? ' …' : ''));
    which.dir = 'ltr';
    warning.append(said.join(AR ? '، ' : ', '), ' ', which);
    return warning;
  }

  function wire(map, graph, boxes, options) {
    const lines = [...map.querySelectorAll('.pg-edge')];
    const reach = (from, next) => {
      const found = new Set([from]);
      const left = [from];
      while (left.length) {
        for (const code of next[left.pop()] || []) {
          if (found.has(code)) continue;
          found.add(code);
          left.push(code);
        }
      }
      return found;
    };
    let chosen = null;

    function mark(code) {
      const up = code ? reach(code, graph.needs) : new Set();
      const down = code ? reach(code, graph.leads) : new Set();
      boxes.forEach((box, one) => box.classList.toggle('hl', up.has(one) || down.has(one)));
      map.classList.toggle('is-marked', Boolean(code));
      for (const line of lines) {
        const { f, t } = line.dataset;
        const on = (up.has(f) && up.has(t)) || (down.has(f) && down.has(t));
        line.classList.toggle('hl', on);
        // Above the lines it crosses.
        if (on) line.parentNode.append(line);
      }
      return down.size - 1;
    }

    function choose(code) {
      chosen = code && boxes.has(code) ? code : null;
      boxes.forEach((box, one) => {
        box.classList.toggle('is-on', one === chosen);
        box.setAttribute('aria-pressed', String(one === chosen));
      });
      const leads = mark(chosen);
      if (options.onChoose) {
        options.onChoose(chosen && {
          code: chosen,
          label: options.labelOf[chosen] || chosen,
          name: options.nameOf[chosen] ? readable(options.nameOf[chosen]) : '',
          needs: [...(graph.needs[chosen] || [])].sort(),
          hours: graph.gates[chosen] || 0,
          leads,
        });
      }
    }

    /* While nothing is chosen, a course is marked as long as it is pointed at. */
    const over = event => {
      if (chosen) return;
      const box = event.target.closest('.pg-node');
      mark(box ? box.dataset.c : null);
    };
    map.addEventListener('mouseover', over);
    map.addEventListener('mouseleave', () => { if (!chosen) mark(null); });
    map.addEventListener('focusin', over);
    map.addEventListener('focusout', () => { if (!chosen) mark(null); });
    map.addEventListener('click', event => {
      const box = event.target.closest('.pg-node');
      choose(box && box.dataset.c !== chosen ? box.dataset.c : null);
    });
    map.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !chosen) return;
      event.stopPropagation();
      choose(null);
    });

    const said = new Map([...boxes].map(([code, box]) => [code, folded(`${code} ${box.textContent.replaceAll(PARTS, '')}`)]));
    /* Puts aside every course that is not looked for, and gives back the first that is. */
    function find(text) {
      const wanted = folded(text);
      let first = null;
      boxes.forEach((box, code) => {
        const is = !wanted || said.get(code).includes(wanted) || code.toLowerCase().includes(wanted.replaceAll(' ', ''));
        box.classList.toggle('is-aside', !is);
        if (is && wanted && !first) first = code;
      });
      return first;
    }
    return { choose, find };
  }

  function render(items, host, given) {
    const options = { termOf: {}, nameOf: {}, labelOf: {}, hoursOf: {}, statusOf: {}, ...given };
    options.t = { ...WORDS, ...(options.t || {}) };
    const graph = read(items, options);
    host.replaceChildren();
    if (!graph.codes.size) return { choose() {}, find: () => null };

    const terms = [...graph.codes].some(code => Number.isFinite(options.termOf[code]));
    const { column, outside } = terms ? byTerm(graph, options.termOf) : byDepth(graph);
    const first = Math.min(...Object.values(column));
    const count = Math.max(...Object.values(column)) - first + 1;
    const at = Object.fromEntries(Object.entries(column).map(([code, one]) => [code, one - first]));
    const lines = options.mode === 'depth' || !terms;

    const map = el('div', `pg-map${lines ? ' has-lines' : ''}${Object.keys(options.statusOf).length ? '' : ' is-plain'}`);
    const boxes = new Map();
    let most = 1;
    for (let one = 0; one < count; one += 1) {
      const codes = [...graph.codes].filter(code => at[code] === one).sort();
      const band = el('div', 'pg-band');
      band.setAttribute('role', 'group');
      if (terms) {
        const own = codes.some(code => !outside.has(code)) || !codes.length;
        const said = own ? String(options.t.termHeading(first + one)) : options.t.pgOutside;
        const whole = own && options.t.termHeadingTitle ? String(options.t.termHeadingTitle(first + one)) : said;
        const head = el('div', 'pg-band-lbl');
        head.append(el('b', '', said));
        if (whole !== said) head.title = whole;
        const hours = codes.reduce((sum, code) => sum + (Number(options.hoursOf[code]) || 0), 0);
        if (hours && !lines) {
          const total = el('span', '', String(hours));
          total.title = options.t.pgHours(hours);
          head.append(total);
        }
        band.setAttribute('aria-label', whole);
        band.append(head);
      }
      for (const code of codes) {
        boxes.set(code, boxOf(code, options, graph, lines, outside));
        band.append(boxes.get(code));
      }
      if (!codes.length) band.append(el('p', 'pg-band-note', options.t.pgNoTermBand));
      most = Math.max(most, codes.length);
      map.append(band);
    }
    host.append(map);
    if (lines) drawLines(map, graph, at, boxes, count, options.warnings !== false);
    else {
      map.style.setProperty('--pg-rows', most + 1);
      fit(map, count);
    }
    const notes = [
      options.legend === false ? null : legendOf(options, graph.codes),
      options.warnings === false ? null : warningOf(options, graph, at, outside),
    ];
    host.append(...notes.filter(Boolean));
    return wire(map, graph, boxes, options);
  }

  window.PrereqGraph = { render };
})();
