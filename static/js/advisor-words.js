/* advisor-words.js: the words of an answer, on the student's page (page-student-advisor.js), on the
   staff's (page-virtual-advisor.js) and in the picture that the Telegram channel sends.

   An answer is somebody else's text: it is built of nodes, never of markup. Of what a model writes
   the bold words and the lists are drawn; anything else stays as it is written.

   ONE DIRECTION FOR A WHOLE ANSWER. With `dir="auto"` on each paragraph and item, an item that
   begins with a course code runs left to right among Arabic ones, and a list stands at both sides of
   the page. The server names the language of an answer before it is written (`language`); without
   that name the first strong letter decides. Counting letters does not: an Arabic sentence about
   «Introduction to Artificial Intelligence» has more Latin letters than Arabic ones.

   NUMBERS AFTER ARABIC ARE ISOLATED, and nothing else is. Behind an Arabic letter a hyphen does not
   join two numbers (UAX#9, rule W4), so «09:00-10:15» is drawn as «10:15-09:00». Behind a Latin
   letter they are one piece with it, and isolating them would break what stands round them: a mail
   address came out backwards. So a run of digits is isolated only where the last strong letter
   before it runs right to left. */
'use strict';

/* `AR`: the page is Arabic, which decides where the text itself does not. */
window.advisorWords = function (AR) {
  function el(tag, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    return node;
  }

  /* Hebrew to NKo and the Arabic presentation forms, without their digits, marks and signs, which
     decide no direction. And Latin to Armenian, without the signs × and ÷ among them. */
  const RTL_STRONG = /[א-״ؠ-يٮ-ۓەۥۦۮۯۺ-ۿܐ-ݏހ-ޥޱߊ-ߪࡠ-ࡪࢠ-ࢴיִ-ﴽﵐ-ﷻﹰ-ﻼ]/;
  const LTR_STRONG = /[A-Za-zÀ-ÖØ-öø-ʯͰ-ͳͶ-ͽͿ-ϿЀ-ԯԱ-Ֆա-և]/;

  /* For a short label that no message stands behind: a title, a case number, a source. */
  function textDirection(text) {
    const source = String(text == null ? '' : text);
    for (let i = 0; i < source.length; i += 1) {
      const ch = source.charAt(i);
      if (RTL_STRONG.test(ch)) return 'rtl';
      if (LTR_STRONG.test(ch)) return 'ltr';
    }
    return AR ? 'rtl' : 'ltr';
  }

  const DIGIT_RUN = /[0-9](?:[0-9 \t:.\/-]*[0-9])?/g;

  /* The last strong letter, kept over the pieces that `**bold**` makes of one block. */
  function strongScanner(dir) {
    return { last: dir === 'rtl' ? 'rtl' : 'ltr' };
  }

  function trackStrong(state, text) {
    for (let i = 0; i < text.length; i += 1) {
      const ch = text.charAt(i);
      if (RTL_STRONG.test(ch)) state.last = 'rtl';
      else if (LTR_STRONG.test(ch)) state.last = 'ltr';
    }
  }

  function appendIsolated(node, text, state) {
    const source = String(text);
    let cursor = 0;
    let match;
    DIGIT_RUN.lastIndex = 0;
    while ((match = DIGIT_RUN.exec(source)) !== null) {
      const before = source.slice(cursor, match.index);
      trackStrong(state, before);
      if (before) node.appendChild(document.createTextNode(before));

      if (state.last === 'rtl') {
        const run = el('bdi');
        run.textContent = match[0];
        run.setAttribute('dir', 'ltr');
        node.appendChild(run);
      } else {
        node.appendChild(document.createTextNode(match[0]));
      }
      cursor = match.index + match[0].length;
    }
    const tail = source.slice(cursor);
    if (tail) {
      trackStrong(state, tail);
      node.appendChild(document.createTextNode(tail));
    }
    return node;
  }

  function appendDirected(node, text, dir, state) {
    if (dir === 'rtl') return appendIsolated(node, text, state || strongScanner(dir));
    node.appendChild(document.createTextNode(String(text)));
    return node;
  }

  /* A label in its own direction. */
  function writeText(node, text) {
    const dir = textDirection(text);
    node.setAttribute('dir', dir);
    return appendDirected(node, text, dir);
  }

  const BOLD = /\*\*([^*]+)\*\*/g;
  const BULLET = /^\s*[*•-]\s+(.*)$/;
  const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;

  function inlineInto(node, text, dir) {
    const source = String(text);
    const state = strongScanner(dir);
    let cursor = 0;
    let match;
    BOLD.lastIndex = 0;
    while ((match = BOLD.exec(source)) !== null) {
      if (match.index > cursor) {
        appendDirected(node, source.slice(cursor, match.index), dir, state);
      }
      node.appendChild(appendDirected(el('strong'), match[1], dir, state));
      cursor = match.index + match[0].length;
    }
    if (cursor < source.length) {
      appendDirected(node, source.slice(cursor), dir, state);
    }
    return node;
  }

  /* The whole answer. `language` is 'ar' or 'en', as the server said, or nothing. */
  function renderBody(text, language) {
    const wrap = el('div', 'sa-body');
    const dir = language === 'ar' ? 'rtl' : language === 'en' ? 'ltr' : textDirection(text);
    wrap.setAttribute('dir', dir);

    let list = null;
    let listTag = '';
    let para = null;

    String(text).split('\n').forEach(function (line) {
      const bullet = BULLET.exec(line);
      const numbered = bullet ? null : NUMBERED.exec(line);
      const item = bullet || numbered;

      if (item) {
        const tag = bullet ? 'ul' : 'ol';
        para = null;
        if (!list || listTag !== tag) {
          list = el(tag, 'sa-list');
          wrap.appendChild(list);
          listTag = tag;
        }
        wrap.lastChild.appendChild(inlineInto(el('li'), item[1], dir));
        return;
      }

      list = null;
      listTag = '';
      if (!line.trim()) {
        para = null;
        return;
      }
      if (!para) {
        para = el('p', 'sa-para');
        wrap.appendChild(para);
      } else {
        // A single new line is structure the reader can see.
        para.appendChild(document.createTextNode('\n'));
      }
      inlineInto(para, line, dir);
    });

    if (!wrap.childNodes.length) wrap.appendChild(el('p', 'sa-para'));
    return wrap;
  }

  return { textDirection, appendDirected, writeText, renderBody };
};
