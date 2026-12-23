// The one look of quotes, invoices and credit notes. Every word arrives as plain data, never as markup.
#let d = json(bytes(sys.inputs.data))
#set document(title: d.heading, author: d.business.name, date: none)
#set text(font: ("Noto Sans", "Noto Sans Bengali"), size: 10pt, lang: "en", fill: rgb("#1c2321"), fallback: false)
#set par(leading: 0.6em)
#set page(
  paper: "a4",
  margin: (x: 18mm, top: 18mm, bottom: 22mm),
  footer: context [
    #set text(size: 8pt, fill: rgb("#55605c"))
    #d.heading #h(1fr) Page #counter(page).display() of #counter(page).final().first()
  ],
)
#let quiet(body) = text(size: 8.5pt, fill: rgb("#55605c"), body)
#let block-of(rows) = for row in rows [#row \ ]
#show heading.where(level: 1): set text(size: 20pt, weight: 600)
#show heading.where(level: 2): set text(size: 10pt, weight: 600)

#grid(
  columns: (1fr, auto), column-gutter: 10mm,
  [#text(size: 13pt, weight: 600, d.business.name) \ #block-of(d.business.lines)],
  align(right)[
    #heading(level: 1, d.title)
    #v(1mm)
    #grid(columns: 2, column-gutter: 5mm, row-gutter: 2mm, align: (left, right),
      ..d.facts.map(f => (quiet(f.at(0)), f.at(1))).flatten())
  ],
)
#v(6mm)
#heading(level: 2, d.to_label)
#text(weight: 600, d.customer.name) \
#block-of(d.customer.lines)
#v(4mm)
#if d.about != "" [#heading(level: 2, "About") #d.about #v(3mm)]
#let money-right = (col, row) => if col == 0 { left } else { right }
#table(
  columns: (1fr, ..range(d.columns.len() - 1).map(_ => auto)),
  align: money-right,
  stroke: none,
  inset: (x: 2mm, y: 2.2mm),
  table.header(..d.columns.map(c => text(size: 8.5pt, weight: 600, c))),
  table.hline(stroke: 0.8pt + rgb("#17624a")),
  ..d.lines.map(line => (..line, table.hline(stroke: 0.3pt + rgb("#ccd5d1")))).flatten(),
)
#v(2mm)
#align(right, block(breakable: false, grid(
  columns: 2, column-gutter: 8mm, row-gutter: 2.6mm, align: (left, right),
  ..d.sums.map(s => (s.at(0), s.at(1))).flatten(),
  text(size: 12pt, weight: 600, d.total.at(0)), text(size: 12pt, weight: 600, d.total.at(1)),
)))
#v(5mm)
#for part in d.parts [
  #block(breakable: true)[#heading(level: 2, part.at(0)) #part.at(1)]
  #v(2mm)
]
