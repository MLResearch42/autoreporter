#import "base_components.typ": *

#let tokens = _load_tokens()

#let _page_setup = make_report_setup(
  tokens,
  header_style: "rule",
  heading_style: "editorial",
  extra_right_margin: tokens.layout.page_margin_right,
)

#let report_setup(
  title: "Report",
  author: none,
  organization: none,
  date: none,
  classification: none,
  page_size: "letter",
  toc: false,
  body,
) = {
  show: _page_setup.with(
    title: title,
    author: author,
    organization: organization,
    date: date,
    classification: classification,
    page_size: page_size,
    toc: toc,
  )
  apply_base_styles(tokens, heading_style: "editorial", body)
}

#let cover_page = make_cover_page(tokens)
#let section_header = make_section_header(tokens)
#let executive_summary = make_executive_summary(tokens)
#let kpi_strip = make_kpi_strip(tokens)
#let callout = make_callout(tokens)
#let styled_table = make_styled_table(tokens)
#let figure_block = make_figure_block(tokens)
#let pull_quote = make_pull_quote(tokens)
#let two_col = make_two_col(tokens)
#let tag = make_tag(tokens)
#let divider = make_divider(tokens)
#let appendix_divider = make_appendix_divider(tokens)
#let sidenote = make_sidenote(tokens, margin_mode: true)
#let table_of_contents = make_toc(tokens)
