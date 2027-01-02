import cytoscape from 'cytoscape';

const EDGE_LABELS = {
  HAS_PROGRAM: 'HAS_PROGRAM',
  HAS_PLAN_TERM: 'HAS_TERM',
  HAS_GROUP: 'HAS_GROUP',
  SCHEDULES_COURSE: 'SCHEDULES',
  HAS_SECTION: 'HAS_SECTION',
  HAS_ENROLLED_STUDENT: 'ENROLLED',
  CURRENTLY_REGISTERED_IN: 'REGISTERED',
  PLACED_IN: 'PLACED_IN',
  ASSIGNED_ROOM: 'ROOM',
  TAUGHT_BY: 'TAUGHT_BY',
  OF_COURSE: 'OF_COURSE',
  CLASHES_WITH: 'CLASHES_WITH',
};

const STUDENT_DOT = 14;
const LONGEST_LINE = 150;
const LARGEST_FIT = 1.25;

/* The page's own letters and colours, as they are now: light or dark, English or Arabic.
   The colours of a kind of node are `--tg-hue` and `--tg-tint` of `[data-type]` in the page's sheet. */
function look(container) {
  const page = getComputedStyle(container);
  const token = name => page.getPropertyValue(name).trim();
  const kind = type => {
    const probe = container.ownerDocument.createElement('i');
    probe.dataset.type = type;
    probe.hidden = true;
    container.append(probe);
    const style = getComputedStyle(probe);
    const colours = { hue: style.getPropertyValue('--tg-hue').trim(), tint: style.getPropertyValue('--tg-tint').trim() };
    probe.remove();
    return colours;
  };
  return { token, kind, family: page.fontFamily, size: parseFloat(page.fontSize) || 13 };
}

/* A name in lines, none of it cut, and the room they take. */
function measured(text, { family, size }) {
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = `500 ${size}px ${family}`;
  const wide = line => pen.measureText(line).width;
  const lines = [];
  String(text || '').trim().split(/\s+/).forEach(word => {
    const last = lines.length - 1;
    if (last >= 0 && wide(`${lines[last]} ${word}`) <= LONGEST_LINE) lines[last] += ` ${word}`;
    else lines.push(word);
  });
  return {
    label: lines.join('\n'),
    width: Math.ceil(Math.max(...lines.map(wide))) + 20,
    height: Math.ceil(lines.length * size * 1.4) + 10,
  };
}

function toElements(data, inks) {
  const nodes = (data.nodes || []).map(node => {
    const classes = [];
    if (node.expandable) classes.push('is-expandable');
    if (node.expanded) classes.push('is-expanded');
    if (node.selected) classes.push('is-selected');
    const student = node.type === 'TTStudent';
    if (student) classes.push('is-student');
    const name = node.type === 'TTScenario' && data.root ? data.root : node.label || node.id;
    return {
      group: 'nodes',
      data: {
        id: String(node.id),
        type: node.type || 'Node',
        raw: node,
        ...(student ? { label: '', width: STUDENT_DOT, height: STUDENT_DOT } : measured(name, inks)),
      },
      classes: classes.join(' '),
      grabbable: true,
    };
  });
  const nodeIds = new Set(nodes.map(node => node.data.id));
  const edges = (data.edges || [])
    .filter(edge => edge.source && edge.target && nodeIds.has(String(edge.source)) && nodeIds.has(String(edge.target)))
    .map(edge => {
      const classes = [];
      if (edge.tone) classes.push(`tone-${edge.tone}`);
      if (edge.type === 'CLASHES_WITH') classes.push('is-clash');
      return {
        group: 'edges',
        data: {
          id: String(edge.id),
          source: String(edge.source),
          target: String(edge.target),
          label: EDGE_LABELS[edge.type] || edge.type || '',
          type: edge.type || 'RELATES_TO',
          raw: edge,
        },
        classes: classes.join(' '),
      };
    });
  return [...nodes, ...edges];
}

function styleSheet(types, { token, kind, family, size }) {
  const line = (selector, colour, style = {}) => ({
    selector, style: { 'line-color': token(colour), 'target-arrow-color': token(colour), ...style },
  });
  return [
    {
      selector: 'node',
      style: {
        shape: 'round-rectangle',
        'corner-radius': 6,
        width: 'data(width)',
        height: 'data(height)',
        'border-width': 1,
        label: 'data(label)',
        color: token('--ink'),
        'font-family': family,
        'font-size': size,
        'font-weight': 500,
        'line-height': 1.4,
        'text-valign': 'center',
        'text-halign': 'center',
        'text-wrap': 'wrap',
        'text-max-width': 400,
        'overlay-opacity': 0,
        'underlay-color': token('--teal'),
        'underlay-opacity': 0,
        'transition-property': 'border-width, opacity, underlay-opacity',
        'transition-duration': '120ms',
      },
    },
    ...types.map(type => {
      const { hue, tint } = kind(type);
      return { selector: `node[type = "${type}"]`, style: { 'background-color': tint, 'border-color': hue } };
    }),
    { selector: 'node.is-student', style: { shape: 'ellipse', 'border-width': 1.5 } },
    /* Something more hangs under it. */
    { selector: 'node.is-expandable', style: { 'border-width': 2.5 } },
    { selector: 'node.is-expanded', style: { 'border-width': 1 } },
    { selector: 'node.is-selected', style: { 'underlay-opacity': 0.28, 'underlay-padding': 4 } },
    { selector: 'node.is-search-result', style: { 'underlay-opacity': 0.45, 'underlay-padding': 6 } },
    {
      selector: 'edge',
      style: {
        width: 1.25,
        'target-arrow-shape': 'triangle',
        'arrow-scale': 0.7,
        'curve-style': 'bezier',
        'overlay-opacity': 0,
        label: 'data(label)',
        color: token('--t2'),
        'font-family': family,
        'font-size': 10,
        'text-opacity': 0,
        'text-rotation': 'autorotate',
        'text-background-color': token('--card'),
        'text-background-opacity': 0,
        'text-background-padding': 2,
      },
    },
    line('edge', '--line-strong'),
    line('edge.tone-active', '--teal'),
    line('edge.tone-warning', '--dot-warning'),
    line('edge.tone-critical', '--clash'),
    { selector: 'edge.is-clash', style: { width: 2, 'line-style': 'dashed' } },
    { selector: 'edge.is-selected', style: { width: 3 } },
    /* What a line means is written on it once it, or one of its ends, is chosen. */
    { selector: 'edge.is-neighbour', style: { 'text-opacity': 1, 'text-background-opacity': 1 } },
    { selector: '.is-faded', style: { opacity: 0.22 } },
  ];
}

function planLayout(cy) {
  if (cy.nodes().length <= 2) {
    return { name: 'grid', fit: true, padding: 72, animate: false };
  }
  return {
    name: 'cose',
    animate: false,
    fit: true,
    padding: 70,
    randomize: true,
    avoidOverlap: true,
    nodeDimensionsIncludeLabels: true,
    nodeRepulsion: 760000,
    idealEdgeLength: cy.nodes().length > 90 ? 112 : 138,
    edgeElasticity: 120,
    nestingFactor: 1.05,
    gravity: 62,
    numIter: 1200,
  };
}

function networkLayout(cy) {
  if (cy.nodes().length <= 2) {
    return { name: 'grid', fit: true, padding: 56, animate: false };
  }
  return {
    name: 'cose',
    animate: false,
    fit: true,
    padding: 52,
    randomize: true,
    nodeRepulsion: 520000,
    idealEdgeLength: 118,
    edgeElasticity: 90,
    nestingFactor: 1.1,
    gravity: 80,
    numIter: 900,
  };
}

class TimetableCyGraphViewer {
  constructor(container, callbacks = {}) {
    this.container = container;
    this.callbacks = callbacks;
    this.cy = null;
    this.mode = 'plan';
  }

  render(data) {
    this.destroy();
    this.mode = data.mode || 'plan';
    const elements = toElements(data, look(this.container));
    const types = [...new Set(elements.filter(one => one.group === 'nodes').map(one => one.data.type))];
    this.cy = cytoscape({
      container: this.container,
      elements,
      style: styleSheet(types, look(this.container)),
      minZoom: 0.08,
      maxZoom: 4,
      wheelSensitivity: 0.18,
      boxSelectionEnabled: true,
      autoungrabify: false,
      autounselectify: true,
    });
    this.bindEvents();
    /* Light and dark change while the drawing stands. */
    this.theme = new MutationObserver(() => this.cy?.style(styleSheet(types, look(this.container))));
    this.theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    this.runLayout(this.mode);
  }

  bindEvents() {
    this.cy.on('tap', event => {
      if (event.target === this.cy) {
        this.clearFocus();
        this.callbacks.onSelect?.(null, 'background');
      }
    });
    this.cy.on('tap', 'node', event => {
      const node = event.target;
      this.focus(node);
      this.callbacks.onSelect?.(node.data('raw'), 'node');
    });
    this.cy.on('tap', 'edge', event => {
      const edge = event.target;
      this.focus(edge);
      this.callbacks.onSelect?.(edge.data('raw'), 'edge');
    });
  }

  runLayout(mode) {
    let fired = false;
    const done = () => {
      if (fired || !this.cy) return;
      fired = true;
      this.fitTo(this.cy.elements(), 56);
      this.callbacks.onReady?.({
        nodes: this.cy.nodes().length,
        edges: this.cy.edges().length,
      });
    };
    this.cy.one('layoutstop', done);
    const layout = this.cy.layout(mode === 'plan' ? planLayout(this.cy) : networkLayout(this.cy));
    layout.run();
    window.setTimeout(done, 300);
  }

  focus(element) {
    this.clearFocus();
    const neighbourhood = element.isNode() ? element.closedNeighborhood() : element.connectedNodes().union(element);
    neighbourhood.addClass('is-neighbour');
    this.cy.elements().not(neighbourhood).addClass('is-faded');
    element.addClass('is-selected');
  }

  /* As large as the stage has room for, but never larger than the page's own letters need. */
  fitTo(elements, padding) {
    this.cy.fit(elements, padding);
    if (this.cy.zoom() <= LARGEST_FIT) return;
    this.cy.zoom(LARGEST_FIT);
    this.cy.center(elements);
  }

  fit() {
    if (!this.cy || !this.cy.elements().length) return false;
    this.fitTo(this.cy.elements(), 56);
    return true;
  }

  zoomBy(factor) {
    if (!this.cy) return false;
    const zoom = Math.max(this.cy.minZoom(), Math.min(this.cy.maxZoom(), this.cy.zoom() * factor));
    this.cy.zoom({
      level: zoom,
      renderedPosition: {
        x: this.container.clientWidth / 2,
        y: this.container.clientHeight / 2,
      },
    });
    return true;
  }

  relayout() {
    if (!this.cy) return false;
    this.clearFocus();
    this.runLayout(this.mode);
    return true;
  }

  focusNode(nodeId, markSearch = false) {
    if (!this.cy || !nodeId) return null;
    const node = this.cy.getElementById(String(nodeId));
    if (!node || !node.length) return null;
    this.focus(node);
    if (markSearch) node.addClass('is-search-result');
    this.fitTo(node.closedNeighborhood(), 88);
    this.cy.center(node);
    return node.data('raw') || null;
  }

  search(query) {
    if (!this.cy) return { match: null, count: 0 };
    const needle = String(query || '').trim().toLowerCase();
    this.cy.nodes().removeClass('is-search-result');
    if (!needle) {
      this.clearFocus();
      return { match: null, count: 0 };
    }
    const matches = this.cy.nodes().filter(node => {
      const raw = node.data('raw') || {};
      const meta = raw.meta || {};
      const text = [
        raw.label,
        raw.id,
        raw.type,
        ...Object.values(meta),
      ].join(' ').toLowerCase();
      return text.includes(needle);
    });
    if (!matches.length) return { match: null, count: 0 };
    const sorted = matches.toArray().sort((a, b) => {
      const labelA = String(a.data('raw')?.label || '').toLowerCase();
      const labelB = String(b.data('raw')?.label || '').toLowerCase();
      const scoreA = labelA === needle ? 0 : labelA.startsWith(needle) ? 1 : 2;
      const scoreB = labelB === needle ? 0 : labelB.startsWith(needle) ? 1 : 2;
      return scoreA - scoreB || labelA.localeCompare(labelB);
    });
    const node = sorted[0];
    const raw = this.focusNode(node.id(), true);
    return { match: raw, count: matches.length };
  }

  clearFocus() {
    this.cy?.elements().removeClass('is-faded is-neighbour is-selected is-search-result');
  }

  destroy() {
    this.theme?.disconnect();
    if (this.cy) {
      this.cy.destroy();
      this.cy = null;
    }
    this.container.innerHTML = '';
  }
}

window.TimetableCyGraphViewer = TimetableCyGraphViewer;
