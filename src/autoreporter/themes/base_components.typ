// Shared publication-grade Typst component library driven by theme tokens.json.
// Zero external @preview dependencies — 100% offline-ready.

#let _load_tokens() = json("tokens.json")

#let _c(tokens, key) = rgb(tokens.colors.at(key))

#let _page_dims(page_size) = {
  if page_size == "a4" {
    (paper: "a4", width: auto, height: auto)
  } else if page_size == "widescreen_16_9" {
    (paper: none, width: 11in, height: 6.1875in)
  } else {
    (paper: "us-letter", width: auto, height: auto)
  }
}

#let _len(val) = {
  if type(val) == length { return val }
  let s = str(val).trim()
  if s.ends-with("in") {
    return float(s.slice(0, s.len() - 2)) * 1in
  } else if s.ends-with("pt") {
    return float(s.slice(0, s.len() - 2)) * 1pt
  } else if s.ends-with("em") {
    return float(s.slice(0, s.len() - 2)) * 1em
  } else if s.ends-with("mm") {
    return float(s.slice(0, s.len() - 2)) * 1mm
  } else if s.ends-with("cm") {
    return float(s.slice(0, s.len() - 2)) * 1cm
  }
  return 10pt
}

// ---------------------------------------------------------------------------
// Core document setup wrapper (use via `#show: report_setup.with(...)`)
// ---------------------------------------------------------------------------
#let make_report_setup(
  tokens,
  header_style: "rule",
  heading_style: "clean",
  extra_right_margin: none,
) = {
  let bg = _c(tokens, "bg")
  let surface = _c(tokens, "surface")
  let ink = _c(tokens, "ink")
  let muted = _c(tokens, "ink_muted")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let border = _c(tokens, "border")
  let mx = _len(tokens.layout.page_margin_x)
  let my = _len(tokens.layout.page_margin_y)
  let right_m = if extra_right_margin != none { _len(extra_right_margin) } else { mx }
  let body_sz = _len(tokens.layout.body_size)
  let lead_sz = _len(tokens.layout.leading)

  (
    title: "Report",
    author: none,
    organization: none,
    date: none,
    classification: none,
    page_size: "letter",
    toc: false,
    body,
  ) => {
    let dims = _page_dims(page_size)
    set document(
      title: title,
      author: if author != none { author } else { "" },
    )

    let page_header = context {
      if counter(page).get().first() > 1 {
        set text(font: tokens.fonts.body, size: 7.5pt, fill: muted)
        if classification != none {
          align(center, block(below: 3pt)[
            #text(size: 7pt, weight: "bold", tracking: 0.12em, fill: accent)[#upper(classification)]
          ])
        }
        grid(
          columns: (1fr, auto),
          align: (left, right),
          [#text(weight: "semibold", fill: ink)[#title]],
          [#if organization != none [#organization] else if date != none [#date]],
        )
        if header_style == "rule" {
          v(-4pt)
          line(length: 100%, stroke: 0.5pt + border)
        } else if header_style == "accent_rule" {
          v(-4pt)
          line(length: 100%, stroke: 1.2pt + primary)
        }
      }
    }

    let page_footer = context {
      if counter(page).get().first() > 1 {
        set text(font: tokens.fonts.body, size: 7.5pt, fill: muted)
        line(length: 100%, stroke: 0.5pt + border)
        v(-4pt)
        grid(
          columns: (1fr, auto, 1fr),
          align: (left, center, right),
          [#if author != none [#author] else if date != none [#date]],
          [#if classification != none [#text(size: 6.8pt, weight: "semibold", tracking: 0.1em, fill: muted)[#upper(classification)]]],
          [#text(font: tokens.fonts.mono, size: 7.5pt, fill: ink)[#counter(page).display("1 / 1", both: true)]],
        )
      }
    }

    if dims.paper != none {
      set page(
        paper: dims.paper,
        fill: bg,
        margin: (left: mx, right: right_m, top: my + 0.12in, bottom: my),
        header: page_header,
        footer: page_footer,
      )
      body
    } else {
      set page(
        width: dims.width,
        height: dims.height,
        fill: bg,
        margin: (left: mx, right: right_m, top: my, bottom: my),
        header: page_header,
        footer: page_footer,
      )
      body
    }
  }
}

// Global typography & heading rules applied inside body
#let apply_base_styles(tokens, heading_style: "clean", body) = {
  let ink = _c(tokens, "ink")
  let muted = _c(tokens, "ink_muted")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let surface = _c(tokens, "surface")
  let border = _c(tokens, "border")
  let body_sz = _len(tokens.layout.body_size)
  let lead_sz = _len(tokens.layout.leading)

  set text(
    font: tokens.fonts.body,
    size: body_sz,
    fill: ink,
    hyphenate: false,
  )
  set par(
    leading: lead_sz,
    spacing: 0.95em,
    justify: false,
  )
  set list(
    indent: 0.6em,
    body-indent: 0.55em,
    spacing: 0.55em,
    marker: text(fill: accent, weight: "bold")[•],
  )
  set enum(
    indent: 0.6em,
    body-indent: 0.55em,
    spacing: 0.55em,
  )

  show raw.where(block: false): it => box(
    fill: surface,
    stroke: 0.4pt + border,
    inset: (x: 3.5pt, y: 1.5pt),
    outset: (y: 1.5pt),
    radius: 2.5pt,
    text(font: tokens.fonts.mono, size: 0.86em, fill: primary)[#it],
  )

  show raw.where(block: true): it => block(
    width: 100%,
    fill: surface,
    stroke: 0.6pt + border,
    inset: 9pt,
    radius: _len(tokens.layout.radius),
    breakable: false,
    text(font: tokens.fonts.mono, size: 8.2pt, fill: ink)[#it],
  )

  show heading.where(level: 1): it => {
    v(1.1em, weak: true)
    block(sticky: true, below: 0.65em, width: 100%)[
      #if heading_style == "accent_bar" {
        grid(
          columns: (4pt, 1fr),
          column-gutter: 9pt,
          align: horizon,
          rect(width: 4pt, height: 18pt, fill: accent, radius: 1pt),
          text(font: tokens.fonts.heading, size: 16pt, weight: "bold", fill: primary)[#it.body],
        )
      } else if heading_style == "swiss_rule" {
        line(length: 100%, stroke: 1.6pt + primary)
        v(5pt)
        text(font: tokens.fonts.heading, size: 16.5pt, weight: "bold", tracking: -0.02em, fill: ink)[#it.body]
      } else if heading_style == "editorial" {
        text(font: tokens.fonts.heading, size: 17pt, weight: "semibold", fill: primary)[#it.body]
        v(-3pt)
        line(length: 34pt, stroke: 1.8pt + accent)
      } else if heading_style == "magazine" {
        box(fill: primary, stroke: (left: 4pt + accent), inset: (x: 10pt, y: 5pt), radius: 2pt)[
          #text(font: tokens.fonts.heading, size: 13pt, weight: "bold", tracking: 0.04em, fill: white)[#upper(it.body)]
        ]
      } else {
        text(font: tokens.fonts.heading, size: 16pt, weight: "bold", fill: primary)[#it.body]
        v(-4pt)
        line(length: 100%, stroke: 0.6pt + border)
      }
    ]
  }

  show heading.where(level: 2): it => {
    v(0.85em, weak: true)
    block(sticky: true, below: 0.45em)[
      #text(font: tokens.fonts.heading, size: 12pt, weight: "semibold", fill: ink)[#it.body]
    ]
  }

  show heading.where(level: 3): it => {
    v(0.6em, weak: true)
    block(sticky: true, below: 0.35em)[
      #text(font: tokens.fonts.heading, size: 10.2pt, weight: "semibold", fill: primary)[#it.body]
    ]
  }

  body
}

// ---------------------------------------------------------------------------
// Cover Page Component (adapts automatically to theme.layout.cover_style)
// ---------------------------------------------------------------------------
#let make_cover_page(tokens) = {
  let cover_bg = _c(tokens, "cover_bg")
  let cover_ink = _c(tokens, "cover_ink")
  let cover_muted = _c(tokens, "cover_muted")
  let cover_accent = _c(tokens, "cover_accent")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let border = _c(tokens, "border")
  let surface = _c(tokens, "surface")
  let style = tokens.layout.cover_style

  (
    title: "Report Title",
    subtitle: none,
    kicker: none,
    author: none,
    organization: none,
    date: none,
    classification: none,
    logo: none,
    abstract: none,
    compact: false,
  ) => {
    if compact {
      // Sleek masthead banner for 1-2 page briefs (no full-page break)
      block(
        width: 100%,
        fill: cover_bg,
        inset: (x: 18pt, y: 16pt),
        radius: _len(tokens.layout.radius),
        below: 14pt,
      )[
        #if classification != none {
          text(font: tokens.fonts.mono, size: 7pt, weight: "bold", tracking: 0.14em, fill: cover_accent)[#upper(classification)]
          v(4pt)
        }
        #if kicker != none {
          text(font: tokens.fonts.body, size: 8.5pt, weight: "semibold", tracking: 0.12em, fill: cover_accent)[#upper(kicker)]
          v(4pt)
        }
        #text(font: tokens.fonts.heading, size: 21pt, weight: "bold", fill: cover_ink)[#title]
        #if subtitle != none {
          v(4pt)
          text(font: tokens.fonts.body, size: 10.5pt, fill: cover_muted)[#subtitle]
        }
        #v(8pt)
        #line(length: 100%, stroke: 0.6pt + cover_accent)
        #v(5pt)
        #grid(
          columns: (1fr, auto),
          [#text(size: 8.2pt, fill: cover_muted)[
            #if organization != none [#organization]
            #if organization != none and author != none [ · ]
            #if author != none [#author]
          ]],
          [#if date != none [#text(font: tokens.fonts.mono, size: 8pt, fill: cover_muted)[#date]]],
        )
      ]
    } else if style == "full_bleed" or style == "dark_hero" {
      page(
        margin: 0pt,
        fill: cover_bg,
        header: none,
        footer: none,
      )[
        // Left vertical accent stripe
        #place(top + left, rect(width: 10pt, height: 100%, fill: cover_accent))
        #pad(left: 0.95in, right: 0.85in, top: 0.85in, bottom: 0.85in)[
          #grid(
            columns: (1fr, auto),
            align: horizon,
            [
              #if organization != none {
                text(font: tokens.fonts.body, size: 9.5pt, weight: "semibold", tracking: 0.14em, fill: cover_accent)[#upper(organization)]
              }
            ],
            [
              #if classification != none {
                box(
                  stroke: 0.8pt + cover_accent,
                  inset: (x: 8pt, y: 4pt),
                  radius: 2pt,
                )[#text(font: tokens.fonts.mono, size: 7.5pt, weight: "bold", tracking: 0.12em, fill: cover_accent)[#upper(classification)]]
              }
            ],
          )
          #if logo != none {
            v(14pt)
            image(logo, height: 34pt)
          }
          #v(1.25in)
          #if kicker != none {
            text(font: tokens.fonts.mono, size: 9pt, weight: "semibold", tracking: 0.14em, fill: cover_accent)[#upper(kicker)]
            v(10pt)
          }
          #text(font: tokens.fonts.heading, size: 32pt, weight: "bold", fill: cover_ink, tracking: -0.02em)[#par(leading: 0.45em)[#title]]
          #if subtitle != none {
            v(14pt)
            text(font: tokens.fonts.body, size: 13pt, fill: cover_muted)[#par(leading: 0.65em)[#subtitle]]
          }
          #v(24pt)
          #rect(width: 64pt, height: 3.5pt, fill: cover_accent, radius: 1pt)
          #if abstract != none {
            v(22pt)
            block(width: 88%)[
              #text(font: tokens.fonts.body, size: 10pt, fill: cover_muted)[#par(leading: 0.72em)[#abstract]]
            ]
          }
          #v(1fr)
          #line(length: 100%, stroke: 0.6pt + cover_muted.transparentize(60%))
          #v(10pt)
          #grid(
            columns: (1fr, 1fr, auto),
            column-gutter: 16pt,
            [
              #text(size: 7.5pt, tracking: 0.1em, fill: cover_accent)[PREPARED BY]
              #v(3pt)
              #text(size: 9.5pt, weight: "medium", fill: cover_ink)[#if author != none [#author] else [Data Science & Analytics]]
            ],
            [
              #text(size: 7.5pt, tracking: 0.1em, fill: cover_accent)[ORGANIZATION]
              #v(3pt)
              #text(size: 9.5pt, weight: "medium", fill: cover_ink)[#if organization != none [#organization] else [—]]
            ],
            [
              #text(size: 7.5pt, tracking: 0.1em, fill: cover_accent)[DATE]
              #v(3pt)
              #text(font: tokens.fonts.mono, size: 9.2pt, fill: cover_ink)[#if date != none [#date] else []]
            ],
          )
        ]
      ]
    } else if style == "swiss_split" {
      page(
        margin: (x: 0.8in, y: 0.8in),
        fill: cover_bg,
        header: none,
        footer: none,
      )[
        #grid(
          columns: (1fr, auto),
          align: horizon,
          [#text(font: tokens.fonts.mono, size: 8.5pt, weight: "bold", tracking: 0.15em, fill: cover_muted)[#upper(if organization != none { organization } else { "TECHNICAL REPORT" })]],
          [#if classification != none {
            box(fill: cover_accent, inset: (x: 7pt, y: 3.5pt))[
              #text(font: tokens.fonts.mono, size: 7.5pt, weight: "bold", fill: white)[#upper(classification)]
            ]
          }],
        )
        #v(10pt)
        #line(length: 100%, stroke: 2.5pt + cover_ink)
        #v(0.75in)
        #grid(
          columns: (10pt, 1fr),
          column-gutter: 16pt,
          rect(width: 10pt, height: 140pt, fill: cover_accent),
          [
            #if kicker != none {
              text(font: tokens.fonts.mono, size: 9pt, weight: "bold", tracking: 0.14em, fill: cover_accent)[#upper(kicker)]
              v(8pt)
            }
            #text(font: tokens.fonts.heading, size: 34pt, weight: "bold", tracking: -0.03em, fill: cover_ink)[#par(leading: 0.42em)[#title]]
            #if subtitle != none {
              v(14pt)
              text(font: tokens.fonts.body, size: 13pt, fill: cover_muted)[#par(leading: 0.6em)[#subtitle]]
            }
          ],
        )
        #if abstract != none {
          v(0.55in)
          line(length: 100%, stroke: 0.7pt + border)
          v(12pt)
          grid(
            columns: (1.5in, 1fr),
            column-gutter: 18pt,
            [#text(font: tokens.fonts.mono, size: 8pt, weight: "bold", tracking: 0.12em, fill: cover_muted)[ABSTRACT]],
            [#text(size: 10pt, fill: cover_ink)[#par(leading: 0.72em)[#abstract]]],
          )
        }
        #v(1fr)
        #line(length: 100%, stroke: 1.5pt + cover_ink)
        #v(10pt)
        #grid(
          columns: (1fr, 1fr, auto),
          column-gutter: 14pt,
          [
            #text(font: tokens.fonts.mono, size: 7.5pt, fill: cover_muted)[AUTHOR]
            #v(2pt)
            #text(size: 9.5pt, weight: "semibold", fill: cover_ink)[#if author != none [#author] else [—]]
          ],
          [
            #text(font: tokens.fonts.mono, size: 7.5pt, fill: cover_muted)[ORGANIZATION]
            #v(2pt)
            #text(size: 9.5pt, weight: "semibold", fill: cover_ink)[#if organization != none [#organization] else [—]]
          ],
          [
            #text(font: tokens.fonts.mono, size: 7.5pt, fill: cover_muted)[DATE]
            #v(2pt)
            #text(font: tokens.fonts.mono, size: 9.5pt, fill: cover_ink)[#if date != none [#date] else []]
          ],
        )
      ]
    } else if style == "editorial_masthead" {
      page(
        margin: (x: 0.85in, y: 0.85in),
        fill: cover_bg,
        header: none,
        footer: none,
      )[
        #if classification != none {
          align(center, text(font: tokens.fonts.mono, size: 7.5pt, weight: "bold", tracking: 0.18em, fill: cover_accent)[#upper(classification)])
          v(8pt)
        }
        #line(length: 100%, stroke: 1.8pt + cover_ink)
        #v(3pt)
        #line(length: 100%, stroke: 0.5pt + cover_ink)
        #v(8pt)
        #grid(
          columns: (1fr, auto, 1fr),
          align: (left, center, right),
          [#text(font: tokens.fonts.mono, size: 8pt, fill: cover_muted)[#if organization != none [#upper(organization)] else [SPECIAL REPORT]]],
          [#text(font: tokens.fonts.body, size: 8pt, weight: "bold", tracking: 0.14em, fill: cover_accent)[#if kicker != none [#upper(kicker)] else [RESEARCH & ANALYSIS]]],
          [#text(font: tokens.fonts.mono, size: 8pt, fill: cover_muted)[#if date != none [#date] else []]],
        )
        #v(0.95in)
        #align(left)[
          #text(font: tokens.fonts.heading, size: 34pt, weight: "semibold", fill: cover_ink)[#par(leading: 0.46em)[#title]]
          #if subtitle != none {
            v(14pt)
            text(font: tokens.fonts.heading, size: 14pt, style: "italic", fill: cover_muted)[#par(leading: 0.65em)[#subtitle]]
          }
        ]
        #v(22pt)
        #line(length: 72pt, stroke: 2.2pt + cover_accent)
        #if abstract != none {
          v(20pt)
          block(width: 90%)[
            #text(font: tokens.fonts.body, size: 10.5pt, fill: cover_ink)[#par(leading: 0.78em)[#abstract]]
          ]
        }
        #v(1fr)
        #line(length: 100%, stroke: 0.6pt + border)
        #v(10pt)
        #grid(
          columns: (1fr, auto),
          [#text(size: 9.5pt, fill: cover_muted)[Prepared by #text(weight: "semibold", fill: cover_ink)[#if author != none [#author] else [Analytics Team]]]],
          [#if logo != none [#image(logo, height: 24pt)]],
        )
      ]
    } else {
      // Clean monograph / atelier / minimal cover
      page(
        margin: (x: 0.9in, y: 0.85in),
        fill: cover_bg,
        header: none,
        footer: none,
      )[
        #rect(width: 100%, height: 6pt, fill: cover_accent, radius: 1pt)
        #v(14pt)
        #grid(
          columns: (1fr, auto),
          [#if organization != none [#text(size: 9pt, weight: "semibold", tracking: 0.12em, fill: cover_muted)[#upper(organization)]]],
          [#if classification != none [#text(font: tokens.fonts.mono, size: 7.5pt, weight: "bold", tracking: 0.12em, fill: cover_accent)[#upper(classification)]]],
        )
        #v(1.1in)
        #if kicker != none {
          text(font: tokens.fonts.mono, size: 8.5pt, weight: "semibold", tracking: 0.14em, fill: cover_accent)[#upper(kicker)]
          v(10pt)
        }
        #text(font: tokens.fonts.heading, size: 31pt, weight: "bold", fill: cover_ink, tracking: -0.015em)[#par(leading: 0.48em)[#title]]
        #if subtitle != none {
          v(14pt)
          text(font: tokens.fonts.body, size: 12.5pt, fill: cover_muted)[#par(leading: 0.68em)[#subtitle]]
        }
        #if abstract != none {
          v(28pt)
          block(
            width: 100%,
            fill: surface,
            stroke: (left: 2.5pt + cover_accent),
            inset: (x: 14pt, y: 12pt),
            radius: (right: _len(tokens.layout.radius)),
          )[
            #text(size: 9.8pt, fill: cover_ink)[#par(leading: 0.72em)[#abstract]]
          ]
        }
        #v(1fr)
        #line(length: 100%, stroke: 0.6pt + border)
        #v(10pt)
        #grid(
          columns: (1fr, auto),
          [#text(size: 9.2pt, fill: cover_muted)[#if author != none [#author] else []]],
          [#text(font: tokens.fonts.mono, size: 8.8pt, fill: cover_muted)[#if date != none [#date] else []]],
        )
      ]
    }
  }
}

// ---------------------------------------------------------------------------
// Semantic Content Components
// ---------------------------------------------------------------------------
#let make_section_header(tokens) = {
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let muted = _c(tokens, "ink_muted")
  let border = _c(tokens, "border")
  (title, kicker: none, lead: none) => {
    v(1.0em, weak: true)
    block(sticky: true, width: 100%, below: 0.7em)[
      #if kicker != none {
        text(font: tokens.fonts.mono, size: 7.5pt, weight: "bold", tracking: 0.14em, fill: accent)[#upper(kicker)]
        v(-0.75em)
      }
      #heading(level: 1, outlined: true)[#title]
      #if lead != none {
        v(2pt)
        text(size: 10.2pt, fill: muted)[#par(leading: 0.65em)[#lead]]
      }
    ]
  }
}

#let make_executive_summary(tokens) = {
  let surface = _c(tokens, "surface")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let ink = _c(tokens, "ink")
  let border = _c(tokens, "border")
  let rad = _len(tokens.layout.radius)

  (items, title: "Executive Summary", highlight: none) => {
    // `([Only bullet])` is content, not an array, in Typst — accept a lone item gracefully.
    let items = if type(items) == array { items } else { (items,) }
    block(
      width: 100%,
      fill: surface,
      stroke: (left: 3.5pt + primary, rest: 0.5pt + border),
      inset: (x: 14pt, y: 12pt),
      radius: rad,
      breakable: false,
      below: 12pt,
    )[
      #text(font: tokens.fonts.heading, size: 11pt, weight: "bold", tracking: 0.04em, fill: primary)[#upper(title)]
      #if highlight != none {
        v(6pt)
        text(size: 10.2pt, weight: "semibold", fill: ink)[#highlight]
      }
      #v(6pt)
      #for item in items [
        - #item
      ]
    ]
  }
}

#let make_kpi_strip(tokens) = {
  let surface = _c(tokens, "surface")
  let border = _c(tokens, "border")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let ink = _c(tokens, "ink")
  let muted = _c(tokens, "ink_muted")
  let success = _c(tokens, "success")
  let danger = _c(tokens, "danger")
  let rad = _len(tokens.layout.radius)

  (metrics) => {
    // `((label: ..., value: ...))` is a single dictionary, not an array of one — normalize it.
    let metrics = if type(metrics) == dictionary { (metrics,) } else { metrics }
    let n = calc.max(1, calc.min(4, metrics.len()))
    block(width: 100%, breakable: false, above: 8pt, below: 12pt)[
      #grid(
        columns: (1fr,) * n,
        column-gutter: 9pt,
        row-gutter: 9pt,
        ..metrics.map(m => {
          let delta = m.at("delta", default: none)
          let positive = m.at("positive", default: none)
          let delta_color = if positive == true { success } else if positive == false { danger } else { accent }
          rect(
            width: 100%,
            fill: surface,
            stroke: (top: 2.2pt + primary, rest: 0.5pt + border),
            inset: (x: 10pt, y: 9pt),
            radius: rad,
          )[
            #text(font: tokens.fonts.body, size: 7.2pt, weight: "semibold", tracking: 0.08em, fill: muted)[#upper(m.label)]
            #v(4pt)
            #text(font: tokens.fonts.heading, size: 17pt, weight: "bold", fill: ink)[#m.value]
            #if delta != none {
              v(3pt)
              text(font: tokens.fonts.mono, size: 7.8pt, weight: "semibold", fill: delta_color)[#delta]
            }
          ]
        })
      )
    ]
  }
}

#let make_callout(tokens) = {
  let surface = _c(tokens, "surface")
  let surface_alt = _c(tokens, "surface_alt")
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let success = _c(tokens, "success")
  let warning = _c(tokens, "warning")
  let border = _c(tokens, "border")
  let ink = _c(tokens, "ink")
  let rad = _len(tokens.layout.radius)

  (body, title: none, kind: "insight") => {
    let stripe = if kind == "warning" { warning } else if kind == "recommendation" { success } else if kind == "note" { primary } else { accent }
    let default_title = if kind == "warning" { "Caveat & Risk" } else if kind == "recommendation" { "Recommendation" } else if kind == "note" { "Methodology Note" } else { "Key Insight" }
    let label = if title != none { title } else { default_title }
    block(
      width: 100%,
      fill: surface_alt,
      stroke: (left: 3pt + stripe, rest: 0.4pt + border),
      inset: (x: 12pt, y: 10pt),
      radius: rad,
      breakable: false,
      above: 8pt,
      below: 10pt,
    )[
      #text(font: tokens.fonts.body, size: 8pt, weight: "bold", tracking: 0.09em, fill: stripe)[#upper(label)]
      #v(4pt)
      #text(size: 9.4pt, fill: ink)[#body]
    ]
  }
}

#let make_styled_table(tokens) = {
  let primary = _c(tokens, "primary")
  let surface = _c(tokens, "surface")
  let surface_alt = _c(tokens, "surface_alt")
  let border = _c(tokens, "border")
  let ink = _c(tokens, "ink")
  let muted = _c(tokens, "ink_muted")
  let bg = _c(tokens, "bg")
  let cover_ink = _c(tokens, "cover_ink")
  let dark_body = tokens.layout.dark_body
  let header_text_color = if dark_body { ink } else { white }
  let header_bg_color = if dark_body { surface_alt } else { primary }

  (rows, caption: none, highlight_col: none, align: auto, compact: false) => {
    if rows.len() == 0 {
      return []
    }
    let header_row = rows.first()
    let ncols = header_row.len()
    // Pad/trim ragged rows (CSV exports with trailing commas or missing cells) so cells never
    // shift into the wrong columns after flattening.
    let data_rows = rows.slice(1).map(r => {
      let r = if type(r) == array { r } else { (r,) }
      if r.len() >= ncols { r.slice(0, ncols) } else { r + ("",) * (ncols - r.len()) }
    })
    let pad_y = if compact { 4.5pt } else { 6pt }
    let pad_x = if compact { 6pt } else { 7.5pt }
    let font_sz = if compact { 8pt } else { 8.6pt }

    let col_align = if align == auto {
      (x, y) => if x == 0 { left } else { right }
    } else {
      align
    }

    block(width: 100%, above: 8pt, below: 12pt, breakable: true)[
      #if caption != none {
        block(sticky: true, below: 5pt)[
          #text(font: tokens.fonts.heading, size: 9pt, weight: "semibold", fill: primary)[#caption]
        ]
      }
      #set text(size: font_sz, fill: ink)
      #table(
        columns: (auto,) + (1fr,) * calc.max(0, ncols - 1),
        align: col_align,
        inset: (x: pad_x, y: pad_y),
        stroke: (x, y) => (
          top: if y == 0 { 1pt + primary } else { 0.4pt + border },
          bottom: if y == 0 { 1pt + primary } else { 0.4pt + border },
          left: none,
          right: none,
        ),
        fill: (x, y) => {
          if y == 0 {
            header_bg_color
          } else if highlight_col != none and x == highlight_col {
            surface_alt
          } else if calc.rem(y, 2) == 0 {
            surface
          } else {
            bg
          }
        },
        table.header(
          ..header_row.map(h => text(weight: "bold", fill: header_text_color, size: font_sz)[#h])
        ),
        ..data_rows.flatten().enumerate().map(((idx, cell)) => {
          let col = calc.rem(idx, ncols)
          if highlight_col != none and col == highlight_col {
            text(weight: "semibold", fill: primary)[#cell]
          } else {
            [#cell]
          }
        })
      )
    ]
  }
}

#let make_figure_block(tokens) = {
  let surface = _c(tokens, "surface")
  let border = _c(tokens, "border")
  let primary = _c(tokens, "primary")
  let muted = _c(tokens, "ink_muted")
  let rad = _len(tokens.layout.radius)

  // width: auto draws the image at its natural size (generated charts are already sized to
  // fit, so their text prints at its true point size) and only shrinks what is too wide.
  (path, caption, source: none, width: auto) => {
    block(
      width: 100%,
      breakable: false,
      above: 8pt,
      below: 12pt,
    )[
      #box(
        width: 100%,
        fill: surface,
        stroke: 0.5pt + border,
        inset: 8pt,
        radius: rad,
      )[
        #align(center, if width == auto {
          layout(size => {
            let img = image(path)
            if measure(img).width > size.width { image(path, width: size.width) } else { img }
          })
        } else {
          image(path, width: width)
        })
      ]
      #v(4pt)
      #text(size: 8.4pt, weight: "semibold", fill: primary)[#caption]
      #if source != none {
        h(6pt)
        text(size: 7.8pt, style: "italic", fill: muted)[Source: #source]
      }
    ]
  }
}

#let make_pull_quote(tokens) = {
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let muted = _c(tokens, "ink_muted")
  (quote_text, attribution: none) => {
    block(
      width: 100%,
      inset: (left: 14pt, y: 6pt, right: 8pt),
      stroke: (left: 3pt + accent),
      breakable: false,
      above: 10pt,
      below: 10pt,
    )[
      #text(font: tokens.fonts.heading, size: 12pt, style: "italic", fill: primary)[#par(leading: 0.62em)[“#quote_text”]]
      #if attribution != none {
        v(4pt)
        text(size: 8.2pt, weight: "semibold", fill: muted)[— #attribution]
      }
    ]
  }
}

#let make_two_col(tokens) = {
  (left_content, right_content, ratio: (1fr, 1fr), gutter: 16pt) => {
    block(width: 100%, above: 6pt, below: 10pt)[
      #grid(
        columns: ratio,
        column-gutter: gutter,
        align: top,
        left_content,
        right_content,
      )
    ]
  }
}

#let make_tag(tokens) = {
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let success = _c(tokens, "success")
  let warning = _c(tokens, "warning")
  let danger = _c(tokens, "danger")
  (label, tone: "primary") => {
    let col = if tone == "accent" { accent } else if tone == "success" { success } else if tone == "warning" { warning } else if tone == "danger" { danger } else { primary }
    box(
      fill: col.transparentize(86%),
      stroke: 0.5pt + col.transparentize(40%),
      inset: (x: 5pt, y: 2pt),
      outset: (y: 1pt),
      radius: 2.5pt,
      text(font: tokens.fonts.mono, size: 7.4pt, weight: "semibold", fill: col)[#label],
    )
  }
}

#let make_divider(tokens) = {
  let border = _c(tokens, "border")
  () => {
    v(6pt)
    line(length: 100%, stroke: 0.6pt + border)
    v(6pt)
  }
}

#let make_appendix_divider(tokens) = {
  let primary = _c(tokens, "primary")
  let accent = _c(tokens, "accent")
  let muted = _c(tokens, "ink_muted")
  (title: "Appendix", subtitle: none) => {
    pagebreak(weak: true)
    block(width: 100%, below: 14pt)[
      #text(font: tokens.fonts.mono, size: 8pt, weight: "bold", tracking: 0.16em, fill: accent)[SUPPLEMENTAL MATERIAL]
      #v(4pt)
      #text(font: tokens.fonts.heading, size: 20pt, weight: "bold", fill: primary)[#title]
      #if subtitle != none {
        v(4pt)
        text(size: 10pt, fill: muted)[#subtitle]
      }
      #v(6pt)
      #line(length: 100%, stroke: 1.2pt + primary)
    ]
  }
}

#let make_sidenote(tokens, margin_mode: false) = {
  let muted = _c(tokens, "ink_muted")
  let accent = _c(tokens, "accent")
  let surface = _c(tokens, "surface")
  let border = _c(tokens, "border")
  (body) => {
    if margin_mode {
      place(
        right,
        dx: 2.02in,
        dy: -0.2em,
        box(width: 1.72in)[
          #align(left)[
            #line(length: 22pt, stroke: 1.2pt + accent)
            #v(3pt)
            #text(size: 7.8pt, fill: muted)[#par(leading: 0.58em)[#body]]
          ]
        ],
      )
    } else {
      block(
        width: 100%,
        fill: surface,
        stroke: (left: 1.5pt + accent),
        inset: (x: 9pt, y: 6pt),
        above: 5pt,
        below: 7pt,
        breakable: false,
      )[
        #text(size: 8.3pt, fill: muted)[#body]
      ]
    }
  }
}

#let make_toc(tokens) = {
  let primary = _c(tokens, "primary")
  let border = _c(tokens, "border")
  (title: "Contents") => {
    block(width: 100%, above: 4pt, below: 16pt)[
      #text(font: tokens.fonts.heading, size: 14pt, weight: "bold", fill: primary)[#title]
      #v(4pt)
      #line(length: 100%, stroke: 1pt + primary)
      #v(6pt)
      #outline(title: none, indent: 1.2em, depth: 2)
    ]
    pagebreak(weak: true)
  }
}
