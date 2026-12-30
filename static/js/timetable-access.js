/* What this person may do with class timetables, on the workspace and the split
   view. The server decides every action (core/services/access); this only keeps the
   pages from offering what it would refuse. With the roles switched off the page
   carries no list and everything here says "as before". */
(function (root) {
  'use strict';

  const isArabic = () => (document.documentElement.lang || '').toLowerCase().startsWith('ar');
  const say = (en, ar) => (isArabic() ? ar : en);

  function read() {
    const holder = document.getElementById('timetableAccess');
    try { return holder ? JSON.parse(holder.textContent) || {} : {}; } catch { return {}; }
  }

  /* The roles decide for this person: a new timetable names its programmes and side. */
  const asksForArea = () => read().roles_decide === true;
  const canMake = () => read().can_make_timetables !== false;
  const programmes = () => read().programmes || [];
  const sides = () => read().sides || ['M', 'F'];

  /* A timetable that is open but not theirs to change. In one of several departments the
     sections of some may be (`edit_departments`): ask with a section, which says its
     `department`, or with OWN whether any of them are. */
  const OWN = {};
  const theirs = scenario => scenario?.edit_departments || [];
  const viewOnly = (scenario, section = null) => scenario?.can_edit === false
    && !(section === OWN ? theirs(scenario).length : theirs(scenario).includes(section?.department?.code));
  const viewOnlyWords = scenario => (theirs(scenario).length
    ? say('In this timetable you can change the sections of your own department only.',
      'يمكنك في هذا الجدول تعديل شعب قسمك فقط.')
    : say('You can view this timetable. Your roles do not include changing it.',
      'يمكنك عرض هذا الجدول، ولا تشمل أدوارك تعديله.'));
  /* The mark beside the timetable's name. */
  function mark(chip, scenario) {
    if (!chip) return;
    chip.hidden = !viewOnly(scenario);
    chip.textContent = theirs(scenario).length ? say('Your sections only', 'شعب قسمك فقط') : say('View only', 'عرض فقط');
  }
  /* Somebody of one of its departments reads no student's name there. */
  const namesStudents = scenario => !scenario?.edit_departments;

  /* Requests that change one timetable; asking for its export is not one. */
  const CHANGES = /^\/ops\/tw\/(?:placements|boards|sections|section-\w+|repair|scenarios\/\d+)\/(?!export)/;
  /* Of these, the ones about single sections: the server knows whose each one is. */
  const OF_SECTIONS = /^\/ops\/tw\/(?:placements\/|section-\w+\/|scenarios\/\d+\/budget\/(?!meeting))/;
  /* Why a page does not even send this change, or ''. */
  const holdsBack = (scenario, url) => (viewOnly(scenario, OF_SECTIONS.test(url) ? OWN : null) && CHANGES.test(url)
    ? viewOnlyWords(scenario) : '');

  /* One covered only partly has a page of its own, without students. */
  const optionText = (scenario, text) => (scenario?.part_url ? `${text} · ${say('view only', 'عرض فقط')}` : text);
  function openPart(scenarios, id) {
    const url = (scenarios || []).find(one => String(one.id) === String(id))?.part_url;
    if (!url || !url.startsWith('/timetable-workspace/part/')) return false;
    root.location.assign(url);
    return true;
  }

  /* The programmes and the side of a new blank timetable, drawn into a dialog. */
  function drawArea(box, prefix) {
    if (!box) return;
    const codes = programmes();
    const names = { M: say('Male (M)', 'طلاب (M)'), F: say('Female (F)', 'طالبات (F)') };
    box.innerHTML = String(safeHtml`<fieldset class="ux-field"><legend class="ux-field-label">${say('Programmes', 'البرامج')}</legend>
      <div class="tw-chip-grid">${codes.map(code => safeHtml`<label class="chip-toggle"><input type="checkbox" name="${prefix}Programme" value="${code}"><bdi>${code}</bdi></label>`)}</div></fieldset>
      <fieldset class="ux-field"><legend class="ux-field-label">${say('Section', 'الشعبة')}</legend>
      <div class="ux-seg">${sides().map(side => safeHtml`<label class="ux-seg-item"><input type="radio" name="${prefix}Side" value="${side}">${names[side]}</label>`)}</div></fieldset>`);
    // With one choice there is nothing to choose.
    const boxes = box.querySelectorAll('input[type="checkbox"]');
    if (boxes.length === 1) boxes[0].checked = true;
    const side = box.querySelector('input[type="radio"]');
    if (side) side.checked = true;
  }
  function areaValues(prefix, scope = document) {
    return {
      program: [...scope.querySelectorAll(`input[name="${prefix}Programme"]:checked`)].map(box => box.value).join(','),
      section: scope.querySelector(`input[name="${prefix}Side"]:checked`)?.value || '',
    };
  }

  /* Once, as the page starts: controls the person has no role for are not shown, and
     the Generate form offers only the sides they work on. */
  function applyTo({ make = [], electives = [], sideRadios = '' } = {}) {
    const held = read();
    const hide = ids => ids.forEach(id => { const el = document.getElementById(id); if (el) el.hidden = true; });
    if (held.can_make_timetables === false) hide(make);
    if (held.can_map_electives === false) hide(electives);
    if (!sideRadios || !asksForArea()) return;
    document.querySelectorAll(`input[name="${sideRadios}"]`).forEach(radio => {
      if (!sides().includes(radio.value)) radio.closest('label')?.remove();
    });
    const first = document.querySelector(`input[name="${sideRadios}"]`);
    if (first) first.checked = true;
  }
  const chooseProgramme = () => say('Choose at least one programme.', 'اختر برنامجاً واحداً على الأقل.');

  root.TimetableAccess = {
    OWN, asksForArea, canMake, programmes, sides, viewOnly, viewOnlyWords, mark, namesStudents, holdsBack,
    optionText, openPart, drawArea, areaValues, chooseProgramme, applyTo,
  };
})(typeof window === 'undefined' ? globalThis : window);
