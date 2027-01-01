/* page-student-graduation.js: the map of an advisee's scenario (advisor_student_graduation.html).

   The page has the terms in a table. The map has the same courses, with what leads to what. */
(function () {
  'use strict';

  const presentation = window.__STUDENT_GRADUATION_PRESENTATION__;
  const host = document.getElementById('sgGraph');
  const termButton = document.getElementById('sgPgTerm');
  const chainButton = document.getElementById('sgPgChain');
  if (!presentation || !host || !termButton || !chainButton || !window.PrereqGraph) return;
  const AR = (document.documentElement.lang || '').toLowerCase().startsWith('ar');

  /* The courses that are left, and of those passed only the ones a course that is left asks for.
     Forty courses passed long ago do not stand in the way of anything. */
  function focusRemainingPath(source) {
    const items = Array.isArray(source.items) ? source.items : [];
    const statuses = source.statusOf || {};
    const allNodes = Array.isArray(source.extraNodes) ? source.extraNodes : [];
    const kept = new Set(allNodes.filter(code => statuses[code] !== 'passed'));
    items.forEach(edge => {
      if (kept.has(edge.course_code) && statuses[edge.prerequisite_course_code] === 'passed') {
        kept.add(edge.prerequisite_course_code);
      }
    });
    const pick = values => Object.fromEntries(
      Object.entries(values || {}).filter(([code]) => kept.has(code))
    );
    return {
      items: items.filter(edge => (
        kept.has(edge.course_code) && kept.has(edge.prerequisite_course_code)
      )),
      termOf: pick(source.termOf),
      nameOf: pick(source.nameOf),
      labelOf: pick(source.labelOf),
      statusOf: pick(statuses),
      extraNodes: Array.from(kept),
    };
  }

  const graph = focusRemainingPath(presentation.graph || {});
  const bandLabels = presentation.band_labels || {};
  const proposed = ['recommended_current_term', 'optimized_current_offerings'].includes(presentation.planning_baseline_kind);

  /* Values arrive in a deliberately language-neutral presentation contract. */
  function localiseBand(value) {
    const label = String(value == null ? '' : value);
    if (label === 'Completed before the scenario') {
      return AR ? 'مجتاز قبل فصل البداية' : 'Completed before the scenario';
    }
    if (label.indexOf('Recommended starting term ') === 0) {
      const term = label.slice('Recommended starting term '.length);
      return AR
        ? `المقررات الموصى بها لفصل البداية: ${term}`
        : `Recommended starting-term courses ${term}`;
    }
    if (label.indexOf('Registered timetable ') === 0) {
      const term = label.slice('Registered timetable '.length);
      return AR ? `الجدول المسجّل لفصل البداية: ${term}` : `Registered timetable ${term}`;
    }
    if (label.indexOf('Optimized current offerings ') === 0) {
      const term = label.slice('Optimized current offerings '.length);
      return AR
        ? `العروض المحسّنة لفصل البداية: ${term}`
        : `Optimized current offerings ${term}`;
    }
    if (label.indexOf('Planning baseline ') === 0) {
      const term = label.slice('Planning baseline '.length);
      return AR ? `فصل البداية: ${term}` : `Planning baseline term ${term}`;
    }
    if (label.indexOf('Current ') === 0) {
      // Stored adviser presentations created before the baseline terminology
      // changed still use this prefix. Read them without repeating the old,
      // potentially false claim that the configured planning term is "current".
      const term = label.slice('Current '.length);
      return AR ? `فصل البداية: ${term}` : `Planning baseline term ${term}`;
    }
    if (label.indexOf('Projected ') === 0) {
      const term = label.slice('Projected '.length);
      return AR ? `فصل تقديري: ${term}` : `Projected term ${term}`;
    }
    return label;
  }

  function bandLabel(number) {
    const key = String(number);
    if (Object.prototype.hasOwnProperty.call(bandLabels, key)) {
      return localiseBand(bandLabels[key]);
    }
    return AR ? `الفصل التقديري: ${number}` : `Scenario term ${number}`;
  }

  /* The short name of a term stands over its column, the whole one in its tooltip. */
  function compactBandLabel(number) {
    const key = String(number);
    const raw = Object.prototype.hasOwnProperty.call(bandLabels, key)
      ? String(bandLabels[key] == null ? '' : bandLabels[key])
      : '';
    if (raw === 'Completed before the scenario') {
      return AR ? 'قبل البداية' : 'Before baseline';
    }
    const baselinePrefixes = [
      'Recommended starting term ',
      'Registered timetable ',
      'Optimized current offerings ',
      'Planning baseline ',
      'Current ',
    ];
    const baselinePrefix = baselinePrefixes.find(prefix => raw.indexOf(prefix) === 0);
    if (baselinePrefix) {
      const term = raw.slice(baselinePrefix.length);
      return AR ? `البداية ${term}` : `Baseline ${term}`;
    }
    if (raw.indexOf('Projected ') === 0) {
      const term = raw.slice('Projected '.length);
      return AR ? `الفصل ${term}` : `Term ${term}`;
    }
    return AR ? `الفصل ${number}` : `Term ${number}`;
  }

  const words = {
    termHeading: compactBandLabel,
    termHeadingTitle: bandLabel,
    pgPassed: AR ? 'مجتاز قبل فصل البداية' : 'Passed before the starting term',
    pgStudying: AR ? 'مسجّل فعليًا، ويُفترض اجتيازه' : 'Registered, assumed passed by term end',
    pgOpen: proposed
      ? (AR ? 'مقرر مقترح في المسار' : 'Proposed in the scenario')
      : (AR ? 'مُدرج في فصل تقديري' : 'Planned in the scenario'),
    pgLocked: AR ? 'تعذّر تحديد فصل مناسب له' : 'No term found for it',
  };

  function draw(mode) {
    window.PrereqGraph.render(graph.items, host, { ...graph, mode, warnings: false, t: words });
    termButton.setAttribute('aria-pressed', String(mode === 'term'));
    chainButton.setAttribute('aria-pressed', String(mode === 'depth'));
  }

  termButton.addEventListener('click', () => draw('term'));
  chainButton.addEventListener('click', () => draw('depth'));
  draw('term');
})();
