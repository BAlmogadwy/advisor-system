/* The department files on the exam timetable's reading page (exam_read.html). */
(function () {
  'use strict';

  const form = document.getElementById('examReadFiles');
  if (!form) return;
  const status = document.getElementById('examReadFilesStatus');
  const button = form.querySelector('button[type="submit"]');
  const arabic = (document.documentElement.lang || '').toLowerCase().startsWith('ar');
  const say = (en, ar) => (arabic ? ar : en);
  const chosen = name => [...form.querySelectorAll(`input[name="${name}"]:checked`)].map(box => box.value);

  async function refusal(response) {
    try { return (await response.json()).error || ''; } catch { return ''; }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const departments = chosen('departments');
    const genders = chosen('genders');
    if (!departments.length || !genders.length) {
      status.textContent = say('Choose at least one department and one student group.', 'اختر قسماً واحداً وفئة طلاب واحدة على الأقل.');
      return;
    }
    button.disabled = true;
    status.textContent = say('Preparing the files…', 'جارٍ تجهيز الملفات…');
    try {
      const response = await fetch(form.dataset.url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': form.querySelector('[name="csrfmiddlewaretoken"]').value,
        },
        body: JSON.stringify({ departments, genders, language: arabic ? 'ar' : 'en' }),
      });
      if (!response.ok || response.redirected) throw new Error(await refusal(response));
      const named = /filename="?([^";]+)"?/i.exec(response.headers.get('content-disposition') || '');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = (named?.[1] || 'department-exams.xlsx').replace(/[\\/]/g, '_');
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      status.textContent = say('The download has started.', 'بدأ التنزيل.');
    } catch (error) {
      status.textContent = error.message && !(error instanceof TypeError)
        ? error.message
        : say('The files could not be downloaded. Try again.', 'تعذّر تنزيل الملفات. أعد المحاولة.');
    } finally {
      button.disabled = false;
    }
  });
})();
