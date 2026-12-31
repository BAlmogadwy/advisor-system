// One official letter on one page. Every word comes from letter.json, as data: nothing that
// anybody typed is ever read as a command. The pictures beside it have fixed names.
//
// A text is a list of runs, [direction, words]. Latin words and telephone numbers inside Arabic
// are runs of their own, so that a full stop or a bracket stays on its right side.
#let d = json("letter.json")
#let ink = rgb("#17202b")
#let quiet = rgb("#5a6573")
#let edge = rgb("#c3ccd6")

#set document(title: d.title, author: d.author, date: none)
#set text(font: "Amiri", size: d.size * 1pt, lang: "ar", dir: rtl, fill: ink, hyphenate: false)
#set par(justify: false, leading: 0.72em, spacing: 1.05em)
#set page(
  paper: "a4",
  margin: (top: d.top * 1mm, bottom: d.bottom * 1mm, x: 22mm),
  background: {
    if d.paper != none { place(image(d.paper, width: 100%, height: 100%, fit: "stretch")) }
    if d.mark != none {
      place(center + horizon, rotate(-32deg, text(size: 104pt, weight: "bold", fill: rgb("#e3e8ee"), d.mark)))
    }
  },
)

// An e-mail address stays on one line: cut at a hyphen, nobody could tell whether the hyphen
// belongs to it. A line holds about 70 letters, so a longer one is cut as before.
#show regex("[^\s@]+@[^\s@]+"): it => if it.text.len() <= 60 { box(it) } else { it }

#let run(one) = text(dir: if one.at(0) == "ltr" { ltr } else { rtl }, one.at(1))
// The empty space in front belongs to the letter, not to the run: so a text of one Latin run
// still starts on the right.
#let say(runs) = { h(0pt); runs.map(run).join() }

// The page has to be one: a text that does not fit is refused, never cut and never continued.
#context assert(counter(page).final().first() == 1, message: "LETTER_TOO_LONG")

#let dates = {
  set text(size: 0.84em)
  grid(
    columns: (auto, auto), column-gutter: 0.7em, row-gutter: 0.62em, align: right,
    ..for (label, value) in d.dates { (text(fill: quiet, say(label)), say(value)) },
  )
}

// The days have a column that holds the longest month, so the head has the same room every day.
#grid(
  columns: (1fr, 62mm), align: (start, end),
  {
    set par(leading: 0.55em)
    set text(weight: "bold", size: 0.94em)
    d.heading.map(say).join(linebreak())
  },
  dates,
)
#if d.heading.len() > 0 { v(-0.2em); line(length: 100%, stroke: 0.6pt + edge) }
#v(1em, weak: true)

#text(size: 1.1em, weight: "bold", if d.to_after.len() > 0 {
  [#say(d.to)#h(1fr)#say(d.to_after)]
} else {
  align(center, say(d.to))
})

#say(d.greeting)

#for one in d.before { par(say(one)) }

#block(
  width: 100%, stroke: 0.6pt + edge, radius: 3pt, inset: (x: 10pt, top: 9pt, bottom: 12pt),
  grid(
    columns: (auto, 1fr), column-gutter: 1.4em, row-gutter: 0.82em, align: right,
    ..for (label, value) in d.facts {
      (text(fill: quiet, size: 0.92em, say(label)), text(weight: "bold", say(value)))
    },
  ),
)

#for one in d.after { par(say(one)) }

#v(1.6em, weak: true)
#align(left, block(width: 72mm, {
  set align(center)
  set par(leading: 0.6em)
  strong(say(d.sign_title))
  box(width: 72mm, height: 27mm, {
    if d.stamp != none { place(center + horizon, dx: -17mm, image(d.stamp, width: 38mm, height: 27mm, fit: "contain")) }
    if d.signature != none { place(center + horizon, dx: 5mm, image(d.signature, width: 42mm, height: 20mm, fit: "contain")) }
    if d.unsigned != none {
      place(center + horizon, text(size: 0.8em, fill: quiet, say(d.unsigned)))
    }
  })
  linebreak()
  strong(say(d.sign_name))
}))

#v(1fr)
#set text(size: 9.5pt, fill: quiet)
#set par(leading: 0.55em, spacing: 0.55em)
// A preview keeps the room of the code: what fits on it fits on the letter too.
#grid(
  columns: (19mm, 1fr), rows: 19mm, column-gutter: 4mm, align: (center + horizon, start + horizon),
  if d.qr != none { image(d.qr, width: 19mm) } else { rect(width: 100%, height: 100%, stroke: 0.6pt + edge) },
  {
    d.check.map(say).join(linebreak())
    if d.check_url != "" {
      linebreak()
      link(d.check_url, text(dir: ltr, font: "DejaVu Sans Mono", size: 7.5pt, d.check_url))
    }
  },
)
