"""The university's portal as the Chrome helper (``core/chrome_helper/``) meets it, on this computer.

The same addresses and the same marks in the pages, and the habits of the real one that the helper
has to live with (seen on 2027-01-01):

- it answers 200 to everything. Whoever is not signed in gets its public first page;
- an enquiry that is not opened from one of its own pages counts as not signed in;
- some new sessions show its error page instead of the sign-in, for as long as they last;
- some answers never come;
- its pages are in UTF-8 or in windows-1256, and do not always say so in the answer's head.

What the real enquiry FORM looks like is not known: nobody saved one. So it comes in two kinds here,
one that can be sent as it is, and one that only its own script can send. The form of the college's
list of sections is known (seen on 2027-01-02), and so is its answer. Everybody is invented.
"""

from __future__ import annotations

import datetime
import ssl
import tempfile
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.test_scrape_student_response_validation import (
    _confirmed_empty_timetable_html,
    _valid_study_html,
    _valid_timetable_html,
)

PORTAL_HOST = "eas.taibahu.edu.sa"
SIGN_IN_HOST = "login.portal.test"
HOME = f"https://{PORTAL_HOST}/TaibahReg/"
STAFF = "INVENTED STAFF MEMBER"
#: The enquiry pages, by what the helper calls them.
ENQUIRIES = {"studentStudyPlanEnquiryEng.do": "plan", "studentSchedualEnquiry.do": "timetable"}
#: The college's list of sections of one term, for men or for women.
SECTIONS = "facultySectionsAvilableSeats.do"

_FIRST_PAGE = "<title>نظام الخدمات الالكترونية</title><p>أهلاً بكم في البوابة</p>"
_ERROR_PAGE = "<body><center>هناك خطأ فى العملية</center></body>"
#: Around every page of a signed-in person: who they are, and links that change things.
_FRAME = """<html dir="rtl"><head><title>{title}</title>{charset}
<link rel="stylesheet" href="portal.css"><script>var signedIn = "{staff}";</script></head><body>
<!-- {staff} -->
<table class="forumline"><tr><td>
<div class="toolbar"><div class="user-profile"><div class="user-details"><span>{staff}</span></div></div>
<ul class="top-icons"><li><a href="signOut.do;jsessionid={key}">خروج</a></li></ul></div></td></tr>
<tr><td><aside class="sidebar"><a href="changeMarks.do?ex=preEx">رصد الدرجات</a></aside></td></tr>
</table>{body}<p><a href="help.do;jsessionid={key}">مساعدة</a></p></body></html>"""
_FORM = """<form name="ask" method="post" action="/TaibahReg/{page};jsessionid={key}?ex=ex">
<input type="hidden" name="token" value="{key}"><input type="checkbox" name="old" value="1">
رقم الطالب <input type="text" name="StudentNumber"><input type="submit" name="send" value="عرض">
<input type="submit" name="print" value="طباعة"></form>"""
#: As it is sent, without its script, this one only shows itself again. Its answer would open in a
#: new tab. And it looks like a study plan: the same kind of table, with the same words in it.
_SCRIPT_FORM = """<table class="forumline" dir="ltr"><tr><td>Registration No</td><td>
<form name="ask" method="post" target="_blank">
<input type="hidden" name="token"> رقم الطالب <input type="text" name="StudentNumber">
<input type="button" name="send" value="عرض" onclick="sendIt()"></form></td></tr></table>
<script>function sendIt() {{ var form = document.forms.ask; form.token.value = "{key}";
  form.action = "/TaibahReg/{page}?ex=ex"; form.submit(); }}</script>"""
#: The choices of the sections' form, by their numbers. The third word of a term is its kind.
_YEARS = {"27": "1448 هـ", "26": "1447هـ"}
_TERMS = {"1": "الأول (فصلي)", "2": "الثــــــاني (فصلي)", "3": "الصيفي (جميع الفصول)"}
_STUDY = {"10": "انتظام - طلاب", "20": "انتظام - طالبات"}
_COLLEGE = {"facultyCode": "33", "branchCode": "0"}
#: The lists of colleges and departments are empty, and have other names, until the portal's own
#: script has filled them.
_SECTIONS_FORM = """<form name="myform" method="post" action="{page};jsessionid={key}">
<input type="hidden" name="ex" value="ex"><input type="hidden" name="who" value="{key}">{choices}
<select name="faculty"><option value="">-</option></select>
<select name="branch"><option value="">-</option></select><input type="submit" value="عرض"></form>"""
_SECTIONS_LIST = """<table border="1"><tr><th colspan="4">كشف مقرارات كلية</th></tr>
<tr><td colspan="3">{study}</td><th>:نوع الدراسة</th></tr>
<tr><td colspan="3">علوم وهندسة الحاسب الآلي</td><th>:الكلية</th></tr>
<tr><td>{term}</td><th>:الفصل الدراسي</th><td> {year}</td><th>:السنة الدراسية</th></tr></table>
<table border="1"><tr><th dir="rtl">المسجل</th><th dir="rtl">المتاح</th><th dir="rtl">الخميس</th>
<th dir="rtl">الاربعاء</th><th dir="rtl">الثلاثاء</th><th dir="rtl">الاثنين</th>
<th dir="rtl">الاحد</th><th dir="rtl">استاذ المادة</th><th dir="rtl">الشعبة</th>
<th dir="rtl">اسم المادة</th><th dir="rtl" colspan="2">رمز المادةو الرقم</th><th dir="rtl">م</th></tr>
{rows}</table>"""
#: Its script comes last, as on most pages: without it the page is there, and not finished.
_SIGN_IN = """<title>تسجيل الدخول</title><p><a id="signIn" href="staffLogin.do?ex=authLogin">دخول</a></p>
<script src="portal.js"></script>"""
_AT_MICROSOFT = (
    f"""<title>Sign in</title><a id="yes" href="{HOME}staffLogin.do?ex=authCode">Yes</a>"""
)


def pages_of(student: int, name: str = "Invented Student") -> dict[str, str]:
    """A study plan and a timetable of 1448/1, as the portal shows them, without its frame."""
    plan = _valid_study_html().replace("990101", str(student)).replace("Fresh Student Name", name)
    return {"plan": plan, "timetable": _valid_timetable_html(student_id=student)}


class ImitationPortal:
    """Serves until :meth:`close`. What it is asked is in ``asked``: ``"POST page.do ex"``."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        #: Whose study plan was shown, in this order.
        self.plans_of: list[int] = []
        self.students: dict[int, dict[str, str]] = {}
        #: The college's lists, by term and side: ``{"1448/2 M": [a row, …]}``. Of any other it shows
        #: its error page, as for a form that is not filled in.
        self.lists: dict[str, list[str]] = {}
        #: What it shows in the place of another list, ``{"1448/2 M": "1448/2 F"}``, and the page that
        #: the form of the lists is sent to.
        self.instead: dict[str, str] = {}
        self.lists_from = SECTIONS
        #: So many of the next new sessions are stuck on the error page.
        self.stuck = 0
        #: The next answers to these never come: ``["GET studentSchedualEnquiry.do preEx"]``.
        self.silent: list[str] = []
        #: And here the line is cut instead: the browser shows an error of its own. It also asks again
        #: by itself when it had opened that line in advance: how often it is cut is not how often the
        #: helper tried.
        self.cut: list[str] = []
        #: So many seconds pass before the answer to an enquiry.
        self.late = 0.0
        #: What is asked of this student is answered when nobody stands here any more.
        self.holds_up: int | None = None
        self.only_by_script = False
        #: It shows the form, and its first page to everybody who sends a number with it.
        self.forgetful = False
        #: The form stands under every answer too, for the next number. Not seen on the real one.
        self.form_stays = False
        self.charset = "windows-1256"
        self.sessions: dict[str, dict[str, Any]] = {}
        self._over = threading.Event()
        portal = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                portal._answer(self, "GET", {})

            def do_POST(self) -> None:
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("ascii")
                portal._answer(self, "POST", {k: v[0] for k, v in parse_qs(sent).items()})

            def log_message(self, *args: object) -> None:
                """Quiet."""

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.socket = own_certificate().wrap_socket(self._server.socket, server_side=True)
        self.port: int = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._over.set()
        self._server.shutdown()
        self._server.server_close()

    def sign_out_everybody(self) -> None:
        for session in self.sessions.values():
            session["signed_in"] = False

    # ── the answers ──

    def _session(self, request: BaseHTTPRequestHandler) -> tuple[str, dict[str, Any], bool]:
        cookie = SimpleCookie(request.headers.get("Cookie", "")).get("JSESSIONID")
        if cookie and cookie.value in self.sessions:
            return cookie.value, self.sessions[cookie.value], False
        key = f"KEY{len(self.sessions) + 1:04}"
        self.sessions[key] = {"stuck": self.stuck > 0, "signed_in": False}
        self.stuck = max(0, self.stuck - 1)
        return key, self.sessions[key], True

    def _answer(self, request: BaseHTTPRequestHandler, method: str, sent: dict[str, str]) -> None:
        url = urlsplit(request.path)
        if (request.headers.get("Host") or "").startswith(SIGN_IN_HOST):
            if not self._is_lost("GET Microsoft"):
                self._send(request, _AT_MICROSOFT)
            return
        if not url.path.startswith("/TaibahReg/"):
            self._send(request, "", status=404)  # a tab's icon: not the application's
            return
        key, session, new = self._session(request)
        head = {"Set-Cookie": f"JSESSIONID={key}; Path=/TaibahReg; HttpOnly; Secure"} if new else {}
        page = url.path.rsplit("/", 1)[-1].partition(";")[0]
        step = parse_qs(url.query).get("ex", [""])[0]
        if page == SECTIONS and method == "POST":
            step = self._list_wanted(sent, key)
        asked = f"{method} {page} {step}".strip()
        if page.endswith(".do"):  # not the styles and pictures of a page that is shown
            self.asked.append(asked)
        if self._is_lost(asked):
            return
        if step not in ("", "preEx"):
            self._over.wait(self.late)
        while self.holds_up and sent.get("StudentNumber") == str(self.holds_up):
            if self._over.wait(0.05):
                break
        if not page.endswith(".do"):
            self._send(request, "", head)
            return
        goes_to = {
            ("staffLogin.do", "authLogin"): f"https://{SIGN_IN_HOST}/",
            ("staffLogin.do", "authCode"): "staffWelcomePage.do",
        }.get((page, step))
        if goes_to and not session["stuck"]:
            session["signed_in"] = step == "authCode" or session["signed_in"]
            self._send(request, "", {**head, "Location": goes_to}, status=302)
            return
        self._send(request, self._page(request, page, step, sent, key, session), head)

    def _is_lost(self, asked: str) -> bool:
        if asked in self.cut:
            self.cut.remove(asked)
            return True
        if asked in self.silent:
            self.silent.remove(asked)
            self._over.wait(90)
            return True
        return False

    def _list_wanted(self, sent: dict[str, str], key: str) -> str:
        """``"1448/2 M"`` for a form that is filled in, and ``"?"`` for any other."""
        year, study = _YEARS.get(sent.get("yearCode", "")), _STUDY.get(sent.get("studyCode", ""))
        whole = {**_COLLEGE, "ex": "ex", "who": key}
        if not year or not study or any(sent.get(name) != value for name, value in whole.items()):
            return "?"
        return f"{year[:4]}/{sent.get('campusCode')} {'M' if study == _STUDY['10'] else 'F'}"

    def _sections(self, step: str, key: str) -> str | None:
        """The empty form, or the list that was asked for."""
        if step == "preEx":
            choices = "".join(
                f'<select name="{name}"><option value="">-</option>'
                + "".join(f'<option value="{code}">{said}</option>' for code, said in all_.items())
                + "</select>"
                for name, all_ in (
                    ("yearCode", _YEARS),
                    ("campusCode", _TERMS),
                    ("studyCode", _STUDY),
                )
            )
            return _SECTIONS_FORM.format(page=self.lists_from, key=key, choices=choices)
        step = self.instead.get(step, step)
        rows = self.lists.get(step)
        if rows is None:
            return None
        term, side = step.split()
        return _SECTIONS_LIST.format(
            study=_STUDY["10" if side == "M" else "20"],
            term=_TERMS[term[-1]].partition(" (")[0],
            year=f"{term[:4]} هـ",
            rows="".join(rows),
        )

    def _page(
        self,
        request: BaseHTTPRequestHandler,
        page: str,
        step: str,
        sent: dict[str, str],
        key: str,
        session: dict[str, Any],
    ) -> str:
        if page == "staffLogin.do":
            return _ERROR_PAGE if session["stuck"] else _SIGN_IN
        from_here = (request.headers.get("Referer") or "").startswith(HOME)
        if not session["signed_in"] or not from_here or (self.forgetful and step == "ex"):
            return _FIRST_PAGE
        title, body = "البوابة", "<p>أهلاً</p>"
        if page == SECTIONS:
            body = self._sections(step, key)
            if body is None:
                return _ERROR_PAGE
        kind = ENQUIRIES.get(page)
        if kind:
            title = "Student plan" if kind == "plan" else "الجدول الدراسي لطالب"
            form = (_SCRIPT_FORM if self.only_by_script else _FORM).format(page=page, key=key)
            pressed = sent.get("token") == key and ("send" in sent or self.only_by_script)
            if step == "ex" and pressed and "print" not in sent and "old" not in sent:
                if kind == "plan":
                    self.plans_of.append(int(sent["StudentNumber"]))
                student = self.students.get(int(sent["StudentNumber"]), {})
                body = student.get(kind) or _confirmed_empty_timetable_html()
                body += form if self.form_stays else ""
            else:
                body = form
        charset = f'<meta http-equiv="Content-Type" content="text/html; charset={self.charset}">'
        return _FRAME.format(title=title, charset=charset, staff=STAFF, key=key, body=body)

    def _send(
        self,
        request: BaseHTTPRequestHandler,
        text: str,
        head: dict[str, str] | None = None,
        status: int = 200,
    ) -> None:
        answer = text.encode(self.charset)
        request.send_response(status)
        # The charset is left to the page, and without one there the browser has to guess.
        plain = "charset=" not in text
        kind = f"text/html;charset={self.charset}" if plain else "text/html"
        for name, value in {
            "Content-Type": kind,
            "Content-Length": str(len(answer)),
            "Cache-Control": "no-store",
            **(head or {}),
        }.items():
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(answer)


def own_certificate() -> ssl.SSLContext:
    """For this run only. The browser of a test is told to take any."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "imitation portal")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(PORTAL_HOST), x509.DNSName(SIGN_IN_HOST)]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "both.pem"
        file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            + certificate.public_bytes(serialization.Encoding.PEM)
        )
        context.load_cert_chain(file)
    return context
