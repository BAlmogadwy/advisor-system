"""Extensions: services a department may offer its students, each switched on or off by it.

What every extension needs stands here once:

* ``registry``   the one list of extensions, and what one has to say about itself (``base``);
* ``switches``   on or off for each department, with the department's own values;
* ``requests``   what a student asks for: number, state, who has it, history;
* ``letters``    official letters: drawn, issued, withdrawn, checked by anybody;
* ``signatures`` the signature, the stamp and the paper of a department;
* ``pictures``   what is done to a picture before it is kept;
* ``files``      small files, in the database so that the nightly copy holds them;
* ``menu``       the lines in the menus and on a student's home page;
* ``words``      a closed list of words in both languages.

An extension is a package of its own beside this one (``core.services.training`` is the first).
It adds one entry to the registry, its settings page and its own rules. Nothing in here names it.

Nothing in here is a registration or a timetable, and no code that makes a timetable reads it
(``tests/test_extensions_guard.py``).
"""
